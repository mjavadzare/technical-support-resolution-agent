import json
import uuid
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from evaluation.dataset import load_dataset
from evaluation.investigator import OpenAIInvestigator
from evaluation.runner import evaluate, write_report
from support.agent.context import LEGACY, PROFILES
from support.agent.protocol import AgentStop


class Command(BaseCommand):
    help = "Plan or explicitly run a paid OpenAI comparison on development/validation cases only."

    def add_arguments(self, parser):
        parser.add_argument(
            "--split", choices=["dev", "validation", "dev-validation"], default="dev"
        )
        parser.add_argument("--case-limit", type=int)
        parser.add_argument("--output", type=Path)
        parser.add_argument("--plan", action="store_true")
        parser.add_argument("--allow-paid-api", action="store_true")
        parser.add_argument("--context-profile", choices=PROFILES, default=LEGACY)

    def handle(self, *args, **options):
        splits = (
            ("dev", "validation") if options["split"] == "dev-validation" else (options["split"],)
        )
        cases = load_dataset().select(splits)
        limit = options["case_limit"]
        if limit is not None and not 1 <= limit <= len(cases):
            raise CommandError("Case limit must be within the selected split.")
        if options["plan"]:
            self.stdout.write(
                json.dumps(
                    {
                        "cases": limit or len(cases),
                        "splits": splits,
                        "holdout_consumed": False,
                        "model": settings.OPENAI_MODEL or None,
                        "api_configured": bool(settings.OPENAI_API_KEY),
                        "max_model_calls_per_case": settings.INVESTIGATION_BUDGET[
                            "max_model_calls"
                        ],
                        "cost_estimate_usd": None,
                        "network_calls": 0,
                        "context_profile": options["context_profile"],
                    }
                )
            )
            return
        if not options["allow_paid_api"]:
            raise CommandError(
                "No model requests made. Use --plan, or explicitly pass --allow-paid-api to incur provider charges."
            )
        if not getattr(settings, "EVALUATION_MODE", False):
            raise CommandError(
                "Use --settings=support_agent.evaluation_settings with an isolated evaluation database."
            )
        output = (
            options["output"]
            or Path("artifacts/evaluations")
            / f"openai-{timezone.now():%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
        )
        if output.exists():
            raise CommandError(
                "Use a new report directory; existing results are never overwritten."
            )
        candidate = None
        try:
            candidate = OpenAIInvestigator(context_profile=options["context_profile"])
            report = evaluate(
                candidate,
                splits=splits,
                case_limit=limit,
                max_calls=settings.INVESTIGATION_BUDGET["max_tool_calls"],
            )
            write_report(report, output)
        except (AgentStop, RuntimeError, ValueError, OSError) as exc:
            raise CommandError(str(exc)) from None
        finally:
            if candidate is not None:
                candidate.close()
        self.stdout.write(
            json.dumps(
                {"output": str(output), "summary": report["summary"], "holdout_consumed": False}
            )
        )
