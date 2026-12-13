from unittest.mock import patch

from django.test import TestCase, override_settings
from redis.exceptions import ConnectionError


class HealthTests(TestCase):
    def test_liveness_does_not_require_broker(self):
        self.assertEqual(self.client.get("/health/live/").status_code, 200)

    @override_settings(CELERY_TASK_ALWAYS_EAGER=True)
    def test_inline_readiness_checks_database(self):
        response = self.client.get("/health/ready/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["dependencies"]["broker"], "inline-mode")

    @override_settings(CELERY_TASK_ALWAYS_EAGER=False)
    @patch("support.health.Redis.from_url", side_effect=ConnectionError("private connection data"))
    def test_broker_failure_is_unready_without_exposing_exception(self, mocked):
        response = self.client.get("/health/ready/")
        self.assertEqual(response.status_code, 503)
        self.assertNotContains(response, "private connection data", status_code=503)
