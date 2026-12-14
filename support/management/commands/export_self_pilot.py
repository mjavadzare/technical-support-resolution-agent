import json
import os
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from support.models import SelfPilotSession
from support.pilot import shareable_report


class Command(BaseCommand):
    help = "Export a bounded self-test summary without notes, credentials, names or CSV rows."

    def add_arguments(self, parser):
        parser.add_argument("session_id")
        parser.add_argument("--output", type=Path, required=True)

    def handle(self, *args, **options):
        try:
            session = SelfPilotSession.objects.get(pk=options["session_id"])
        except (SelfPilotSession.DoesNotExist, ValueError, ValidationError):
            raise CommandError("Self-test session unavailable.") from None
        report = shareable_report(session)
        path = options["output"]
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except OSError:
            raise CommandError("Choose a new private report path.") from None
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(report, output, indent=2)
            output.write("\n")
        self.stdout.write(
            json.dumps(
                {
                    "exported": True,
                    "mode": "self_test",
                    "feedback_submitted": report["feedback_submitted"],
                    "output": str(path),
                }
            )
        )
