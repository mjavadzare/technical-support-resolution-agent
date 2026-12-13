from datetime import timedelta

from django.http import Http404
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import NotFound

from support.actions import PolicyError
from support.approvals import review_action
from support.models import Action, Approval, Membership
from support.tests.recovery_helpers import make_proposal


@override_settings(SIMULATOR_ENABLED=True)
class ApprovalTests(TestCase):
    def setUp(self):
        self.user, self.ticket, self.action = make_proposal()

    def review(self, **overrides):
        values = {
            "decision": "approve",
            "request_hash": self.action.request_hash,
            "expected_job_version": self.action.expected_job_version,
            "comment": "Checked the evidence.",
        }
        return review_action(self.user, self.ticket.pk, self.action.pk, **(values | overrides))

    def test_approval_is_bound_immutable_and_does_not_execute(self):
        approval, created = self.review()
        replay, replay_created = self.review()
        self.assertEqual((created, replay_created), (True, False))
        self.assertEqual(approval.pk, replay.pk)
        self.assertEqual(approval.expires_at, replay.expires_at)
        self.assertLessEqual(approval.expires_at, self.action.expires_at)
        self.assertEqual(approval.approver, self.user)
        self.assertEqual(approval.request_hash, self.action.request_hash)
        self.assertEqual(self.ticket.job.attempts.count(), 1)
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, Action.State.AUTHORIZED)
        with self.assertRaises(PolicyError):
            self.review(decision="reject")
        with self.assertRaises(PolicyError):
            self.review(comment="A changed request")
        self.assertEqual(Approval.objects.count(), 1)

    def test_rejection_records_operator_and_returns_ticket_to_investigation(self):
        approval, _ = self.review(decision="reject")
        self.action.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual(approval.decision, "reject")
        self.assertEqual(self.action.state, "rejected")
        self.assertEqual(self.ticket.state, "investigating")
        self.assertEqual(self.ticket.job.attempts.count(), 1)

    def test_stale_and_expired_proposals_remain_invalidated_after_error(self):
        self.ticket.job.version += 1
        self.ticket.job.save(update_fields=["version"])
        with self.assertRaises(PolicyError) as error:
            self.review()
        self.assertEqual(error.exception.policy_code, "STALE_STATE")
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "invalidated")
        self.assertFalse(Approval.objects.exists())
        self.user, self.ticket, self.action = make_proposal()
        self.action.expires_at = timezone.now() - timedelta(seconds=1)
        self.action.save(update_fields=["expires_at"])
        with self.assertRaises(PolicyError):
            self.review()
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "expired")

    def test_incorrect_client_snapshot_does_not_invalidate_legitimate_proposal(self):
        with self.assertRaises(PolicyError) as error:
            self.review(request_hash="0" * 64)
        self.assertEqual(error.exception.policy_code, "REQUEST_MISMATCH")
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "pending_approval")
        self.assertFalse(Approval.objects.exists())

    def test_an_existing_approval_cannot_be_replayed_against_a_modified_request(self):
        from support.actions import request_hash

        original, _ = self.review()
        self.action.reason = "A replacement request"
        self.action.request_hash = request_hash(
            self.action.job_id,
            self.action.expected_job_version,
            self.action.reason,
            self.action.evidence_ids,
        )
        self.action.save(update_fields=["reason", "request_hash"])
        with self.assertRaises(PolicyError) as error:
            self.review()
        self.assertEqual(error.exception.policy_code, "IDEMPOTENCY_CONFLICT")
        original.refresh_from_db()
        self.assertNotEqual(original.request_hash, self.action.request_hash)

    def test_modified_request_and_revoked_runbook_cannot_be_approved(self):
        self.action.reason = "A changed action"
        self.action.save(update_fields=["reason"])
        with self.assertRaises(PolicyError) as error:
            self.review()
        self.assertEqual(error.exception.policy_code, "REQUEST_CHANGED")
        self.user, self.ticket, self.action = make_proposal()
        self.ticket.organization.runbook_set.all().delete()
        with self.assertRaises(PolicyError):
            self.review()
        self.action.refresh_from_db()
        self.assertEqual(self.action.state, "invalidated")

    def test_only_finalized_proposals_can_be_reviewed(self):
        self.action.run.state = "running"
        self.action.run.save(update_fields=["state"])
        with self.assertRaises(PolicyError) as error:
            self.review()
        self.assertEqual(error.exception.policy_code, "PROPOSAL_NOT_FINALIZED")
        self.assertFalse(Approval.objects.exists())

    def test_customer_and_foreign_operator_cannot_review(self):
        Membership.objects.filter(user=self.user).update(role="customer")
        with self.assertRaises(NotFound):
            self.review()
        other_user, _, _ = make_proposal()
        with self.assertRaises((NotFound, Http404)):
            review_action(
                other_user,
                self.ticket.pk,
                self.action.pk,
                decision="approve",
                request_hash=self.action.request_hash,
                expected_job_version=self.action.expected_job_version,
            )
