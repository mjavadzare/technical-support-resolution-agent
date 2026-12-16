import os
import re
import subprocess
import sys

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

from clinical.browser import LoopbackOnlyMiddleware
from clinical.policy import ISSUE_MESSAGES
from support.i18n import TRANSLATIONS, catalog, messages


class ClinicalBrowserTests(SimpleTestCase):
    def test_browser_and_seed_command_are_disabled_in_ordinary_profile(self):
        self.assertEqual(self.client.get("/clinical/").status_code, 404)
        with self.assertRaises(CommandError):
            call_command("seed_clinical_browser")

    @override_settings(CLINICAL_SANDBOX_ENABLED=True)
    def test_shell_locales_csp_no_store_and_no_embedded_credentials(self):
        for language in ["en", "fa", "nl", "de", "ja", "ar"]:
            response = self.client.get("/clinical/?lang=" + language)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'dir="' + catalog(language)["direction"] + '"')
            self.assertContains(response, 'id="connect" type="submit" disabled')
            self.assertNotContains(response, "c0a2c0a2")
            self.assertIn("form-action 'none'", response["Content-Security-Policy"])
            self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual(response["Referrer-Policy"], "no-referrer")
        middleware = LoopbackOnlyMiddleware(lambda request: "allowed")
        from django.test import RequestFactory

        for remote in ["10.0.0.4", "192.168.1.10", ""]:
            self.assertEqual(
                middleware(RequestFactory().get("/", REMOTE_ADDR=remote)).status_code, 404
            )
        self.assertEqual(middleware(RequestFactory().get("/", REMOTE_ADDR="127.0.0.1")), "allowed")

    def test_ui_translation_literals_and_server_issue_messages_cover_all_translations(self):
        template = (settings.BASE_DIR / "clinical/templates/clinical/workspace.html").read_text(
            "utf-8"
        )
        ts = (settings.BASE_DIR / "frontend/src/clinical.ts").read_text("utf-8")
        keys = set(re.findall(r'data-i18n="([^"]+)"', template))
        keys |= set(re.findall(r'\bt\("([^"]+)"', ts))
        keys |= set(ISSUE_MESSAGES.values())
        self.assertFalse(keys - messages().keys(), sorted(keys - messages().keys()))
        for key in keys:
            self.assertEqual(len(messages()[key]), len(TRANSLATIONS))
            self.assertTrue(all(messages()[key]))
        for source in ISSUE_MESSAGES.values():
            self.assertIn('"' + source + '"', ts)

    def test_local_profile_ignores_application_env_model_keys_database_and_broker(self):
        script = """
import environ
def forbidden(*args, **kwargs):
    raise AssertionError("Application .env was read")
environ.Env.read_env = forbidden
import django
django.setup()
from django.conf import settings
assert settings.CLINICAL_BROWSER_ISOLATED
assert str(settings.DATABASES["default"]["NAME"]) == str(settings.BASE_DIR / "artifacts" / "clinical-browser.sqlite3")
assert not settings.OPENAI_API_KEY and not settings.OPENAI_MODEL
assert settings.CELERY_BROKER_URL == "memory://"
assert settings.CELERY_TASK_ALWAYS_EAGER
assert settings.ALLOWED_HOSTS == ["127.0.0.1", "localhost", "[::1]"]
assert settings.ROOT_URLCONF == "clinical.browser_urls"
assert "support.runtime.RequestBoundaryMiddleware" in settings.MIDDLEWARE
assert settings.REQUEST_MAX_BYTES == 2 * 1024 * 1024
assert settings.LOGGING["formatters"]["safe"]["()"] == "support.runtime.SafeJSONFormatter"
print("local profile isolated")
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=settings.BASE_DIR,
            env=os.environ
            | {
                "DJANGO_SETTINGS_MODULE": "support_agent.clinical_browser_settings",
                "DATABASE_URL": "postgresql://must-not-use.invalid/clinical",
                "OPENAI_API_KEY": "must-not-use",
                "OPENAI_MODEL": "must-not-use",
                "CELERY_BROKER_URL": "redis://must-not-use.invalid/0",
            },
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
