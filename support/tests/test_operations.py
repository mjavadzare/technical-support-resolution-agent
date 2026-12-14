import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from support.approvals import review_action
from support.models import ActionExecution, ServiceHeartbeat
from support.operations import maintenance_cycle, maintenance_lock, record_heartbeat
from support.tests.recovery_helpers import make_proposal


@override_settings(
    CELERY_TASK_ALWAYS_EAGER=True, RELEASE_ID="a" * 40, OPERATIONS_MAX_AGE_SECONDS=120
)
class OperationsTests(TestCase):
    def test_worker_must_answer_and_both_services_must_be_fresh_on_current_release(self):
        self.assertEqual(self.client.get("/health/operations/").status_code, 503)
        for name in ("worker", "maintenance"):
            record_heartbeat(name, timezone.now())
        response = self.client.get("/health/operations/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response.json(), {"status": "ok"})
        for change in [
            {"release_id": "old-release"},
            {"healthy": False},
            {"observed_at": timezone.now() - timedelta(seconds=121)},
        ]:
            with self.subTest(change=change):
                ServiceHeartbeat.objects.filter(name="worker").update(**change)
                self.assertEqual(self.client.get("/health/operations/").status_code, 503)
                ServiceHeartbeat.objects.filter(name="worker").delete()
                record_heartbeat("worker", timezone.now())

    def test_old_queued_task_cannot_refresh_health_or_replace_newer_observation(self):
        observed = timezone.now() - timedelta(seconds=5)
        record_heartbeat("worker", observed)
        record_heartbeat("worker", observed - timedelta(seconds=1), healthy=False)
        heartbeat = ServiceHeartbeat.objects.get(name="worker")
        self.assertEqual(heartbeat.observed_at, observed)
        self.assertTrue(heartbeat.healthy)
        ServiceHeartbeat.objects.all().delete()
        record_heartbeat("worker", timezone.now() - timedelta(seconds=121))
        record_heartbeat("worker", timezone.now() + timedelta(seconds=10))
        self.assertFalse(ServiceHeartbeat.objects.exists())

    @override_settings(SIMULATOR_ENABLED=True)
    @patch("support.tasks.worker_heartbeat.apply_async")
    def test_maintenance_resumes_only_existing_approved_intent(self, heartbeat):
        user, ticket, action = make_proposal()
        with self.captureOnCommitCallbacks(execute=True):
            result = maintenance_cycle(20)
        self.assertEqual(result["status"], "ok")
        self.assertFalse(ActionExecution.objects.exists())
        review_action(
            user,
            ticket.pk,
            action.pk,
            decision="approve",
            request_hash=action.request_hash,
            expected_job_version=action.expected_job_version,
        )
        with self.captureOnCommitCallbacks(execute=True):
            maintenance_cycle(20)
        action.refresh_from_db()
        self.assertEqual(action.state, "succeeded")
        self.assertEqual(ticket.job.attempts.count(), 2)

    @patch("support.operations.call_command", side_effect=RuntimeError("private token"))
    @patch("support.tasks.worker_heartbeat.apply_async")
    def test_errors_are_redacted_and_mark_cycle_unhealthy(self, heartbeat, commands):
        result = maintenance_cycle(5)
        self.assertEqual(result["status"], "degraded")
        self.assertNotIn("private", json.dumps(result))
        self.assertFalse(ServiceHeartbeat.objects.get(name="maintenance").healthy)
        self.assertEqual(commands.call_count, 4)

    @patch("support.operations.maintenance_lock")
    @patch("support.tasks.worker_heartbeat.apply_async")
    def test_duplicate_scheduler_does_not_run_or_update_health(self, heartbeat, lock):
        lock.return_value.__enter__.return_value = False
        self.assertEqual(maintenance_cycle(5)["status"], "skipped")
        heartbeat.assert_not_called()
        self.assertFalse(ServiceHeartbeat.objects.exists())

    def test_invalid_bounds_fail_without_work(self):
        with self.assertRaisesMessage(Exception, "Limit must"):
            call_command("run_maintenance", once=True, limit=101, stdout=io.StringIO())


@skipUnless(connection.vendor == "postgresql", "Session advisory lock requires PostgreSQL.")
class MaintenanceLockTests(TransactionTestCase):
    def test_competing_connection_skips_and_can_acquire_after_release(self):
        def acquire():
            try:
                with maintenance_lock() as acquired:
                    return acquired
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with maintenance_lock() as acquired:
                self.assertTrue(acquired)
                self.assertFalse(executor.submit(acquire).result(timeout=10))
            self.assertTrue(executor.submit(acquire).result(timeout=10))
