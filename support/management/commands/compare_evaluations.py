import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from evaluation.regression import compare


class Command(BaseCommand):
    help = "Compare existing known-split reports and write review gates; no model or DB writes."

    def add_arguments(self, parser):
        parser.add_argument("--reference", type=Path, required=True)
        parser.add_argument("--candidate", type=Path, required=True)
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--fail-on-regression", action="store_true")
        parser.add_argument("--require-eligible", action="store_true")

    def handle(self, *args, **options):
        output = options["output"]
        if output.exists():
            raise CommandError("Use a fresh output file; existing results are never overwritten.")
        try:
            result = compare(options["reference"], options["candidate"])
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(result, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise CommandError("Report comparison failed: " + str(exc)) from exc
        self.stdout.write(
            json.dumps(
                {
                    "output": str(output),
                    "paired_cases": result["paired_cases"],
                    "gates": result["gates"],
                    "eligible_for_review": result["eligible_for_review"],
                    "template_regression": result["template_regression"],
                }
            )
        )
        if options["require_eligible"] and not result["eligible_for_review"]:
            raise CommandError("Candidate is not eligible for review; inspect the saved scorecard.")
        if options["fail_on_regression"] and not all(
            result["gates"][key] for key in ("no_observed_regressions", "no_critical_failures")
        ):
            raise CommandError(
                "Observed regression or critical failure; inspect the saved scorecard."
            )
