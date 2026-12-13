import io
import json
import tempfile
from pathlib import Path

from django.contrib.staticfiles import finders
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings

from support.models import Job, Ticket


class DashboardTests(TestCase):
    def test_public_shell_contains_no_private_data_and_sets_browser_guards(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Operator API token")
        self.assertContains(response, "/static/support/workspace.js")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("script-src 'self'", response["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", response["Content-Security-Policy"])
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        for path in ["support/workspace.js", "support/workspace.css"]:
            self.assertIsNotNone(finders.find(path))


@override_settings(SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True)
class OperatorDemoTests(TransactionTestCase):
    def test_free_demo_prepares_one_scoped_workspace_without_printing_credentials(self):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "operator.json"
            call_command("prepare_operator_demo", credentials_file=path, stdout=output)
            credentials = json.loads(path.read_text())
        self.assertNotIn(credentials["operator_token"], output.getvalue())
        self.assertEqual(json.loads(output.getvalue())["model_calls"], 0)
        self.assertEqual(len(credentials["cases"]), 4)
        tickets = Ticket.objects.filter(
            pk__in=[case["ticket_id"] for case in credentials["cases"].values()]
        )
        self.assertEqual(tickets.count(), 4)
        self.assertEqual(tickets.values("organization_id").distinct().count(), 1)
        self.assertEqual(tickets.filter(state="awaiting_approval").count(), 1)
        self.assertEqual(Job.objects.filter(ticket__in=tickets, state="failed").count(), 2)
