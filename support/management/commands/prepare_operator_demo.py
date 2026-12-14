"""Prepare inspectable cases in one organization without invoking an AI provider."""

import io
import json
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand
from rest_framework.authtoken.models import Token

from support.demo import INVALID_INPUT, VALID_INPUT, ensure_runbooks
from support.i18n import LANGUAGES, text
from support.locale_formats import sample_csv
from support.models import Job
from support.processing import submit_upload


class Command(BaseCommand):
    help = "Prepare a free operator demo: proposed retry, invalid CSV, delayed queue, and successful job."

    def add_arguments(self, parser):
        parser.add_argument("--broker", action="store_true")
        parser.add_argument("--language", choices=LANGUAGES, default="en")
        parser.add_argument("--timeout", type=int, default=30)
        parser.add_argument(
            "--credentials-file", type=Path, default=Path("artifacts/operator-demo.json")
        )

    def handle(self, *args, **options):
        path = options["credentials_file"]
        language = options["language"]
        call_command(
            "smoke_recovery",
            prepare_only=True,
            broker=options["broker"],
            timeout=options["timeout"],
            credentials_file=path,
            language=language,
            stdout=io.StringIO(),
        )
        credentials = json.loads(path.read_text(encoding="utf-8"))
        user = Token.objects.select_related("user").get(key=credentials["operator_token"]).user
        ensure_runbooks()
        cases = {
            "approved_retry": {
                "ticket_id": credentials["ticket_id"],
                "job_id": credentials["job_id"],
            }
        }
        for name, raw, fault, message in [
            (
                "invalid_csv",
                INVALID_INPUT,
                Job.Fault.NONE,
                "My CSV was rejected. Which column do I need to correct?",
            ),
            (
                "delayed_queue",
                VALID_INPUT,
                Job.Fault.QUEUE_DELAY,
                "The report has been queued for several minutes. Can you investigate?",
            ),
            (
                "successful_report",
                VALID_INPUT,
                Job.Fault.NONE,
                "Please check whether my monthly report is ready.",
            ),
        ]:
            if language != "en":
                raw = sample_csv(language, invalid=name == "invalid_csv")
            ticket = submit_upload(
                user, raw, text(message, language), fault, language=language, csv_locale=language
            )
            cases[name] = {"ticket_id": str(ticket.pk), "job_id": str(ticket.job_id)}
        credentials["cases"] = cases
        path.write_text(json.dumps(credentials, indent=2) + "\n", encoding="utf-8")
        path.chmod(0o600)
        self.stdout.write(
            json.dumps(
                {
                    "prepared": True,
                    "cases": len(cases),
                    "model_calls": 0,
                    "synthetic_control_plane": True,
                    "credentials_file": str(path),
                }
            )
        )
