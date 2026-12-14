import io
import json
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TransactionTestCase, override_settings
from rest_framework.test import APIClient

from support.models import ActionExecution, ModelCall, Organization


@override_settings(
    SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True, OPENAI_API_KEY="", OPENAI_MODEL=""
)
class RecoverySmokeTests(TransactionTestCase):
    def test_control_plane_smoke_runs_without_model_configuration(self):
        output = io.StringIO()
        call_command("smoke_recovery", stdout=output)
        result = json.loads(output.getvalue())
        self.assertEqual(
            (result["model_calls"], result["verified_resolutions"], result["attempts"]), (0, 1, 2)
        )
        self.assertTrue(result["synthetic_control_plane"])
        self.assertFalse(ModelCall.objects.exists())
        self.assertEqual(ActionExecution.objects.get().result["outcome"], "resolved")

    def test_mode_and_simulator_guards_run_before_creating_fixtures(self):
        with self.assertRaises(CommandError):
            call_command("smoke_recovery", broker=True, stdout=io.StringIO())
        with override_settings(SIMULATOR_ENABLED=False), self.assertRaises(CommandError):
            call_command("smoke_recovery", stdout=io.StringIO())
        self.assertFalse(Organization.objects.exists())

    def test_isolated_production_mode_refuses_a_normal_database(self):
        with self.assertRaisesMessage(CommandError, "resolve_ci_"):
            call_command("smoke_recovery", isolated_production=True, maintenance=True, broker=True)
        self.assertFalse(Organization.objects.exists())

    def test_prepared_fixture_can_be_reviewed_and_executed_through_authenticated_http(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "credentials.json"
            output = io.StringIO()
            call_command("smoke_recovery", prepare_only=True, credentials_file=path, stdout=output)
            credentials = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn(credentials["operator_token"], output.getvalue())
        self.assertFalse(ActionExecution.objects.exists())
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Token " + credentials["operator_token"])
        root = f"/api/tickets/{credentials['ticket_id']}/actions/{credentials['action_id']}/"
        action = client.get(root).data
        self.assertEqual(action["state"], "pending_approval")
        review = {
            "decision": "approve",
            "request_hash": action["request_hash"],
            "expected_job_version": action["expected_job_version"],
        }
        self.assertEqual(client.post(root + "review/", review, format="json").status_code, 201)
        executed = client.post(
            root + "execute/", {"request_hash": action["request_hash"]}, format="json"
        )
        self.assertEqual((executed.status_code, executed.data["state"]), (200, "succeeded"))
        self.assertFalse(ModelCall.objects.exists())
