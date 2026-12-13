import json
import uuid
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from evaluation.context_study import experiment_plan, run_context_study
from evaluation.dataset import load_dataset
from evaluation.runner import write_report


class Command(BaseCommand):
    help = "Compare lossless context encoders with a deterministic protocol replay and zero model requests."

    def add_arguments(self, parser):
        parser.add_argument(
            "--split", choices=["dev", "validation", "dev-validation"], default="dev-validation"
        )
        parser.add_argument("--case-limit", type=int)
        parser.add_argument("--output", type=Path)
        parser.add_argument("--plan", action="store_true")
        parser.add_argument("--fail-on-regression", action="store_true")

    def handle(self, *args, **options):
        splits = (
            ("dev", "validation") if options["split"] == "dev-validation" else (options["split"],)
        )
        plan, plan_hash = experiment_plan()
        count = len(load_dataset().select(splits))
        limit = options["case_limit"]
        if limit is not None and not 1 <= limit <= count:
            raise CommandError("Case limit must be within the selected split.")
        if options["plan"]:
            self.stdout.write(
                json.dumps(
                    {
                        "experiment_id": plan["experiment_id"],
                        "plan_sha256": plan_hash,
                        "cases": limit or count,
                        "trials_per_case": plan["offline_trials_per_case"],
                        "profiles": [plan["reference"], plan["candidate"]],
                        "holdout_consumed": False,
                        "model_requests": 0,
                        "network_calls": 0,
                    }
                )
            )
            return
        directory = (
            options["output"]
            or Path("artifacts/evaluations")
            / f"context-{timezone.now():%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
        )
        if directory.exists():
            raise CommandError(
                "Use a new report directory; existing reports are never overwritten."
            )
        try:
            report = run_context_study(splits=splits, case_limit=limit)
            write_report(report, directory)
        except (RuntimeError, ValueError, OSError) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps({"output": str(directory), "summary": report["summary"]}))
        if options["fail_on_regression"] and not report["summary"]["offline_gate_passed"]:
            raise CommandError(
                "Offline compatibility gate failed; inspect the saved report. Partial cohorts cannot pass the full gate."
            )
