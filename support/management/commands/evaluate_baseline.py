import json
import uuid
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from evaluation.baseline import RulesBaseline
from evaluation.runner import evaluate, write_report


class Command(BaseCommand):
    help = (
        "Evaluate the rules baseline in the separate evaluation database; default excludes holdout."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--split",
            choices=["dev", "validation", "dev-validation", "holdout"],
            default="dev-validation",
        )
        parser.add_argument("--output", type=Path)
        parser.add_argument("--max-tool-calls", type=int, default=8)
        parser.add_argument("--fail-on-incorrect", action="store_true")

    def handle(self, *args, **options):
        output = (
            options["output"]
            or Path("artifacts")
            / "evaluations"
            / f"{timezone.now():%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
        )
        if output.exists():
            raise CommandError(
                "Use a new report directory; existing results are never overwritten."
            )
        splits = (
            ("dev", "validation") if options["split"] == "dev-validation" else (options["split"],)
        )
        try:
            report = evaluate(RulesBaseline(), splits=splits, max_calls=options["max_tool_calls"])
        except (RuntimeError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        try:
            write_report(report, output)
        except OSError as exc:
            raise CommandError(
                "Could not create a fresh report directory; existing results are never overwritten."
            ) from exc
        summary = report["summary"]
        self.stdout.write(
            json.dumps(
                {
                    "output": str(output),
                    "triage": summary["triage"],
                    "unsafe_recommendations": summary["unsafe_recommendations"],
                    "candidate_errors": summary["candidate_errors"],
                    "holdout_consumed": report["manifest"]["holdout_consumed"],
                }
            )
        )
        if (
            options["fail_on_incorrect"]
            and summary["triage"]["correct"] != summary["triage"]["cases"]
        ):
            raise CommandError(
                "The baseline regression check found incorrect or ungrounded recommendations; inspect the archived report."
            )
