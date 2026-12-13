import uuid

from django.test import TestCase, override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from support.approvals import review_action
from support.demo import INVALID_INPUT, ensure_principal
from support.models import Evidence, Feedback, InvestigationRun, Membership, Verification
from support.processing import submit_upload
from support.recovery import execute_retry
from support.tests.recovery_helpers import make_proposal


@override_settings(SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True)
class OperatorTests(TestCase):
    def setUp(self):
        self.user, self.ticket, self.action = make_proposal()
        self.client = APIClient()
        self.token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.token.key}")
        self.root = f"/api/operator/tickets/{self.ticket.pk}/"
        self.body = {
            "request_id": str(uuid.uuid4()),
            "expected_ticket_version": self.ticket.version,
            "expected_job_version": self.ticket.job.version,
            "run_id": str(self.action.run_id),
            "verdict": "correct",
            "disposition": "keep",
            "summary": "Escalate instead of retrying during maintenance.",
            "reason": "Operator has additional maintenance context.",
            "customer_reply_draft": "We are reviewing the dependency with engineering.",
        }

    def post(self, body=None):
        return self.client.post(self.root + "feedback/", body or self.body, format="json")

    def test_token_identity_queue_and_detail_are_scoped_bounded_and_read_only(self):
        _, foreign, _ = make_proposal()
        before = (Evidence.objects.count(), Verification.objects.count(), Feedback.objects.count())
        for _ in range(2):
            me = self.client.get("/api/operator/me/")
            self.assertEqual(me.data["username"], self.user.username)
            self.assertNotIn(self.token.key, str(me.data))
            queue = self.client.get("/api/operator/tickets/?state=awaiting_approval&limit=1")
            self.assertEqual(queue.data["total"], 1)
            self.assertEqual(queue.data["counts"], {"awaiting_approval": 1})
            detail = self.client.get(self.root + "?limit=1")
            self.assertEqual(detail["Cache-Control"], "no-store")
            self.assertEqual(len(detail.data["evidence"]["results"]), 1)
            self.assertEqual(detail.data["actions"][0]["action_id"], str(self.action.pk))
            self.assertEqual(detail.data["investigation_count"], 1)
        self.assertEqual(
            before,
            (Evidence.objects.count(), Verification.objects.count(), Feedback.objects.count()),
        )
        self.assertEqual(self.client.get(f"/api/operator/tickets/{foreign.pk}/").status_code, 404)
        self.assertEqual(self.client.get("/api/operator/tickets/?q=absent").data["total"], 0)
        self.assertEqual(self.client.get("/api/operator/tickets/?offset=1").data["results"], [])
        for url in [
            "/api/operator/tickets/?limit=51",
            "/api/operator/tickets/?state=invalid",
            self.root + "?offset=-1",
            self.root + "?secret=yes",
        ]:
            self.assertEqual(self.client.get(url).status_code, 400)

    def test_correction_preserves_result_and_invalidates_authorized_action(self):
        original = self.action.run.result
        review_action(
            self.user,
            self.ticket.pk,
            self.action.pk,
            decision="approve",
            request_hash=self.action.request_hash,
            expected_job_version=self.action.expected_job_version,
        )
        response = self.post()
        self.assertEqual(response.status_code, 201)
        self.ticket.refresh_from_db()
        self.action.refresh_from_db()
        self.assertEqual((self.ticket.state, self.action.state), ("investigating", "invalidated"))
        self.assertEqual(self.action.run.result, original)
        self.assertEqual(self.ticket.job.attempts.count(), 1)
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(Feedback.objects.count(), 1)
        self.assertEqual(
            self.post(self.body | {"summary": "Different"}).data["error"]["code"],
            "IDEMPOTENCY_CONFLICT",
        )

    def test_stale_review_and_foreign_run_leave_no_changes(self):
        original_state = self.ticket.state
        _, _, other_action = make_proposal()
        for body in [
            self.body | {"expected_ticket_version": 99},
            self.body | {"expected_job_version": 99},
            self.body | {"run_id": str(other_action.run_id)},
            self.body | {"run_id": None},
        ]:
            response = self.post(body)
            self.assertEqual(
                (response.status_code, response.data["error"]["code"]), (409, "STALE_REVIEW")
            )
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.state, original_state)
        self.assertFalse(Feedback.objects.exists())

    def test_citation_focus_is_scoped_and_targets_its_actual_page(self):
        original = self.ticket.evidence.order_by("created_at").first()
        for _ in range(23):
            Evidence.objects.create(
                ticket=self.ticket,
                principal=self.user,
                tool_name="get_job",
                job_version=self.ticket.job.version,
                observation={"test": True},
            )
        response = self.client.get(self.root + f"?focus={original.pk}&limit=2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["evidence"]["results"][0]["id"], original.pk)
        self.assertGreater(response.data["evidence"]["offset"], 20)
        self.assertEqual(self.client.get(self.root + f"?focus={uuid.uuid4()}").status_code, 404)

    def test_handoff_records_target_reason_and_draft_without_sending(self):
        body = self.body | {
            "verdict": "handoff",
            "disposition": "escalated",
            "handoff_target": "Platform on-call",
        }
        response = self.post(body)
        self.assertEqual(response.status_code, 201)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.state, "escalated")
        record = self.client.get(self.root).data["feedback"][0]
        self.assertEqual(record["handoff_target"], "Platform on-call")
        self.assertEqual(record["customer_reply_draft"], body["customer_reply_draft"])
        self.assertEqual(self.ticket.job.attempts.count(), 1)

    def test_wait_for_customer_requires_actual_validator_errors(self):
        denied = self.post(self.body | {"disposition": "waiting_on_customer"})
        self.assertEqual(denied.data["error"]["code"], "VALIDATION_EVIDENCE_REQUIRED")
        with self.captureOnCommitCallbacks(execute=True):
            ticket = submit_upload(self.user, INVALID_INPUT, "Correct invalid CSV")
        ticket.refresh_from_db()
        body = self.body | {
            "run_id": None,
            "disposition": "waiting_on_customer",
            "expected_ticket_version": ticket.version,
            "expected_job_version": ticket.job.version,
        }
        self.assertEqual(
            self.client.post(
                f"/api/operator/tickets/{ticket.pk}/feedback/", body, format="json"
            ).status_code,
            201,
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.state, "waiting_on_customer")

    def test_active_execution_or_investigation_blocks_human_disposition_changes(self):
        review_action(
            self.user,
            self.ticket.pk,
            self.action.pk,
            decision="approve",
            request_hash=self.action.request_hash,
            expected_job_version=self.action.expected_job_version,
        )
        execute_retry(
            self.user, self.ticket.pk, self.action.pk, request_hash=self.action.request_hash
        )
        self.ticket.refresh_from_db()
        response = self.post(
            self.body
            | {
                "expected_ticket_version": self.ticket.version,
                "expected_job_version": self.ticket.job.version,
            }
        )
        self.assertEqual(response.data["error"]["code"], "EXECUTION_UNRESOLVED")
        other, ticket, action = make_proposal()
        self.client.force_authenticate(other)
        InvestigationRun.objects.filter(pk=action.run_id).update(state="running")
        response = self.client.post(
            f"/api/operator/tickets/{ticket.pk}/feedback/",
            self.body
            | {
                "expected_ticket_version": ticket.version,
                "expected_job_version": ticket.job.version,
                "run_id": str(action.run_id),
            },
            format="json",
        )
        self.assertEqual(response.data["error"]["code"], "INVESTIGATION_ACTIVE")
        self.assertFalse(Feedback.objects.exists())

    def test_customer_revocation_and_anonymous_access_fail_closed(self):
        Membership.objects.filter(user=self.user).update(role="customer")
        for url in ["/api/operator/me/", "/api/operator/tickets/", self.root]:
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.post().status_code, 404)
        self.client.credentials()
        self.assertEqual(self.client.get(self.root).status_code, 401)

    def test_review_replay_is_bound_to_operator_and_membership_is_rechecked(self):
        self.assertEqual(self.post().status_code, 201)
        colleague = ensure_principal("colleague", self.ticket.organization, "operator")
        self.client.force_authenticate(colleague)
        self.assertEqual(self.post().data["error"]["code"], "IDEMPOTENCY_CONFLICT")
        self.client.force_authenticate(self.user)
        Membership.objects.filter(user=self.user).update(role="customer")
        self.assertEqual(self.post().status_code, 404)

    def test_review_cannot_forge_resolution_or_identity_and_handoff_needs_target(self):
        for body in [
            self.body | {"disposition": "resolved"},
            self.body | {"operator_id": self.user.pk},
            self.body | {"verdict": "handoff", "disposition": "escalated"},
            self.body | {"verdict": "accept", "disposition": "escalated"},
            self.body | {"reason": ""},
        ]:
            self.assertEqual(self.post(body).status_code, 400)
        self.assertFalse(Feedback.objects.exists())

    def test_foreign_operator_cannot_submit_feedback_or_probe_validation(self):
        other, _, _ = make_proposal()
        self.client.force_authenticate(other)
        for body in [self.body, {"disposition": "resolved"}]:
            self.assertEqual(self.post(body).status_code, 404)
        self.assertFalse(Feedback.objects.exists())

    def test_review_cannot_change_a_verified_ticket_disposition(self):
        review_action(
            self.user,
            self.ticket.pk,
            self.action.pk,
            decision="approve",
            request_hash=self.action.request_hash,
            expected_job_version=self.action.expected_job_version,
        )
        with self.captureOnCommitCallbacks(execute=True):
            execute_retry(
                self.user, self.ticket.pk, self.action.pk, request_hash=self.action.request_hash
            )
        self.ticket.refresh_from_db()
        response = self.post(
            self.body
            | {
                "expected_ticket_version": self.ticket.version,
                "expected_job_version": self.ticket.job.version,
                "verdict": "handoff",
                "disposition": "escalated",
                "handoff_target": "Platform",
            }
        )
        self.assertEqual(response.data["error"]["code"], "VERIFIED_TICKET_TERMINAL")
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.state, "resolved")
        self.assertFalse(Feedback.objects.exists())
