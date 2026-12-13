from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from support.demo import ensure_principal
from support.models import ActionExecution, Approval, Membership
from support.tests.recovery_helpers import make_proposal


@override_settings(SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True)
class ActionApiTests(TestCase):
    def setUp(self):
        self.user, self.ticket, self.action = make_proposal()
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.root = f"/api/tickets/{self.ticket.pk}/actions/{self.action.pk}/"
        self.review = {
            "decision": "approve",
            "request_hash": self.action.request_hash,
            "expected_job_version": self.action.expected_job_version,
        }

    def post(self, suffix, body):
        return self.client.post(self.root + suffix + "/", body, format="json")

    def test_operator_can_review_execute_and_read_verification_proof(self):
        initial = self.client.get(self.root)
        self.assertEqual((initial.status_code, initial["Cache-Control"]), (200, "no-store"))
        self.assertIsNone(initial.data["execution"])
        approved = self.post("review", self.review)
        self.assertEqual((approved.status_code, approved.data["state"]), (201, "authorized"))
        self.assertEqual(self.ticket.job.attempts.count(), 1)
        with self.captureOnCommitCallbacks(execute=True):
            dispatched = self.post("execute", {"request_hash": self.action.request_hash})
        self.assertIn(dispatched.status_code, {200, 202})
        result = self.client.get(self.root)
        self.assertEqual(result.data["state"], "succeeded")
        self.assertEqual(result.data["execution"]["result"]["outcome"], "resolved")
        self.assertEqual(result.data["approval"]["request_hash"], self.action.request_hash)
        replay = self.post("execute", {"request_hash": self.action.request_hash})
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(self.ticket.job.attempts.count(), 2)

    def test_review_replay_conflict_and_no_approval_are_typed(self):
        denied = self.post("execute", {"request_hash": self.action.request_hash})
        self.assertEqual(
            (denied.status_code, denied.data["error"]["code"]), (409, "APPROVAL_REQUIRED")
        )
        self.assertEqual(self.post("review", self.review).status_code, 201)
        self.assertEqual(self.post("review", self.review).status_code, 200)
        conflict = self.post("review", self.review | {"decision": "reject"})
        self.assertEqual(
            (conflict.status_code, conflict.data["error"]["code"]), (409, "IDEMPOTENCY_CONFLICT")
        )
        self.assertEqual(Approval.objects.count(), 1)

    def test_caller_cannot_supply_approval_principal_or_idempotency_key(self):
        for body in [
            self.review | {"approver_id": self.user.pk},
            self.review | {"idempotency_key": "invented"},
            self.review | {"request_hash": "not-a-hash"},
            [],
        ]:
            with self.subTest(body=body):
                self.assertEqual(self.post("review", body).status_code, 400)
        self.assertEqual(
            self.post(
                "execute", {"request_hash": self.action.request_hash, "approval_id": "invented"}
            ).status_code,
            400,
        )
        self.assertFalse(Approval.objects.exists())

    def test_customer_foreign_operator_and_wrong_ticket_cannot_access_actions(self):
        Membership.objects.filter(user=self.user).update(role="customer")
        for suffix, body in [
            ("review", self.review),
            ("execute", {"request_hash": self.action.request_hash}),
        ]:
            self.assertEqual(self.post(suffix, body).status_code, 404)
        self.assertEqual(self.client.get(self.root).status_code, 404)
        other, other_ticket, _ = make_proposal()
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(self.root).status_code, 404)
        self.assertEqual(self.post("review", self.review).status_code, 404)
        self.assertEqual(
            self.post("execute", {"request_hash": self.action.request_hash}).status_code, 404
        )
        wrong_route = f"/api/tickets/{other_ticket.pk}/actions/{self.action.pk}/"
        self.assertEqual(self.client.get(wrong_route).status_code, 404)

    def test_authorized_colleague_can_approve_in_the_same_organization(self):
        colleague = ensure_principal("reviewer", self.ticket.organization, Membership.Role.OPERATOR)
        self.client.force_authenticate(colleague)
        self.assertEqual(self.post("review", self.review).status_code, 201)
        self.client.force_authenticate(self.user)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertIn(
                self.post("execute", {"request_hash": self.action.request_hash}).status_code,
                {200, 202},
            )
        self.assertEqual(
            ActionExecution.objects.get(action=self.action).approval.approver_id, colleague.pk
        )

    def test_expired_approval_is_persisted_as_expired_despite_http_conflict(self):
        self.post("review", self.review)
        Approval.objects.filter(action=self.action).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        denied = self.post("execute", {"request_hash": self.action.request_hash})
        self.assertEqual(
            (denied.status_code, denied.data["error"]["code"]), (409, "APPROVAL_EXPIRED")
        )
        self.assertEqual(self.client.get(self.root).data["state"], "expired")
        self.assertFalse(ActionExecution.objects.exists())
