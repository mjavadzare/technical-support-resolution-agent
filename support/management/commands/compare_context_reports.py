import json
from dataclasses import asdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from evaluation.compare_context import score_reports
from evaluation.costs import RateCard


class Command(BaseCommand):
    help = "Score paired existing live reports against the frozen context plan, without making API calls."

    def add_arguments(self, parser):
        parser.add_argument("--reference", nargs="+", type=Path, required=True)
        parser.add_argument("--candidate", nargs="+", type=Path, required=True)
        parser.add_argument("--rates", type=Path)
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--fail-on-gate", action="store_true")

    def handle(self, *args, **options):
        if options["output"].exists():
            raise CommandError("Existing scorecards are never overwritten.")
        try:
            card = (
                RateCard(**json.loads(options["rates"].read_text(encoding="utf-8")))
                if options["rates"]
                else None
            )
            result = score_reports(options["reference"], options["candidate"], card)
            result["rate_card"] = asdict(card) if card else None
            options["output"].parent.mkdir(parents=True, exist_ok=True)
            with options["output"].open("x", encoding="utf-8") as output:
                output.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(
            json.dumps(
                {
                    "output": str(options["output"]),
                    "gates": result["gates"],
                    "promotion_eligible": False,
                }
            )
        )
        if options["fail_on_gate"] and not result["known_split_gate_passed"]:
            raise CommandError(
                "Known-split gate failed; see the saved scorecard. Holdout confirmation remains separate."
            )
