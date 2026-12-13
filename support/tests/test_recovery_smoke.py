import io
import json

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TransactionTestCase, override_settings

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
