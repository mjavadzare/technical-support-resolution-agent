import io
import json
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from support.models import Organization, Ticket


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, SIMULATOR_ENABLED=True)
class DemoCommandTests(TestCase):
    def test_seed_is_repeatable_and_does_not_print_credentials(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory) / "credentials.json"
            output = io.StringIO()
            with self.captureOnCommitCallbacks(execute=True):
                call_command("seed_demo", credentials_file=str(path), stdout=output)
                call_command("seed_demo", credentials_file=str(path), stdout=output)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(Organization.objects.count(), 2)
            self.assertEqual(Ticket.objects.count(), 5)
            for user in data["users"].values():
                self.assertNotIn(user["token"], output.getvalue())

    @override_settings(SIMULATOR_ENABLED=False)
    def test_seed_is_disabled_outside_simulator(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo", stdout=io.StringIO())
        self.assertFalse(Organization.objects.exists())

    def test_smoke_command_refuses_to_mislabel_eager_as_broker_execution(self):
        with self.assertRaises(CommandError):
            call_command("smoke_demo", broker=True, stdout=io.StringIO())
