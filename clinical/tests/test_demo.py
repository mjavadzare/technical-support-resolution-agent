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


class ClinicalDemoTests(SimpleTestCase):
    def test_normal_application_profile_is_rejected_before_database_writes(self):
        for command in ["clinical_demo", "clinical_extract_demo"]:
            with patch("clinical.management.commands.clinical_demo.call_command") as migrate:
                with self.assertRaisesRegex(CommandError, "clinical_demo_settings"):
                    call_command(
                        command,
                        output=Path("artifacts/must-not-be-created"),
                        stdout=io.StringIO(),
                    )
                migrate.assert_not_called()

    def test_disposable_cli_preserves_application_canary_and_exports_no_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            canary = root / "application.sqlite3"
            canary.write_bytes(b"Application data must never be opened or replaced.")
            before = canary.read_bytes()
            output = root / "c1"
            env = {
                **os.environ,
                "DATABASE_URL": "sqlite:///" + canary.as_posix(),
                "OPENAI_API_KEY": "api-key-canary-never-send",
                "OPENAI_MODEL": "must-not-run",
                "CELERY_BROKER_URL": "redis://127.0.0.1:6379/0",
                "DJANGO_SETTINGS_MODULE": "support_agent.clinical_demo_settings",
            }
            code = """
import sys
from unittest.mock import patch
sys.argv = ["manage.py", "clinical_demo", "--output", sys.argv[1], "--language", "fa", "--allow-dirty"]
with patch("environ.Env.read_env", side_effect=AssertionError("The isolated demo must not read .env")):
    from django.core.management import execute_from_command_line
    execute_from_command_line()
"""
            result = subprocess.run(
                [sys.executable, "-c", code, str(output)],
                cwd=settings.BASE_DIR,
                env=env,
                text=True,
                encoding="utf-8",
                capture_output=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(canary.read_bytes(), before)
            report = json.loads((output / "report.json").read_text("utf-8"))
            self.assertEqual(
                (report["case_count"], report["administratively_complete"], report["blocked"]),
                (18, 6, 12),
            )
            self.assertEqual(report["checks_passed"], 203)
            self.assertEqual(report["model_calls"], 0)
            self.assertEqual(report["network_calls"], 0)
            self.assertFalse(report["clinical_quality_evidence"])
            self.assertEqual(
                {case["language"] for case in report["cases"]}, {"en", "fa", "nl", "de", "ja", "ar"}
            )
            serialized = json.dumps(report)
            for value in [
                "api-key-canary-never-send",
                "Token ",
                "operator_token",
                "sensitive-value-canary",
            ]:
                self.assertNotIn(value, serialized + result.stdout + result.stderr)
            self.assertIn("محیط آزمایشی ارجاع بالینی", (output / "report.md").read_text("utf-8"))
            repeated = subprocess.run(
                [sys.executable, "-c", code, str(output)],
                cwd=settings.BASE_DIR,
                env=env,
                text=True,
                encoding="utf-8",
                capture_output=True,
                timeout=30,
                check=False,
            )
            self.assertNotEqual(repeated.returncode, 0)
            self.assertIn("never overwritten", repeated.stderr)
            self.assertEqual(canary.read_bytes(), before)
