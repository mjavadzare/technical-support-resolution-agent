import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase


class ShowcaseTests(SimpleTestCase):
    def test_application_profile_is_refused_before_migration_or_demo_writes(self):
        with patch("support.management.commands.showcase.call_command") as nested:
            with self.assertRaisesMessage(CommandError, "application DBs are refused"):
                call_command("showcase", stdout=io.StringIO())
        nested.assert_not_called()

    def test_disposable_process_ignores_service_credentials_and_exports_only_bounded_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "showcase"
            env = os.environ | {
                "DATABASE_URL": "postgresql://do-not-use:private-env-canary@127.0.0.1:1/never",
                "CELERY_BROKER_URL": "redis://127.0.0.1:1/0",
                "CELERY_TASK_ALWAYS_EAGER": "false",
                "SIMULATOR_ENABLED": "false",
                "OPENAI_API_KEY": "private-env-canary",
                "OPENAI_MODEL": "private-env-canary",
                "DJANGO_DEBUG": "false",
                "DJANGO_SECRET_KEY": "development-only-not-for-deployment",
                "INVESTIGATION_CONTEXT_PROFILE": "invalid-env-profile",
            }
            command = [
                sys.executable,
                "manage.py",
                "showcase",
                "--settings=support_agent.showcase_settings",
                "--allow-dirty",
                "--output",
                str(output),
            ]
            result = subprocess.run(
                command,
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                timeout=45,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads((output / "report.json").read_text())
            self.assertEqual(manifest["scope"]["model_calls"], 0)
            self.assertFalse(manifest["scope"]["holdout_consumed"])
            self.assertFalse(manifest["scope"]["participant_evidence"])
            self.assertEqual(manifest["environment"]["database"], "disposable_in_memory_sqlite")
            self.assertEqual(manifest["approved_recovery"]["replay_created_attempts"], 0)
            corrected = manifest["corrected_input"]
            self.assertEqual(corrected["report"]["total_amount"], "30.00")
            self.assertEqual(corrected["verified_replacements"], 1)
            self.assertTrue(corrected["original_input_preserved"])
            self.assertTrue(corrected["stale_feedback_rejected"])
            self.assertTrue(corrected["cross_organization_reads_rejected"])
            self.assertEqual(
                set(path.name for path in output.iterdir()), {"report.json", "report.md"}
            )
            content = (output / "report.json").read_text() + (output / "report.md").read_text()
            for private in [
                "private-env-canary",
                "operator_token",
                "feedback_notes",
                "username",
                "input_bytes",
            ]:
                self.assertNotIn(private, content)
                self.assertNotIn(private, result.stdout + result.stderr)
            before = (output / "report.json").read_bytes()
            replay = subprocess.run(
                command,
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                timeout=45,
            )
            self.assertNotEqual(replay.returncode, 0)
            self.assertIn("existing reports are never overwritten", replay.stderr)
            self.assertEqual((output / "report.json").read_bytes(), before)
