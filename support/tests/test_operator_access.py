import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import NotFound

from support.access import membership_for
from support.approvals import review_action
from support.models import ActionExecution, CredentialEvent
from support.operations import maintenance_cycle
from support.tests.recovery_helpers import make_proposal


class OperatorAccessTests(TestCase):
    def test_fresh_scoped_operator_and_revocation_preserve_history(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "operator.json"
            output = io.StringIO()
            call_command(
                "operator_access",
                "create",
                username="ops",
                organization="ops-org",
                create_organization=True,
                credentials_file=path,
                stdout=output,
            )
            key = json.loads(path.read_text())["operator_token"]
            self.assertNotIn(key, output.getvalue())
            user = get_user_model().objects.get(username="ops")
            self.assertFalse(user.has_usable_password())
            self.assertEqual(membership_for(user).organization.slug, "ops-org")
            self.client.defaults["HTTP_AUTHORIZATION"] = "Token " + key
            self.assertEqual(self.client.get("/api/operator/me/").status_code, 200)
            call_command("operator_access", "revoke", username="ops", stdout=io.StringIO())
            self.assertEqual(self.client.get("/api/operator/me/").status_code, 401)
            with self.assertRaises(NotFound):
                membership_for(user)  # Deliberately use the cached active user instance.
            self.assertEqual(
                list(
                    CredentialEvent.objects.order_by("created_at").values_list(
                        "operation", flat=True
                    )
                ),
                ["created", "revoked"],
            )

    def test_existing_output_or_username_cannot_be_overwritten_or_promoted(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "private.json"
            path.write_text("existing")
            with self.assertRaises(CommandError):
                call_command(
                    "operator_access",
                    "create",
                    username="ops",
                    organization="ops",
                    create_organization=True,
                    credentials_file=path,
                )
            self.assertEqual(path.read_text(), "existing")
            self.assertFalse(get_user_model().objects.filter(username="ops").exists())
            self.assertFalse(Token.objects.exists())
            existing = get_user_model().objects.create_user("existing")
            with self.assertRaises(CommandError):
                call_command(
                    "operator_access",
                    "create",
                    username=existing.username,
                    organization="ops",
                    create_organization=True,
                    credentials_file=Path(directory) / "new.json",
                )
            self.assertFalse((Path(directory) / "new.json").exists())

    @override_settings(SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True)
    def test_revocation_prevents_an_approved_background_retry(self):
        user, ticket, action = make_proposal()
        review_action(
            user,
            ticket.pk,
            action.pk,
            decision="approve",
            request_hash=action.request_hash,
            expected_job_version=action.expected_job_version,
        )
        call_command("operator_access", "revoke", username=user.username, stdout=io.StringIO())
        with self.captureOnCommitCallbacks(execute=True):
            maintenance_cycle(20)
        self.assertFalse(ActionExecution.objects.exists())
        self.assertEqual(ticket.job.attempts.count(), 1)
        action.refresh_from_db()
        self.assertEqual((action.state, action.error_code), ("invalidated", "APPROVER_REVOKED"))
