"""Authored end-to-end language fixtures, with actual worker delivery in container CI."""

import hashlib
import json
import time
import uuid

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from rest_framework.test import APIClient

from support.demo import ensure_organization, ensure_principal, ensure_runbooks
from support.i18n import LANGUAGES, text
from support.locale_formats import sample_csv
from support.models import Job, ModelCall, Ticket
from support.processing import verify_report


class Command(BaseCommand):
    help = "Check all five language profiles with synthetic data and zero model requests."

    def add_arguments(self, parser):
        parser.add_argument("--broker", action="store_true")
        parser.add_argument("--timeout", type=int, default=30)
        parser.add_argument("--isolated-production", action="store_true")

    def handle(self, *args, **options):
        isolated = options["isolated_production"]
        if settings.OPENAI_API_KEY or settings.OPENAI_MODEL:
            raise CommandError("Language smoke requires model access to be disabled.")
        if options["broker"] == settings.CELERY_TASK_ALWAYS_EAGER:
            raise CommandError("Match --broker to the configured execution mode.")
        if isolated:
            if (
                connection.vendor != "postgresql"
                or not str(connection.settings_dict["NAME"]).startswith("resolve_ci_")
                or not options["broker"]
            ):
                raise CommandError(
                    "Production smoke requires an isolated resolve_ci_ PostgreSQL database and real broker."
                )
        elif not settings.SIMULATOR_ENABLED:
            raise CommandError("Use an isolated simulator for authored language fixtures.")
        label = "language-smoke-" + uuid.uuid4().hex[:12]
        organization = ensure_organization(label)
        user = ensure_principal(label, organization, "operator")
        client = APIClient()
        client.force_authenticate(user)
        # The request host must be allowed in the production profile, too.
        host = (
            next(value for value in settings.ALLOWED_HOSTS if value != "*")
            if settings.ALLOWED_HOSTS and settings.ALLOWED_HOSTS != ["*"]
            else "localhost"
        )
        ensure_runbooks()
        results = []
        for language in LANGUAGES:
            raw = sample_csv(language)
            response = client.post(
                "/api/uploads/",
                {
                    "file": SimpleUploadedFile(f"sample-{language}.csv", raw),
                    "csv_locale": language,
                    "language": language,
                    "message": text("Please check whether my monthly report is ready.", language),
                },
                format="multipart",
                HTTP_HOST=host,
                HTTP_ACCEPT_LANGUAGE=language,
                secure=True,
            )
            if response.status_code != 201:
                raise CommandError("A localized upload failed.")
            ticket = Ticket.objects.get(pk=response.data["ticket_id"])
            deadline = time.monotonic() + min(60, max(1, options["timeout"]))
            while Job.objects.get(pk=ticket.job_id).state not in {"succeeded", "failed"}:
                if time.monotonic() >= deadline:
                    raise CommandError("Language worker delivery timed out.")
                time.sleep(0.1)
            ticket.refresh_from_db()
            proof = verify_report(ticket)
            if (
                not proof.passed
                or proof.artifact.payload["content"]["total_amount"] != "30.00"
                or ticket.job.input_sha256 != hashlib.sha256(raw).hexdigest()
            ):
                raise CommandError("Localized input failed independent verification.")
            exported = client.get(
                f"/api/jobs/{ticket.job_id}/report.csv",
                HTTP_HOST=host,
                HTTP_ACCEPT_LANGUAGE=language,
                secure=True,
            )
            if (
                exported.status_code != 200
                or text("Total amount", language).encode() not in exported.content
            ):
                raise CommandError("Localized display export failed.")
            results.append(
                {"language": language, "verified": True, "rows": 3, "total_amount": "30.00"}
            )
        if ModelCall.objects.filter(run__ticket__organization=organization).exists():
            raise CommandError("Unexpected model calls in language fixtures.")
        self.stdout.write(
            json.dumps(
                {
                    "languages": results,
                    "model_requests": 0,
                    "execution": "worker" if options["broker"] else "inline",
                }
            )
        )
