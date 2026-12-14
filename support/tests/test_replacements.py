import io
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from kombu.exceptions import OperationalError
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from support.actions import PolicyError
from support.demo import VALID_INPUT, ensure_principal
from support.models import (
    InvestigationRun,
    Job,
    Membership,
    ReplacementUpload,
    ReportArtifact,
    Ticket,
    Verification,
)
from support.processing import process_attempt
from support.replacements import reconcile_replacement, replace_upload
from support.tests.replacement_helpers import waiting_ticket


@override_settings(
    CELERY_TASK_ALWAYS_EAGER=True, SIMULATOR_ENABLED=False, ACTION_REDISPATCH_SECONDS=0
)
class ReplacementTests(TestCase):
    def setUp(self):
        self.customer, self.operator, self.ticket = waiting_ticket()
        self.client = APIClient()
        self.login(self.customer)
        self.url = f"/api/tickets/{self.ticket.pk}/replacements/"
        self.values = dict(
            request_id=uuid.uuid4(),
            expected_job_id=self.ticket.job_id,
            expected_ticket_version=self.ticket.version,
            expected_job_version=self.ticket.job.version,
        )

    def login(self, user):
        self.client.credentials(
            HTTP_AUTHORIZATION="Token " + Token.objects.get_or_create(user=user)[0].key
        )

    def post(self, raw=VALID_INPUT, **changes):
        values = {key: str(value) for key, value in {**self.values, **changes}.items()}
        return self.client.post(
            self.url,
            {**values, "file": SimpleUploadedFile("corrected.csv", raw, content_type="text/csv")},
            format="multipart",
        )

    def replace(self, raw=VALID_INPUT, **changes):
        return replace_upload(self.customer, self.ticket.pk, raw, **{**self.values, **changes})[0]

    def test_corrected_report_preserves_original_and_response_replay_creates_nothing(self):
        before = Job.objects.filter(pk=self.ticket.job_id).values().get()
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn(response.data["outcome"], {"processing", "resolved"})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.state, "resolved")
        self.assertEqual(Job.objects.filter(pk=before["id"]).values().get(), before)
        self.assertGreater(self.ticket.job.version, before["version"])
        self.assertEqual(self.ticket.job.requester_id, self.customer.pk)
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual((ReplacementUpload.objects.count(), Job.objects.count()), (1, 2))
        self.assertTrue(ReplacementUpload.objects.get().verification.passed)
        self.assertEqual(
            self.ticket.job.artifacts.get().payload["content"]["total_amount"], "30.00"
        )

    def test_operator_can_submit_on_behalf_of_original_customer(self):
        self.login(self.operator)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post().status_code, 201)
        replacement = ReplacementUpload.objects.get()
        self.assertEqual(replacement.uploaded_by_id, self.operator.pk)
        self.assertEqual(replacement.job.requester_id, self.customer.pk)
        self.assertTrue(replacement.verification.passed)

    def test_scoped_history_is_read_only_and_current_proof_is_not_from_previous_input(self):
        previous = self.ticket.job_id
        replacement = self.replace()
        self.login(self.operator)
        before = Verification.objects.count()
        detail = self.client.get(f"/api/operator/tickets/{self.ticket.pk}/").data
        self.assertIsNone(detail["verification"])
        self.assertTrue(detail["replacement_pending"])
        self.assertEqual(detail["replacements"][0]["previous_job_id"], str(previous))
        history = self.client.get(self.url).data["results"]
        self.assertEqual(history[0]["job_id"], str(replacement.job_id))
        self.assertEqual(Verification.objects.count(), before)
        self.assertEqual(self.client.get(f"/api/jobs/{previous}/").status_code, 404)

    def test_scope_and_strict_arguments_deny_other_customer_and_foreign_operator(self):
        stranger = ensure_principal("stranger", self.ticket.organization, Membership.Role.CUSTOMER)
        self.login(stranger)
        self.assertEqual(self.post().status_code, 404)
        _, foreign, _ = waiting_ticket()
        self.login(foreign)
        self.assertEqual(self.post().status_code, 404)
        self.login(self.customer)
        self.assertEqual(self.post(fault_mode="transient_dependency").status_code, 400)
        self.assertFalse(ReplacementUpload.objects.exists())

    def test_unchanged_stale_oversized_and_conflicting_replay_inputs_are_denied(self):
        for raw, changes, status in [
            (bytes(self.ticket.job.input_bytes), {}, 409),
            (VALID_INPUT, {"expected_job_version": 999}, 409),
            (b"x" * 1_048_577, {}, 400),
        ]:
            with self.subTest(status=status):
                self.assertEqual(self.post(raw, **changes).status_code, status)
        self.replace()
        self.assertEqual(self.post(VALID_INPUT + b"\n").status_code, 409)
        self.assertEqual(Job.objects.count(), 2)

    def test_invalid_replacement_waits_for_another_correction(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.post(b"record_id,amount\nr-001,2.00\n")
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.state, "waiting_on_customer")
        bad_job = self.ticket.job
        self.values = dict(
            request_id=uuid.uuid4(),
            expected_job_id=bad_job.pk,
            expected_ticket_version=self.ticket.version,
            expected_job_version=bad_job.version,
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post().status_code, 201)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.state, "resolved")
        self.assertEqual(
            list(
                ReplacementUpload.objects.order_by("created_at").values_list("outcome", flat=True)
            ),
            ["waiting_on_customer", "resolved"],
        )
        bad_job.refresh_from_db()
        self.assertEqual(bad_job.state, "failed")

    def test_active_investigation_or_non_waiting_ticket_cannot_replace_input(self):
        run = InvestigationRun.objects.create(
            ticket=self.ticket, principal=self.operator, model="no-model", budget={}
        )
        self.assertEqual(self.post().data["error"]["code"], "INVESTIGATION_ACTIVE")
        run.state = "failed"
        run.save()
        Ticket.objects.filter(pk=self.ticket.pk).update(state="escalated")
        self.assertEqual(self.post().status_code, 409)
        self.assertEqual(Job.objects.count(), 1)

    def test_outage_and_recovery_publish_the_same_attempt(self):
        with (
            patch(
                "support.tasks.generate_report.apply_async",
                side_effect=OperationalError("private broker data"),
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.post()
        self.assertEqual(response.status_code, 201)
        replacement = ReplacementUpload.objects.get()
        self.assertEqual(replacement.attempt.dispatch.state, "pending")
        call_command("recover_replacements", stdout=io.StringIO())
        replacement.refresh_from_db()
        self.assertEqual(replacement.outcome, "resolved")
        self.assertEqual(replacement.job.attempts.count(), 1)

    def test_completion_after_worker_interruption_reconciles_without_republishing(self):
        replacement = self.replace()
        process_attempt(replacement.attempt_id)
        with patch("support.tasks.generate_report.apply_async") as publish:
            call_command("recover_replacements", stdout=io.StringIO())
        publish.assert_not_called()
        replacement.refresh_from_db()
        self.assertEqual(replacement.outcome, "resolved")
        reconcile_replacement(replacement.attempt_id)
        self.assertEqual(Verification.objects.count(), 1)

    def test_unknown_outcome_suspends_dispatch_but_late_completion_can_be_verified(self):
        replacement = self.replace()
        ReplacementUpload.objects.filter(pk=replacement.pk).update(
            deadline_at=timezone.now() - timedelta(seconds=1)
        )
        with patch("support.tasks.generate_report.apply_async") as publish:
            call_command("dispatch_pending", stdout=io.StringIO())
            call_command("recover_replacements", stdout=io.StringIO())
        publish.assert_not_called()
        replacement.refresh_from_db()
        self.assertEqual(replacement.outcome, "unknown")
        self.assertIsNone(replacement.finished_at)
        self.assertEqual(replacement.attempt.dispatch.state, "suspended")
        process_attempt(replacement.attempt_id)
        reconcile_replacement(replacement.attempt_id)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.state, "resolved")

    def test_corrupted_artifact_does_not_close_ticket(self):
        replacement = self.replace()
        process_attempt(replacement.attempt_id)
        artifact = ReportArtifact.objects.get(job=replacement.job)
        artifact.payload["content"]["total_amount"] = "999.00"
        artifact.save()
        reconcile_replacement(replacement.attempt_id)
        replacement.refresh_from_db()
        self.assertEqual(replacement.outcome, "escalated")
        self.assertFalse(replacement.verification.passed)

    def test_transaction_failure_preserves_binding_and_never_publishes(self):
        original_job_id = self.ticket.job_id
        with (
            patch("support.models.Ticket.save", side_effect=RuntimeError("interrupted")),
            patch("support.processing.publish_dispatch") as publish,
        ):
            with self.assertRaises(RuntimeError), self.captureOnCommitCallbacks(execute=True):
                self.replace()
        publish.assert_not_called()
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.job_id, original_job_id)
        self.assertEqual(Job.objects.count(), 1)
        self.assertFalse(ReplacementUpload.objects.exists())


@skipUnless(connection.vendor == "postgresql", "Replacement row locks require PostgreSQL.")
class ConcurrentReplacementTests(TransactionTestCase):
    def parallel_upload(self, *, shared_id):
        customer, _, ticket = waiting_ticket()
        barrier = Barrier(2)
        request_id = uuid.uuid4()

        def upload(index):
            try:
                barrier.wait(timeout=10)
                return replace_upload(
                    customer,
                    ticket.pk,
                    VALID_INPUT,
                    request_id=request_id if shared_id else uuid.uuid4(),
                    expected_job_id=ticket.job_id,
                    expected_ticket_version=ticket.version,
                    expected_job_version=ticket.job.version,
                )[1]
            except PolicyError as exc:
                return exc.policy_code
            finally:
                connections["default"].close()

        with (
            patch("support.processing.publish_dispatch"),
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            futures = [executor.submit(upload, index) for index in range(2)]
            result = [future.result(timeout=20) for future in futures]
        self.assertEqual((Job.objects.count(), ReplacementUpload.objects.count()), (2, 1))
        return result

    def test_concurrent_duplicate_request_has_one_creator(self):
        self.assertCountEqual(self.parallel_upload(shared_id=True), [True, False])

    def test_concurrent_different_requests_cannot_fork_ticket_lineage(self):
        self.assertCountEqual(self.parallel_upload(shared_id=False), [True, "STALE_REPLACEMENT"])
