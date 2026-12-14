import copy
import json
import time
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from support.agent.client import InvestigationClient
from support.agent.protocol import Decision
from support.agent.results import finalize
from support.approvals import review_action
from support.demo import VALID_INPUT, ensure_organization, ensure_principal
from support.i18n import LANGUAGES, text
from support.locale_formats import sample_csv
from support.models import Action, InvestigationRun, Job, Membership, Runbook
from support.processing import submit_upload
from support.recovery import execute_retry


class Command(BaseCommand):
    help = "Exercise approved recovery with a synthetic control-plane decision and zero model requests."

    def add_arguments(self, parser):
        parser.add_argument("--broker", action="store_true")
        parser.add_argument("--language", choices=LANGUAGES, default="en")
        parser.add_argument("--timeout", type=int, default=30)
        parser.add_argument("--prepare-only", action="store_true")
        parser.add_argument("--maintenance", action="store_true")
        parser.add_argument("--isolated-production", action="store_true")
        parser.add_argument(
            "--credentials-file", type=Path, default=Path("artifacts/recovery-demo.json")
        )

    def handle(self, *args, **options):
        isolated = options["isolated_production"]
        if isolated and (
            connection.vendor != "postgresql"
            or not str(connection.settings_dict["NAME"]).startswith("resolve_ci_")
            or settings.OPENAI_API_KEY
            or settings.OPENAI_MODEL
            or not options["broker"]
            or not options["maintenance"]
            or options["prepare_only"]
        ):
            raise CommandError(
                "Isolated production smoke requires a resolve_ci_ PostgreSQL database, maintenance, broker and no model configuration."
            )
        if not settings.SIMULATOR_ENABLED and not isolated:
            raise CommandError("Recovery smoke requires SIMULATOR_ENABLED=true.")
        if options["broker"] == settings.CELERY_TASK_ALWAYS_EAGER:
            raise CommandError(
                "Use --broker only with eager execution disabled; otherwise enable eager execution."
            )
        timeout = max(1, min(options["timeout"], 60))
        label = uuid.uuid4().hex[:12]
        language = options["language"]
        organization = ensure_organization(f"recovery-smoke-{label}")
        user = ensure_principal(f"recovery-smoke-{label}", organization, Membership.Role.OPERATOR)
        with transaction.atomic():
            ticket = submit_upload(
                user,
                VALID_INPUT if language == "en" else sample_csv(language),
                text("Synthetic approved recovery smoke", language),
                Job.Fault.NONE if isolated else Job.Fault.TRANSIENT,
                language=language,
                csv_locale=language,
            )
            if isolated:
                # Trusted CI fixture only, committed before the outbox publishes.
                # Production HTTP fault controls remain disabled on every service.
                Job.objects.filter(pk=ticket.job_id).update(fault_mode=Job.Fault.TRANSIENT)
        self.wait(
            lambda: Job.objects.get(pk=ticket.job_id).state in {"succeeded", "failed"}, timeout
        )
        job = Job.objects.select_related("current_attempt").get(pk=ticket.job_id)
        if job.state != "failed" or job.current_attempt.failure_code != "DEPENDENCY_UNAVAILABLE":
            raise CommandError(
                "The initial attempt did not establish the expected dependency failure."
            )
        Runbook.objects.create(
            organization=organization,
            slug="retry",
            failure_code="DEPENDENCY_UNAVAILABLE",
            title=text("Smoke retry policy", language),
            content=text(
                "One retry after operator approval and fresh eligibility checks.", language
            ),
            language=language,
        )
        run = InvestigationRun.objects.create(
            ticket=ticket,
            principal=user,
            state="running",
            model="synthetic-control-plane-no-model",
            prompt_version="control-plane-smoke-v1",
            budget=copy.deepcopy(settings.INVESTIGATION_BUDGET),
            configuration={"synthetic_fixture": True, "model_requests": 0, "language": language},
            deadline_at=timezone.now() + timedelta(seconds=90),
        )
        client = InvestigationClient(run)
        observations = [
            client.call("get_job", job_id=str(job.pk)),
            client.call("get_job_events", job_id=str(job.pk)),
            client.call("search_runbooks", failure_code="DEPENDENCY_UNAVAILABLE"),
        ]
        finalize(
            run.pk,
            Decision(
                disposition="retry_recommended",
                diagnosis="transient_dependency_failure",
                reason="approved_retry_required",
                evidence_ids=[observation["evidence_id"] for observation in observations],
                job_version=job.version,
                validation_field=None,
                summary=text(
                    "Synthetic control-plane decision grounded in the dependency event and scoped runbook.",
                    language,
                ),
                uncertainty=text("Smoke fixture only; not an LLM quality measurement.", language),
                customer_reply_draft=text(
                    "A dependency retry requires operator approval.", language
                ),
            ),
        )
        action = Action.objects.get(run=run)
        if options["prepare_only"]:
            path = options["credentials_file"]
            path.parent.mkdir(parents=True, exist_ok=True)
            credentials = {
                "synthetic_control_plane": True,
                "operator_token": Token.objects.get_or_create(user=user)[0].key,
                "ticket_id": str(ticket.pk),
                "job_id": str(job.pk),
                "action_id": str(action.pk),
            }
            path.write_text(json.dumps(credentials, indent=2) + "\n", encoding="utf-8")
            path.chmod(0o600)
            self.stdout.write(
                json.dumps(
                    {
                        "prepared": True,
                        "synthetic_control_plane": True,
                        "model_calls": 0,
                        "credentials_file": str(path),
                    }
                )
            )
            return
        review_action(
            user,
            ticket.pk,
            action.pk,
            decision="approve",
            request_hash=action.request_hash,
            expected_job_version=action.expected_job_version,
        )
        if not options["maintenance"]:
            execute_retry(user, ticket.pk, action.pk, request_hash=action.request_hash)
        self.wait(
            lambda: Action.objects.get(pk=action.pk).state in {"succeeded", "failed", "unknown"},
            timeout,
        )
        action.refresh_from_db()
        ticket.refresh_from_db()
        execution = action.execution
        if (
            action.state != "succeeded"
            or ticket.state != "resolved"
            or not execution.verification
            or not execution.verification.passed
        ):
            raise CommandError("The approved retry did not produce a verified resolution.")
        content = execution.verification.artifact.payload["content"]
        book_category, tool_category = {
            "en": ("books", "tools"),
            "fa": ("کتاب", "ابزار"),
            "nl": ("boeken", "gereedschap"),
            "de": ("Bücher", "Werkzeuge"),
            "ja": ("書籍", "工具"),
            "ar": ("كتب", "أدوات"),
        }[language]
        expected = {
            "row_count": 3,
            "total_amount": "30.00",
            "categories": sorted(
                [
                    {"category": book_category, "row_count": 2, "total_amount": "20.00"},
                    {"category": tool_category, "row_count": 1, "total_amount": "10.00"},
                ],
                key=lambda row: row["category"],
            ),
        }
        if content != expected:
            raise CommandError(
                "The report disagrees with the smoke fixture's hand-calculated reference."
            )
        execute_retry(user, ticket.pk, action.pk, request_hash=action.request_hash)
        if job.attempts.count() != 2:
            raise CommandError("Response replay created an unexpected retry attempt.")
        self.stdout.write(
            json.dumps(
                {
                    "mode": "broker" if options["broker"] else "inline",
                    "synthetic_control_plane": True,
                    "model_calls": 0,
                    "approved_retries": 1,
                    "verified_resolutions": 1,
                    "attempts": 2,
                    "replay_created_attempts": 0,
                    "scheduled_recovery": options["maintenance"],
                }
            )
        )

    @staticmethod
    def wait(predicate, timeout):
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() >= deadline:
                raise CommandError(
                    "Timed out waiting for worker completion; inspect the durable action, attempt and dispatch."
                )
            time.sleep(0.1)
