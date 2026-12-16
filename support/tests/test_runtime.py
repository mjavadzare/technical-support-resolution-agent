import json
import logging
import os
import subprocess
import sys
from unittest.mock import Mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import DisallowedHost
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from clinical.models import ClinicalMembership, ClinicalOrganization
from support.models import Membership, Organization
from support.runtime import RequestBoundaryMiddleware, SafeJSONFormatter
from support.throttling import valid_throttle_rate


@override_settings(REQUEST_MAX_BYTES=100)
class RuntimeBoundaryTests(SimpleTestCase):
    @override_settings(ALLOWED_HOSTS=["localhost"])
    def test_unknown_host_is_rejected_before_application(self):
        downstream = Mock(return_value=HttpResponse())
        with self.assertRaises(DisallowedHost):
            RequestBoundaryMiddleware(downstream)(
                RequestFactory().get("/", HTTP_HOST="attacker.invalid")
            )
        downstream.assert_not_called()

    def test_limit_rejects_before_application_reads_body(self):
        downstream = Mock(return_value=HttpResponse())
        middleware = RequestBoundaryMiddleware(downstream)
        for length, expected in [("101", 413), ("9" * 5000, 413), ("-1", 400), ("nan", 400)]:
            request = RequestFactory().post("/api/uploads/", CONTENT_LENGTH=length)
            self.assertEqual(middleware(request).status_code, expected)
        downstream.assert_not_called()

    def test_post_without_a_known_length_is_rejected_before_body_read(self):
        downstream = Mock(return_value=HttpResponse())
        request = RequestFactory().generic("POST", "/api/uploads/", CONTENT_LENGTH="")
        self.assertEqual(RequestBoundaryMiddleware(downstream)(request).status_code, 411)
        downstream.assert_not_called()

    def test_request_id_is_generated_and_logs_omit_sensitive_values(self):
        request = RequestFactory().get(
            "/api/secret-tenant/?token=private-query", HTTP_X_REQUEST_ID="private-id"
        )
        request.resolver_match = Mock(route="api/tickets/<uuid:ticket_id>/")
        with self.assertLogs("support.runtime", level="INFO") as captured:
            response = RequestBoundaryMiddleware(lambda _: HttpResponse())(request)
        result = SafeJSONFormatter().format(captured.records[0])
        self.assertNotIn("private", result)
        self.assertNotIn("secret-tenant", result)
        self.assertEqual(json.loads(result)["route"], "api/tickets/<uuid:ticket_id>/")
        self.assertNotEqual(response["X-Request-ID"], "private-id")

    def test_third_party_message_and_exception_are_never_formatted(self):
        record = logging.LogRecord("celery.task", 40, "", 1, "private %s", ("token",), None)
        record.exc_info = (ValueError, ValueError("private database URL"), None)
        self.assertNotIn("private", SafeJSONFormatter().format(record))


class ProductionConfigurationTests(SimpleTestCase):
    def check_config(self, **changes):
        environment = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "support_agent.production_settings",
            "DJANGO_DEBUG": "false",
            "DJANGO_SECRET_KEY": "test-secret-with-more-than-fifty-characters-for-check-only-12345",
            "DJANGO_ALLOWED_HOSTS": "localhost",
            "DATABASE_URL": "postgresql://app:password@db:5432/support_agent",
            "CELERY_BROKER_URL": "redis://:password@redis:6379/0",
            "CELERY_TASK_ALWAYS_EAGER": "false",
            "SIMULATOR_ENABLED": "false",
            "RELEASE_ID": "a" * 40,
            **changes,
        }
        return subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_secure_configuration_passes_deployment_checks(self):
        result = self.check_config()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_development_or_ambiguous_runtime_is_rejected(self):
        cases = [
            {"DJANGO_DEBUG": "true"},
            {"DJANGO_SECRET_KEY": "short"},
            {"DJANGO_ALLOWED_HOSTS": "*"},
            {"DATABASE_URL": "sqlite:///:memory:"},
            {"CELERY_TASK_ALWAYS_EAGER": "true"},
            {"SIMULATOR_ENABLED": "true"},
            {"RELEASE_ID": "latest"},
            {"API_THROTTLE_ANON_RATE": ""},
            {"API_THROTTLE_USER_RATE": "0/minute"},
            {"API_THROTTLE_USER_RATE": "invalid"},
            {"API_NUM_PROXIES": "-1"},
        ]
        for case in cases:
            with self.subTest(case=case):
                result = self.check_config(**case)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ImproperlyConfigured", result.stderr)

    def test_production_defaults_enable_redis_cache_and_proxy_aware_throttling(self):
        script = """
import django
django.setup()
from django.conf import settings
assert settings.CACHES["default"]["BACKEND"] == "django.core.cache.backends.redis.RedisCache"
assert settings.API_THROTTLE_ANON_RATE == "60/minute"
assert settings.API_THROTTLE_USER_RATE == "300/minute"
assert settings.REST_FRAMEWORK["NUM_PROXIES"] == 1
assert "support.throttling.DynamicAnonRateThrottle" in settings.REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"]
assert "support.throttling.DynamicUserRateThrottle" in settings.REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"]
print("production-throttling-ok")
"""
        environment = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "support_agent.production_settings",
            "DJANGO_DEBUG": "false",
            "DJANGO_SECRET_KEY": "test-secret-with-more-than-fifty-characters-for-check-only-12345",
            "DJANGO_ALLOWED_HOSTS": "localhost",
            "DATABASE_URL": "postgresql://app:password@db:5432/support_agent",
            "CELERY_BROKER_URL": "redis://:password@redis:6379/0",
            "CELERY_TASK_ALWAYS_EAGER": "false",
            "SIMULATOR_ENABLED": "false",
            "RELEASE_ID": "a" * 40,
        }
        result = subprocess.run(
            [sys.executable, "-c", script],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("production-throttling-ok", result.stdout)


class ApiSecurityAndThrottlingTests(TestCase):
    def setUp(self):
        cache.clear()
        user_model = get_user_model()
        org = Organization.objects.create(slug="sec-org", name="Security Org")
        self.user_a = user_model.objects.create_user(username="sec-op-a")
        self.user_b = user_model.objects.create_user(username="sec-op-b")
        Membership.objects.create(user=self.user_a, organization=org, role="operator")
        Membership.objects.create(user=self.user_b, organization=org, role="operator")
        self.token_a = Token.objects.create(user=self.user_a).key
        self.token_b = Token.objects.create(user=self.user_b).key

        c_org = ClinicalOrganization.objects.create(name="Security Clinical")
        self.clin_user = user_model.objects.create_user(username="sec-clin-a")
        ClinicalMembership.objects.create(
            user=self.clin_user, organization=c_org, role="coordinator"
        )
        self.clin_token = Token.objects.create(user=self.clin_user).key

    def tearDown(self):
        cache.clear()

    def test_valid_throttle_rate_rejects_malformed_or_zero_rates(self):
        for rate in ("1/s", "60/minute", "300/min", "1000/hour", "5000/day"):
            self.assertTrue(valid_throttle_rate(rate), rate)
        for bad in ("", None, 60, "0/minute", "-5/minute", "60/week", "minute/60", "10/minute "):
            self.assertFalse(valid_throttle_rate(bad), repr(bad))

    @override_settings(API_THROTTLE_USER_RATE="2/minute")
    def test_support_api_user_throttling_and_security_headers(self):
        client_a = APIClient()
        client_a.credentials(HTTP_AUTHORIZATION="Token " + self.token_a)
        for _ in range(2):
            resp = client_a.get("/api/operator/me/")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp["Cache-Control"], "no-store")
            self.assertEqual(resp["X-Content-Type-Options"], "nosniff")
            self.assertEqual(resp["Referrer-Policy"], "no-referrer")
        blocked = client_a.get("/api/operator/me/")
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["error"]["code"], "RATE_LIMITED")
        self.assertIn("Retry-After", blocked)
        self.assertEqual(blocked["X-Content-Type-Options"], "nosniff")
        self.assertEqual(blocked["Referrer-Policy"], "no-referrer")

        # Separate authenticated user keeps an independent throttle bucket.
        client_b = APIClient()
        client_b.credentials(HTTP_AUTHORIZATION="Token " + self.token_b)
        self.assertEqual(client_b.get("/api/operator/me/").status_code, 200)

    @override_settings(CLINICAL_SANDBOX_ENABLED=True, API_THROTTLE_USER_RATE="2/minute")
    def test_clinical_api_user_throttling_preserves_fail_closed_error_envelope(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Token " + self.clin_token)
        for _ in range(2):
            resp = client.get("/api/clinical/v1/me/")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp["Cache-Control"], "no-store")
            self.assertEqual(resp["X-Content-Type-Options"], "nosniff")
            self.assertEqual(resp["Referrer-Policy"], "no-referrer")
        blocked = client.get("/api/clinical/v1/me/")
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["error"]["code"], "RATE_LIMITED")
        self.assertIn("Retry-After", blocked)
        self.assertNotIn("details", blocked.json()["error"])

    @override_settings(CLINICAL_SANDBOX_ENABLED=False, API_THROTTLE_ANON_RATE="1/minute")
    def test_disabled_clinical_route_stays_404_and_never_reveals_existence_via_429(self):
        client = APIClient()
        for _ in range(3):
            self.assertEqual(client.get("/api/clinical/v1/me/").status_code, 404)

    @override_settings(API_THROTTLE_ANON_RATE="2/minute")
    def test_anon_and_invalid_token_brute_force_throttled_even_with_spoofed_xff(self):
        client = APIClient()
        # With default NUM_PROXIES=0, rotating X-Forwarded-For cannot bypass anon throttling.
        for idx in range(2):
            resp = client.get(
                "/api/operator/me/",
                HTTP_AUTHORIZATION="Token invalid-brute-force-guess-" + str(idx),
                HTTP_X_FORWARDED_FOR=f"198.51.100.{idx + 1}",
                REMOTE_ADDR="127.0.0.1",
            )
            self.assertEqual(resp.status_code, 401)
        throttled = client.get(
            "/api/operator/me/",
            HTTP_AUTHORIZATION="Token invalid-brute-force-guess-3",
            HTTP_X_FORWARDED_FOR="198.51.100.99",
            REMOTE_ADDR="127.0.0.1",
        )
        self.assertEqual(throttled.status_code, 429)
        self.assertEqual(throttled.json()["error"]["code"], "RATE_LIMITED")
        self.assertIn("Retry-After", throttled)

    @override_settings(
        API_THROTTLE_ANON_RATE="2/minute",
        REST_FRAMEWORK={**settings.REST_FRAMEWORK, "NUM_PROXIES": 1},
    )
    def test_single_proxy_mode_keys_on_proxy_appended_rightmost_ip(self):
        client = APIClient()
        for spoofed_left in ("198.51.100.1", "198.51.100.2"):
            resp = client.get(
                "/api/operator/me/",
                HTTP_X_FORWARDED_FOR=f"{spoofed_left}, 203.0.113.9",
                REMOTE_ADDR="127.0.0.1",
            )
            self.assertEqual(resp.status_code, 401)
        blocked = client.get(
            "/api/operator/me/",
            HTTP_X_FORWARDED_FOR="198.51.100.3, 203.0.113.9",
            REMOTE_ADDR="127.0.0.1",
        )
        self.assertEqual(blocked.status_code, 429)
        # Distinct rightmost client IP behind Caddy is unaffected.
        other_client = client.get(
            "/api/operator/me/",
            HTTP_X_FORWARDED_FOR="198.51.100.3, 203.0.113.10",
            REMOTE_ADDR="127.0.0.1",
        )
        self.assertEqual(other_client.status_code, 401)
