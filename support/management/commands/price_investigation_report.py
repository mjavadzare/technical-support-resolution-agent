import json
from dataclasses import asdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from evaluation.costs import RateCard, cost_summary


class Command(BaseCommand):
    help = "Price an existing live investigator report from an explicit model rate snapshot; makes no API requests."

    def add_arguments(self, parser):
        parser.add_argument("--report", type=Path, required=True)
        parser.add_argument("--rates", type=Path, required=True)
        parser.add_argument("--output", type=Path, required=True)

    def handle(self, *args, **options):
        if options["output"].exists():
            raise CommandError("Existing accounting reports are never overwritten.")
        try:
            directory = options["report"]
            manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            configuration = manifest.get("candidate_configuration") or {}
            if (
                configuration.get("provider") != "openai-responses"
                or manifest.get("report_version") != "1.0"
            ):
                raise ValueError(
                    "Accounting requires a real OpenAI investigator report, not a synthetic replay."
                )
            records = [
                json.loads(line)
                for line in (directory / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            if [record["case_id"] for record in records] != manifest["case_ids"]:
                raise ValueError("Report case records do not match its manifest.")
            rate_card = RateCard(**json.loads(options["rates"].read_text(encoding="utf-8")))
            calls = []
            for record in records:
                usage = record.get("model_usage")
                if not usage:
                    # An interrupted/uninstrumented case has unknown cost, not zero calls/cost.
                    calls.append(
                        {"input_tokens": None, "output_tokens": None, "cached_tokens": None}
                    )
                else:
                    calls.extend(usage)
            result = {
                "report_manifest": manifest,
                "rate_card": asdict(rate_card),
                "cost": cost_summary(calls, rate_card, verified_resolutions=0),
            }
            options["output"].parent.mkdir(parents=True, exist_ok=True)
            with options["output"].open("x", encoding="utf-8") as output:
                output.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps(result["cost"]))
