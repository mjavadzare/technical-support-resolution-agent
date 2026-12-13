from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from support.actions import PolicyError
from support.approvals import review_action
from support.demo import ensure_principal
from support.investigations import create_run
from support.models import (
    ActionExecution,
    Approval,
    Dispatch,
    Evidence,
    Job,
    Membership,
    ReportArtifact,
)
from support.processing import process_attempt
from support.recovery import execute_retry, reconcile_action
from support.tests.recovery_helpers import make_proposal
from support.tests.test_csv_report import EXPECTED_CONTENT


@override_settings(SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True)
class RecoveryTests(TestCase):
    def setUp(self):
        self.user, self.ticket, self.action = make_proposal()

    def approve(self, decision="approve"):
        return review_action(
            self.user,
            self.ticket.pk,
            self.action.pk,
            decision=decision,
            request_hash=self.action.request_hash,
            expected_job_version=self.action.expected_job_version,
        )[0]

    def execute(self, user=None, digest=None):
        return execute_retry(
            user or self.user,
            self.ticket.pk,
            self.action.pk,
            request_hash=digest or self.action.request_hash,
        )

    def test_approved_retry_resolves_only_with_real_attempt_and_verification(self):
        self.approve()
        original_attempt = self.ticket.job.current_attempt_id
        with self.captureOnCommitCallbacks(execute=True):
            self.execute()
        execution = ActionExecution.objects.get(action=self.action)
        self.action.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual((self.action.state, self.ticket.state), ("succeeded", "resolved"))
        self.assertNotEqual(execution.attempt_id, original_attempt)
        self.assertEqual(self.ticket.job.attempts.count(), 2)
        self.assertEqual(execution.idempotency_key, self.action.idempotency_key)
        self.assertEqual(execution.request_hash, self.action.request_hash)
        self.assertTrue(execution.verification.passed)
        self.assertEqual(execution.verification.artifact.payload["content"], EXPECTED_CONTENT)
        proof = execution.result["verification"]
        self.assertEqual(proof["action_id"], str(self.action.pk))
        self.assertEqual(proof["attempt_id"], str(execution.attempt_id))
        self.assertEqual(
            self.action.run.result["investigation_result"]["outcome"], "action_proposed"
        )

    def test_unapproved_and_rejected_actions_never_create_an_attempt(self):
        with self.assertRaises(PolicyError) as error:
            self.execute()
        self.assertEqual(error.exception.policy_code, "APPROVAL_REQUIRED")
        self.approve("reject")
        with self.assertRaises(PolicyError):
            self.execute()
        self.assertEqual(self.ticket.job.attempts.count(), 1)
        self.assertFalse(ActionExecution.objects.exists())

    def test_response_replay_ignores_expired_approval_and_changed_job_version(self):
        self.approve()
        with self.captureOnCommitCallbacks(execute=True):
            self.execute()
        Approval.objects.filter(action=self.action).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        with patch("support.recovery.publish_dispatch") as publish:
            for _ in range(3):
                replay = self.execute()
        self.assertEqual(replay.state, "succeeded")
        publish.assert_not_called()
        self.assertEqual(self.ticket.job.attempts.count(), 2)
        self.assertEqual(ActionExecution.objects.count(), 1)
        self.assertEqual(ReportArtifact.objects.count(), 1)
        with self.assertRaises(PolicyError) as error:
            self.execute(digest="0" * 64)
        self.assertEqual(error.exception.policy_code, "IDEMPOTENCY_CONFLICT")

    def test_first_execution_rechecks_approval_expiry_and_current_version(self):
        approval = self.approve()
        approval.expires_at = timezone.now() - timedelta(seconds=1)
        approval.save(update_fields=["expires_at"])
        with self.assertRaises(PolicyError) as error:
            self.execute()
        self.assertEqual(error.exception.policy_code, "APPROVAL_EXPIRED")
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "expired")
        self.user, self.ticket, self.action = make_proposal()
        self.approve()
        Job.objects.filter(pk=self.ticket.job_id).update(
            version=self.action.expected_job_version + 1
        )
        with self.assertRaises(PolicyError) as error:
            self.execute()
        self.assertEqual(error.exception.policy_code, "STALE_STATE")
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "invalidated")
        self.assertFalse(ActionExecution.objects.exists())

    def test_revoked_approver_cannot_be_replaced_by_another_callers_authority(self):
        self.approve()
        other = ensure_principal(
            "second-operator", self.ticket.organization, Membership.Role.OPERATOR
        )
        Membership.objects.filter(user=self.user).update(role="customer")
        with self.assertRaises(PolicyError) as error:
            self.execute(user=other)
        self.assertEqual(error.exception.policy_code, "APPROVER_REVOKED")
        self.assertFalse(ActionExecution.objects.exists())

    @override_settings(RETRY_LIMIT=0)
    def test_policy_changed_after_approval_is_enforced_at_execution(self):
        with override_settings(RETRY_LIMIT=1):
            self.approve()
        with self.assertRaises(PolicyError):
            self.execute()
        self.assertEqual(self.ticket.job.attempts.count(), 1)

    def test_attempt_and_outbox_creation_roll_back_together(self):
        self.approve()
        with (
            patch(
                "support.recovery.Dispatch.objects.create",
                side_effect=RuntimeError("simulated interruption"),
            ),
            self.assertRaises(RuntimeError),
        ):
            self.execute()
        self.assertEqual(self.ticket.job.attempts.count(), 1)
        self.assertFalse(ActionExecution.objects.exists())
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "authorized")
        self.execute()
        self.assertEqual(self.ticket.job.attempts.count(), 2)

    def test_crash_after_commit_keeps_one_attempt_and_pending_outbox(self):
        self.approve()
        with (
            patch(
                "support.recovery.publish_dispatch",
                side_effect=RuntimeError("simulated process exit"),
            ),
            self.assertRaises(RuntimeError),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.execute()
        execution = ActionExecution.objects.get(action=self.action)
        self.assertEqual(execution.attempt.dispatch.state, Dispatch.State.PENDING)
        self.assertEqual(self.ticket.job.attempts.count(), 2)
        self.execute()
        self.assertEqual(self.ticket.job.attempts.count(), 2)

    def test_reconciliation_can_resume_after_report_commit_and_verification_crash(self):
        self.approve()
        self.execute()
        execution = ActionExecution.objects.get(action=self.action)
        process_attempt(execution.attempt_id)
        with (
            patch(
                "support.recovery.verify_report",
                side_effect=RuntimeError("simulated verification crash"),
            ),
            self.assertRaises(RuntimeError),
        ):
            reconcile_action(self.action.pk)
        self.action.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual((self.action.state, self.ticket.state), ("dispatching", "executing"))
        reconcile_action(self.action.pk)
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "succeeded")
        self.assertEqual(ReportArtifact.objects.count(), 1)
        self.assertEqual(self.ticket.job.attempts.count(), 2)

    def test_failed_attempt_or_corrupt_report_escalates_without_new_retry(self):
        for corrupt in [False, True]:
            if corrupt:
                self.user, self.ticket, self.action = make_proposal()
            self.approve()
            self.execute()
            execution = ActionExecution.objects.get(action=self.action)
            if corrupt:
                process_attempt(execution.attempt_id)
                artifact = ReportArtifact.objects.get(attempt=execution.attempt)
                artifact.payload["content"]["total_amount"] = "999.00"
                artifact.save(update_fields=["payload"])
            else:
                execution.attempt.state = "failed"
                execution.attempt.failure_code = "DEPENDENCY_UNAVAILABLE"
                execution.attempt.save(update_fields=["state", "failure_code"])
                Job.objects.filter(pk=self.ticket.job_id).update(state="failed")
            reconcile_action(self.action.pk)
            self.action.refresh_from_db()
            self.ticket.refresh_from_db()
            execution.refresh_from_db()
            self.assertEqual((self.action.state, self.ticket.state), ("failed", "escalated"))
            self.assertEqual(
                execution.result["escalation_reason"],
                "verification_failed" if corrupt else "action_failed",
            )
            self.assertIsNone(execution.result["verification"])
            self.assertEqual(self.ticket.job.attempts.count(), 2)

    def test_deadline_is_unknown_not_a_second_attempt_and_late_proof_is_reconciled(self):
        self.approve()
        self.execute()
        execution = ActionExecution.objects.get(action=self.action)
        execution.deadline_at = timezone.now() - timedelta(seconds=1)
        execution.save(update_fields=["deadline_at"])
        reconcile_action(self.action.pk)
        evidence_count = Evidence.objects.count()
        reconcile_action(self.action.pk)
        self.assertEqual(Evidence.objects.count(), evidence_count)
        self.action.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual((self.action.state, self.ticket.state), ("unknown", "escalated"))
        self.assertEqual(self.ticket.job.attempts.count(), 2)
        process_attempt(execution.attempt_id)
        reconcile_action(self.action.pk)
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "succeeded")

    @override_settings(OPENAI_API_KEY="unit-test-never-sent", OPENAI_MODEL="unit-test")
    def test_new_investigation_invalidates_unexecuted_approval(self):
        self.approve()
        create_run(self.user, self.ticket.pk)
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "invalidated")
        with self.assertRaises(PolicyError):
            self.execute()
        self.assertEqual(self.ticket.job.attempts.count(), 1)

    @override_settings(OPENAI_API_KEY="unit-test-never-sent", OPENAI_MODEL="unit-test")
    def test_unknown_execution_blocks_new_investigation_until_reconciled(self):
        self.approve()
        self.execute()
        ActionExecution.objects.filter(action=self.action).update(
            deadline_at=timezone.now() - timedelta(seconds=1)
        )
        reconcile_action(self.action.pk)
        with self.assertRaises(PolicyError) as error:
            create_run(self.user, self.ticket.pk)
        self.assertEqual(error.exception.policy_code, "EXECUTION_UNRESOLVED")
