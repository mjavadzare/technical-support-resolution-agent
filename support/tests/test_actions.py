from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import NotFound

from support.actions import PolicyError, propose_retry
from support.models import Action, InvestigationRun, Job, Membership, Organization, Runbook
from support.observations import ObservationTools
from support.processing import submit_upload
from support.tests.test_csv_report import VALID_CSV


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, SIMULATOR_ENABLED=True)
class ProposalTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(name="Operator", slug="operator")
        self.user = get_user_model().objects.create_user(username="operator")
        Membership.objects.create(
            user=self.user, organization=self.organization, role=Membership.Role.OPERATOR
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.ticket = submit_upload(self.user, VALID_CSV, "Retry?", Job.Fault.TRANSIENT)
        self.ticket.job.refresh_from_db()
        self.run = InvestigationRun.objects.create(
            ticket=self.ticket,
            principal=self.user,
            model="scripted-test",
            state=InvestigationRun.State.RUNNING,
            budget={},
            deadline_at=timezone.now() + timedelta(seconds=90),
        )
        Runbook.objects.create(
            slug="dependency", failure_code="DEPENDENCY_UNAVAILABLE", title="Retry", content="Retry"
        )
        self.tools = ObservationTools(self.user, self.ticket.pk, run=self.run)
        self.ids = [
            self.tools.get_job(self.ticket.job_id)["evidence_id"],
            self.tools.get_job_events(self.ticket.job_id)["evidence_id"],
            self.tools.search_runbooks(failure_code="DEPENDENCY_UNAVAILABLE")["evidence_id"],
        ]

    def propose(self, **kwargs):
        args = {
            "user": self.user,
            "run": self.run,
            "job_id": self.ticket.job_id,
            "expected_job_version": self.ticket.job.version,
            "reason": "Dependency failed; the runbook permits a reviewed retry.",
            "evidence_ids": self.ids,
        }
        return propose_retry(**(args | kwargs))

    def test_proposal_is_durable_idempotent_and_never_executes(self):
        original = (self.ticket.job.version, self.ticket.job.current_attempt_id)
        action = self.propose()
        self.assertEqual(action.pk, self.propose().pk)
        self.assertEqual(Action.objects.count(), 1)
        self.assertEqual(action.state, "pending_approval")
        self.assertEqual(len(action.request_hash), 64)
        self.ticket.job.refresh_from_db()
        self.assertEqual(original, (self.ticket.job.version, self.ticket.job.current_attempt_id))
        self.assertEqual(self.ticket.job.attempts.count(), 1)

    def test_stale_version_and_changed_request_are_rejected(self):
        with self.assertRaises(PolicyError) as error:
            self.propose(expected_job_version=1)
        self.assertEqual(error.exception.policy_code, "STALE_STATE")
        self.propose()
        with self.assertRaises(PolicyError) as error:
            self.propose(reason="Different request")
        self.assertEqual(error.exception.policy_code, "IDEMPOTENCY_CONFLICT")

    def test_evidence_must_belong_to_same_run(self):
        alien = ObservationTools(self.user, self.ticket.pk).get_job(self.ticket.job_id)
        with self.assertRaises(PolicyError):
            self.propose(evidence_ids=[alien["evidence_id"], *self.ids[1:]])
        with self.assertRaises(PolicyError):
            self.propose(evidence_ids=["invalid"])
        with self.assertRaises(PolicyError):
            self.propose(evidence_ids=[self.ids[0]] * 3)

    def test_matching_event_and_scoped_runbook_are_required(self):
        with self.assertRaises(PolicyError):
            self.propose(evidence_ids=self.ids[:2])
        self.run.evidence.filter(tool_name="get_job_events").update(observation={"events": []})
        with self.assertRaises(PolicyError):
            self.propose()

    def test_customer_and_completed_or_expired_run_cannot_propose(self):
        Membership.objects.filter(user=self.user).update(role=Membership.Role.CUSTOMER)
        with self.assertRaises(NotFound):
            self.propose()
        Membership.objects.filter(user=self.user).update(role=Membership.Role.OPERATOR)
        self.run.state = InvestigationRun.State.COMPLETED
        self.run.save(update_fields=["state"])
        with self.assertRaises(PolicyError):
            self.propose()
        self.run.state = InvestigationRun.State.RUNNING
        self.run.deadline_at = timezone.now() - timedelta(seconds=1)
        self.run.save(update_fields=["state", "deadline_at"])
        with self.assertRaises(PolicyError):
            self.propose()

    @override_settings(RETRY_LIMIT=0)
    def test_retry_budget_is_server_policy(self):
        with self.assertRaises(PolicyError):
            self.propose()
        self.assertFalse(Action.objects.exists())

    def test_invalid_input_never_becomes_retryable(self):
        attempt = self.ticket.job.current_attempt
        attempt.failure_code = "INPUT_VALIDATION_FAILED"
        attempt.save(update_fields=["failure_code"])
        with self.assertRaises(PolicyError):
            self.propose()
