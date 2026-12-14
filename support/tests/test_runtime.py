import json
import logging
import os
import subprocess
import sys
from unittest.mock import Mock

from django.core.exceptions import DisallowedHost
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from support.runtime import RequestBoundaryMiddleware, SafeJSONFormatter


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
        ]
        for case in cases:
            with self.subTest(case=case):
                result = self.check_config(**case)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ImproperlyConfigured", result.stderr)
