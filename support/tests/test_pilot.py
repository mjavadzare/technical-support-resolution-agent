import io
import json
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from support.demo import VALID_INPUT, ensure_principal
from support.feedback import record_feedback
from support.models import Feedback, Membership, ModelCall, SelfPilotSession
from support.pilot import measurements, shareable_report
from support.replacements import replace_upload
from support.tests.replacement_helpers import waiting_ticket


@override_settings(
    OPENAI_API_KEY="",
    OPENAI_MODEL="",
    CELERY_TASK_ALWAYS_EAGER=True,
    SIMULATOR_ENABLED=False,
    RELEASE_ID="a" * 40,
)
class SelfPilotTests(TestCase):
    def setUp(self):
        self.customer, self.user, self.ticket = waiting_ticket()
        self.session = SelfPilotSession.objects.create(
            participant=self.user,
            organization=self.ticket.organization,
            ticket=self.ticket,
            release_id="a" * 40,
        )
        self.client = APIClient()
        self.login(self.user)
        self.url = f"/api/operator/pilots/{self.session.pk}/"

    def login(self, user):
        self.client.credentials(
            HTTP_AUTHORIZATION="Token " + Token.objects.get_or_create(user=user)[0].key
        )

    def body(self, **changes):
        self.ticket.refresh_from_db()
        return dict(
            request_id=str(uuid.uuid4()),
            expected_job_id=str(self.ticket.job_id),
            expected_ticket_version=self.ticket.version,
            expected_job_version=self.ticket.job.version,
            outcome="completed",
            clarity_rating=4,
            notes="The verified outcome was easy to locate.",
            **changes,
        )

    def post(self, values):
        return self.client.post(self.url, values, format="json")

    def correct(self):
        with self.captureOnCommitCallbacks(execute=True):
            replace_upload(
                self.user,
                self.ticket.pk,
                VALID_INPUT,
                request_id=uuid.uuid4(),
                expected_job_id=self.ticket.job_id,
                expected_ticket_version=self.ticket.version,
                expected_job_version=self.ticket.job.version,
            )
        self.ticket.refresh_from_db()

    def review(self):
        self.ticket.refresh_from_db()
        record_feedback(
            self.user,
            self.ticket.pk,
            request_id=uuid.uuid4(),
            expected_ticket_version=self.ticket.version,
            expected_job_version=self.ticket.job.version,
            run_id=None,
            verdict="correct",
            disposition="keep",
            summary="I checked the corrected amount and report.",
            reason="The three fixture rows sum to 30.00.",
            customer_reply_draft="",
            handoff_target="",
        )

    def test_completed_requires_verified_correction_and_new_participant_review(self):
        self.assertEqual(measurements(self.session)["participant_reviews"], 0)
        self.assertEqual(self.post(self.body()).data["error"]["code"], "SELF_TEST_INCOMPLETE")
        self.correct()
        self.assertEqual(self.post(self.body()).status_code, 409)
        self.review()
        values = self.body()
        response = self.post(values)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["measurements"]["participant_reviews"], 1)
        self.assertEqual(response.data["measurements"]["verified_replacements"], 1)
        self.assertEqual(self.post(values).status_code, 200)
        self.assertEqual(self.post(values | {"clarity_rating": 5}).status_code, 409)
        self.assertEqual(ModelCall.objects.count(), 0)
        self.session.refresh_from_db()
        frozen = measurements(self.session)
        self.review()
        self.assertEqual(measurements(self.session), frozen)
        self.assertTrue(shareable_report(self.session)["participant_evidence"])

    def test_blocked_feedback_is_allowed_without_success_and_remains_immutable(self):
        response = self.post(self.body() | {"outcome": "blocked", "clarity_rating": 1})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["measurements"]["verified_replacements"], 0)
        self.assertEqual(self.post(self.body() | {"outcome": "blocked"}).status_code, 409)

    def test_only_declared_operator_participant_can_read_or_submit(self):
        other = ensure_principal(
            "other-reviewer", self.ticket.organization, Membership.Role.OPERATOR
        )
        for user, expected in [(other, 404), (self.customer, 404)]:
            self.login(user)
            self.assertEqual(self.client.get(self.url).status_code, expected)
            self.assertEqual(self.post(self.body()).status_code, expected)
        _, foreign, _ = waiting_ticket()
        self.login(foreign)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.credentials()
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.session.refresh_from_db()
        self.assertIsNone(self.session.feedback_at)

    def test_read_only_projection_and_stale_or_invalid_feedback(self):
        count = Feedback.objects.count()
        for _ in range(2):
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.data["feedback_submitted"])
            self.assertFalse(response.data["external_user_pilot"])
        self.assertEqual(Feedback.objects.count(), count)
        body = self.body() | {"outcome": "blocked"}
        self.assertEqual(self.post(body | {"expected_job_id": str(uuid.uuid4())}).status_code, 409)
        for invalid in [
            {"clarity_rating": 0},
            {"clarity_rating": 6},
            {"notes": "short"},
            {"extra": True},
        ]:
            self.assertEqual(self.post(body | invalid).status_code, 400)
        identity = self.client.get("/api/operator/me/").data
        self.assertEqual(identity["self_pilot_id"], str(self.session.pk))
        self.assertEqual(identity["execution_mode"], "inline")

    def test_export_is_sanitized_and_automated_acceptance_never_counts_as_participant(self):
        self.session.collection_method = "automated_acceptance"
        self.session.save(update_fields=["collection_method"])
        self.assertEqual(self.post(self.body() | {"outcome": "blocked"}).status_code, 201)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "summary.json"
            call_command(
                "export_self_pilot", str(self.session.pk), output=path, stdout=io.StringIO()
            )
            report = json.loads(path.read_text())
            self.assertFalse(report["participant_evidence"])
            self.assertFalse(report["model_quality_measured"])
            self.assertEqual(report["feedback_to_release_cycle"], "pending")
            for private in [
                "feedback_notes",
                "ticket_id",
                self.user.username,
                "operator_token",
                "record_id",
            ]:
                self.assertNotIn(private, path.read_text())
            with self.assertRaises(CommandError):
                call_command("export_self_pilot", str(self.session.pk), output=path)
            with self.assertRaises(CommandError):
                call_command("export_self_pilot", "invalid", output=path)

    def test_preparation_creates_fresh_private_access_but_no_participant_result(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "access.json"
            stdout = io.StringIO()
            with self.captureOnCommitCallbacks(execute=True):
                call_command(
                    "prepare_self_pilot",
                    credentials_file=path,
                    automated_fixture=True,
                    stdout=stdout,
                )
            credentials = json.loads(path.read_text())
            session = SelfPilotSession.objects.get(pk=credentials["session_id"])
            self.assertIsNone(session.feedback_at)
            self.assertEqual(session.collection_method, "automated_acceptance")
            self.assertEqual(session.ticket.state, "waiting_on_customer")
            self.assertEqual(measurements(session)["participant_reviews"], 0)
            self.assertEqual(Path(credentials["corrected_csv"]).read_bytes(), VALID_INPUT)
            self.assertNotIn(credentials["operator_token"], stdout.getvalue())
            self.assertFalse(shareable_report(session)["participant_evidence"])
            with self.assertRaises(CommandError):
                call_command("prepare_self_pilot", credentials_file=path, stdout=io.StringIO())
            self.assertEqual(json.loads(path.read_text()), credentials)

    def test_preparation_refuses_model_access_and_rolls_back_partial_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "access.json"
            with override_settings(OPENAI_MODEL="configured"):
                with self.assertRaises(CommandError):
                    call_command("prepare_self_pilot", credentials_file=path)
            before = SelfPilotSession.objects.count()
            with patch(
                "support.management.commands.prepare_self_pilot.process_attempt",
                side_effect=RuntimeError,
            ):
                with self.assertRaises(CommandError):
                    call_command("prepare_self_pilot", credentials_file=path)
            self.assertFalse(path.exists())
            self.assertEqual(SelfPilotSession.objects.count(), before)
