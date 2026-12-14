import io
import json
import os
import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.authtoken.models import Token

from support.demo import INVALID_INPUT, VALID_INPUT
from support.feedback import record_feedback
from support.models import SelfPilotSession
from support.pilot import source_revision
from support.processing import process_attempt, submit_upload


class Command(BaseCommand):
    help = "Prepare a declared self-test fixture; creates no participant feedback or model request."

    def add_arguments(self, parser):
        parser.add_argument(
            "--credentials-file", type=Path, default=Path("artifacts/self-pilot-access.json")
        )
        parser.add_argument("--automated-fixture", action="store_true")

    def handle(self, *args, **options):
        if settings.OPENAI_API_KEY or settings.OPENAI_MODEL:
            raise CommandError("Self-test preparation requires model access to be disabled.")
        revision = source_revision()
        path = options["credentials_file"]
        sample = path.with_name(path.stem + "-corrected.csv")
        if path.exists() or sample.exists():
            raise CommandError(
                "Choose new private output files; existing files are never overwritten."
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        created = []
        try:
            with transaction.atomic():
                label = "self-pilot-" + uuid.uuid4().hex[:12]
                call_command(
                    "operator_access",
                    "create",
                    username=label,
                    organization=label,
                    create_organization=True,
                    credentials_file=path,
                    stdout=io.StringIO(),
                )
                created.append(path)
                user = get_user_model().objects.get(username=label)
                ticket = submit_upload(
                    user, INVALID_INPUT, "Self-test fixture: correct the missing amount column"
                )
                # Authored setup runs the real validator synchronously. Participant actions begin later.
                process_attempt(ticket.job.current_attempt_id)
                ticket.refresh_from_db()
                record_feedback(
                    user,
                    ticket.pk,
                    request_id=uuid.uuid4(),
                    expected_ticket_version=ticket.version,
                    expected_job_version=ticket.job.version,
                    run_id=None,
                    verdict="correct",
                    disposition="waiting_on_customer",
                    summary="Authored setup: validator reports a missing amount column.",
                    reason="Fixture preparation; not participant feedback.",
                    customer_reply_draft="Include record_id, category and amount columns.",
                    handoff_target="",
                )
                session = SelfPilotSession.objects.create(
                    organization=ticket.organization,
                    participant=user,
                    ticket=ticket,
                    release_id=revision,
                    collection_method="automated_acceptance"
                    if options["automated_fixture"]
                    else "self_test",
                )
                descriptor = os.open(sample, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                created.append(sample)
                with os.fdopen(descriptor, "wb") as output:
                    output.write(VALID_INPUT)
                path.write_text(
                    json.dumps(
                        {
                            "operator_token": Token.objects.get(user=user).key,
                            "session_id": str(session.pk),
                            "ticket_id": str(ticket.pk),
                            "release_id": revision,
                            "collection_method": session.collection_method,
                            "corrected_csv": str(sample),
                        },
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
        except Exception:
            for created_path in created:
                created_path.unlink(missing_ok=True)
            raise CommandError(
                "Self-test preparation failed; check private output paths and database state."
            ) from None
        self.stdout.write(
            json.dumps(
                {
                    "prepared": True,
                    "session_id": str(session.pk),
                    "collection_method": session.collection_method,
                    "model_requests": 0,
                    "credentials_file": str(path),
                }
            )
        )
