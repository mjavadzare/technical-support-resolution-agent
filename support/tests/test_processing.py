import copy
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from kombu.exceptions import OperationalError
from rest_framework.exceptions import PermissionDenied

from support.models import (
    Dispatch,
    Job,
    JobEvent,
    JobState,
    Membership,
    Organization,
    ReportArtifact,
)
from support.processing import process_attempt, publish_dispatch, submit_upload, verify_report
from support.tests.test_csv_report import EXPECTED_CONTENT, VALID_CSV


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, SIMULATOR_ENABLED=True)
class ProcessingTests(TestCase):
    def setUp(self):
        organization = Organization.objects.create(name="Demo", slug="demo")
        self.user = get_user_model().objects.create_user(username="operator")
        Membership.objects.create(
            user=self.user, organization=organization, role=Membership.Role.OPERATOR
        )

    def submit(self, raw=VALID_CSV, fault=Job.Fault.NONE):
        with self.captureOnCommitCallbacks(execute=True):
            ticket = submit_upload(self.user, raw, "Where is my report?", fault)
        ticket.refresh_from_db()
        return ticket

    def test_successful_report_matches_hand_calculated_fixture(self):
        ticket = self.submit()
        self.assertEqual(ticket.job.state, JobState.SUCCEEDED)
        self.assertEqual(ticket.job.artifacts.get().payload["content"], EXPECTED_CONTENT)
        self.assertTrue(verify_report(ticket).passed)

    def test_invalid_input_is_a_typed_failure_without_artifact(self):
        ticket = self.submit(b"record_id,category\nr1,private-value\n")
        attempt = ticket.job.current_attempt
        self.assertEqual(attempt.failure_code, "INPUT_VALIDATION_FAILED")
        self.assertEqual(attempt.validation_errors[0]["field"], "amount")
        self.assertNotIn("private-value", str(attempt.validation_errors))
        self.assertFalse(ticket.job.artifacts.exists())
        self.assertFalse(verify_report(ticket).passed)

    def test_transient_dependency_fault_fails_first_attempt(self):
        ticket = self.submit(fault=Job.Fault.TRANSIENT)
        self.assertEqual(ticket.job.current_attempt.failure_code, "DEPENDENCY_UNAVAILABLE")
        self.assertFalse(ticket.job.artifacts.exists())

    def test_queue_delay_is_explicitly_held_and_observations_are_labeled(self):
        ticket = self.submit(fault=Job.Fault.QUEUE_DELAY)
        self.assertEqual(ticket.job.state, JobState.QUEUED)
        self.assertEqual(ticket.job.current_attempt.dispatch.state, Dispatch.State.HELD)
        self.assertTrue(ticket.job.events.get(code="WORKER_OBSERVATION").details["simulated"])

    @override_settings(SIMULATOR_ENABLED=False)
    def test_fault_injection_is_denied_outside_simulator(self):
        with self.assertRaises(PermissionDenied):
            self.submit(fault=Job.Fault.TRANSIENT)
        self.assertFalse(Job.objects.exists())

    def test_customer_cannot_inject_faults(self):
        Membership.objects.filter(user=self.user).update(role=Membership.Role.CUSTOMER)
        self.user.refresh_from_db()
        with self.assertRaises(PermissionDenied):
            self.submit(fault=Job.Fault.TRANSIENT)

    def test_duplicate_delivery_preserves_single_artifact_and_terminal_event(self):
        ticket = self.submit()
        process_attempt(ticket.job.current_attempt_id)
        self.assertEqual(ReportArtifact.objects.count(), 1)
        self.assertEqual(JobEvent.objects.filter(code="REPORT_GENERATED").count(), 1)

    @patch(
        "support.tasks.generate_report.apply_async",
        side_effect=OperationalError("secret broker URL"),
    )
    def test_broker_failure_keeps_durable_pending_dispatch(self, mocked):
        ticket = self.submit()
        dispatch = ticket.job.current_attempt.dispatch
        self.assertEqual(dispatch.state, Dispatch.State.PENDING)
        self.assertEqual(dispatch.last_error, "UPSTREAM_UNAVAILABLE")
        self.assertNotIn("secret", dispatch.last_error)
        self.assertEqual(ticket.job.state, JobState.QUEUED)
        mocked.side_effect = None
        mocked.return_value = None
        self.assertTrue(publish_dispatch(dispatch.pk))

    def test_tampered_artifact_content_cannot_pass_verification(self):
        ticket = self.submit()
        artifact = ticket.job.artifacts.get()
        payload = copy.deepcopy(artifact.payload)
        payload["content"]["total_amount"] = "999.00"
        artifact.payload = payload
        artifact.save(update_fields=["payload"])
        result = verify_report(ticket)
        self.assertFalse(result.passed)
        self.assertFalse(result.checks["content_valid"])

    def test_mismatched_input_or_attempt_cannot_pass_verification(self):
        ticket = self.submit()
        artifact = ticket.job.artifacts.get()
        artifact.payload["attempt_id"] = "another-attempt"
        artifact.save(update_fields=["payload"])
        self.assertFalse(verify_report(ticket).checks["request_matches"])

    def test_missing_artifact_cannot_resolve_successful_job(self):
        ticket = self.submit()
        ticket.job.artifacts.all().delete()
        self.assertFalse(verify_report(ticket).passed)

    def test_boolean_row_count_is_not_an_integer_report_count(self):
        ticket = self.submit(b"record_id,category,amount\na,x,1\n")
        artifact = ticket.job.artifacts.get()
        artifact.payload["content"]["row_count"] = True
        artifact.save(update_fields=["payload"])
        self.assertFalse(verify_report(ticket).checks["schema_valid"])
