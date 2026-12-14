import io
from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from kombu.exceptions import OperationalError

from support.approvals import review_action
from support.models import ActionExecution, Dispatch, Membership, ReportArtifact
from support.recovery import execute_retry
from support.tasks import generate_report
from support.tests.recovery_helpers import make_proposal
from support.tests.test_csv_report import EXPECTED_CONTENT


@override_settings(
    SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True, ACTION_REDISPATCH_SECONDS=0
)
class RecoveryCommandTests(TestCase):
    def setUp(self):
        self.user, self.ticket, self.action = make_proposal()
        review_action(
            self.user,
            self.ticket.pk,
            self.action.pk,
            decision="approve",
            request_hash=self.action.request_hash,
            expected_job_version=self.action.expected_job_version,
        )

    def execute(self):
        return execute_retry(
            self.user, self.ticket.pk, self.action.pk, request_hash=self.action.request_hash
        )

    def recover(self):
        call_command("recover_actions", stdout=io.StringIO())

    def test_approved_intent_is_resumed_after_request_interruption(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.recover()
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "succeeded")
        self.assertEqual(self.ticket.job.attempts.count(), 2)

    def test_broker_outage_recovers_the_same_pending_attempt(self):
        with (
            patch(
                "support.tasks.generate_report.apply_async",
                side_effect=OperationalError("simulated broker outage"),
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.execute()
        execution = ActionExecution.objects.get(action=self.action)
        self.assertEqual(execution.attempt.dispatch.state, "pending")
        self.recover()
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "succeeded")
        self.assertEqual(self.ticket.job.attempts.count(), 2)
        self.assertEqual(
            ActionExecution.objects.get(action=self.action).attempt_id, execution.attempt_id
        )

    def test_worker_crash_after_running_state_repeats_only_pure_calculation(self):
        with (
            patch(
                "support.processing.build_content",
                side_effect=RuntimeError("simulated worker interruption"),
            ),
            self.assertRaises(RuntimeError),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.execute()
        execution = ActionExecution.objects.get(action=self.action)
        self.assertEqual(execution.attempt.state, "running")
        self.recover()
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "succeeded")
        self.assertEqual(self.ticket.job.attempts.count(), 2)
        self.assertEqual(
            ReportArtifact.objects.get(attempt=execution.attempt).payload["content"],
            EXPECTED_CONTENT,
        )

    def test_accepted_message_with_lost_publish_response_is_not_executed_twice(self):
        def accepted_then_lost(*, args, **kwargs):
            generate_report.apply(args=args)
            raise OperationalError("simulated lost publish response")

        with (
            patch("support.tasks.generate_report.apply_async", side_effect=accepted_then_lost),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.execute()
        self.recover()
        with patch("support.tasks.generate_report.apply_async") as publish:
            call_command("dispatch_pending", stdout=io.StringIO())
        publish.assert_not_called()
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "succeeded")
        self.assertEqual(self.ticket.job.attempts.count(), 2)
        self.assertEqual(ReportArtifact.objects.count(), 1)

    def test_expired_execution_suspends_outbox_and_never_blindly_republishes(self):
        self.execute()
        execution = ActionExecution.objects.get(action=self.action)
        execution.deadline_at = timezone.now() - timedelta(seconds=1)
        execution.save(update_fields=["deadline_at"])
        with patch("support.tasks.generate_report.apply_async") as publish:
            call_command("dispatch_pending", stdout=io.StringIO())
            self.recover()
        publish.assert_not_called()
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "unknown")
        self.assertEqual(Dispatch.objects.get(attempt=execution.attempt).state, "suspended")
        self.assertEqual(self.ticket.job.attempts.count(), 2)

    def test_revoked_approver_is_invalidated_without_execution(self):
        Membership.objects.filter(user=self.user).update(role="customer")
        with patch("support.tasks.generate_report.apply_async") as publish:
            self.recover()
        publish.assert_not_called()
        self.action.refresh_from_db()
        self.assertEqual(
            (self.action.state, self.action.error_code), ("invalidated", "APPROVER_REVOKED")
        )
        self.assertFalse(ActionExecution.objects.exists())

    def test_unknown_execution_does_not_starve_new_approval_in_bounded_recovery(self):
        self.execute()
        execution = ActionExecution.objects.get(action=self.action)
        execution.deadline_at = timezone.now() - timedelta(seconds=1)
        execution.save(update_fields=["deadline_at"])
        self.recover()
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "unknown")
        user, ticket, action = make_proposal()
        review_action(
            user,
            ticket.pk,
            action.pk,
            decision="approve",
            request_hash=action.request_hash,
            expected_job_version=action.expected_job_version,
        )
        with self.captureOnCommitCallbacks(execute=True):
            call_command("recover_actions", limit=1, stdout=io.StringIO())
        action.refresh_from_db()
        self.assertEqual(action.state, "succeeded")
        self.assertEqual(ticket.job.attempts.count(), 2)
