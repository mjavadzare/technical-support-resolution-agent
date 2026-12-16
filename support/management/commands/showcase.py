"""A reviewer can exercise real policy/services without a model, broker or persistent DB."""

import hashlib
import io
import json
import platform
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import django
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from support.demo import INVALID_INPUT, VALID_INPUT, ensure_organization, ensure_principal
from support.models import Job, Membership, ModelCall, SelfPilotSession
from support.pilot import shareable_report


def source_identity(allow_dirty):
    git_bin = shutil.which("git") or "git"
    try:
        revision = subprocess.check_output(  # noqa: S603  # resolved git binary, fixed args
            [git_bin, "rev-parse", "HEAD"], cwd=settings.BASE_DIR, text=True
        ).strip()
        dirty = bool(
            subprocess.check_output(  # noqa: S603  # resolved git binary, fixed args
                [git_bin, "status", "--porcelain"], cwd=settings.BASE_DIR, text=True
            ).strip()
        )
    except (OSError, subprocess.SubprocessError):
        raise CommandError("A Git checkout is required for source attribution.") from None
    if not re.fullmatch(r"[a-f0-9]{40}", revision) or (dirty and not allow_dirty):
        raise CommandError(
            "Commit changes first; --allow-dirty labels development runs explicitly."
        )
    return {
        "revision": revision,
        "working_tree_dirty": dirty,
        "requirements_sha256": hashlib.sha256(
            (settings.BASE_DIR / "requirements.txt").read_bytes()
        ).hexdigest(),
    }


def require(condition, check):
    if not condition:
        raise CommandError(f"Showcase check failed: {check}.")


def expect(response, status, code=None):
    require(response.status_code == status, f"expected HTTP-style status {status}")
    if code:
        require(response.data.get("error", {}).get("code") == code, code)
    return response.data


def review_body(detail, disposition="keep"):
    return {
        "request_id": str(uuid.uuid4()),
        "expected_ticket_version": detail["ticket"]["version"],
        "expected_job_version": detail["job"]["version"],
        "run_id": None,
        "verdict": "correct",
        "disposition": disposition,
        "summary": "Authored showcase: inspect validator errors and preserve input history.",
        "reason": "Automated acceptance fixture; not participant feedback.",
    }


def corrected_input_demo(revision):
    label = "showcase-" + uuid.uuid4().hex[:12]
    organization = ensure_organization(label)
    user = ensure_principal(label, organization, Membership.Role.OPERATOR)
    client = APIClient()
    token = Token.objects.create(user=user).key
    client.credentials(HTTP_AUTHORIZATION="Token " + token)
    uploaded = expect(
        client.post(
            "/api/uploads/",
            {"file": SimpleUploadedFile("invalid.csv", INVALID_INPUT), "message": "Showcase CSV"},
            format="multipart",
        ),
        201,
    )
    ticket_id = uploaded["ticket_id"]
    detail_path = f"/api/operator/tickets/{ticket_id}/"
    replacement_path = f"/api/tickets/{ticket_id}/replacements/"
    detail = expect(client.get(detail_path), 200)
    require(detail["job"]["failure_code"] == "INPUT_VALIDATION_FAILED", "typed validator failure")
    previous_id = detail["job"]["job_id"]
    previous_bytes = bytes(Job.objects.get(pk=previous_id).input_bytes)
    expect(
        client.post(
            detail_path + "feedback/", review_body(detail, "waiting_on_customer"), format="json"
        ),
        201,
    )
    # Explicitly authored setup: this session can never count as participant evidence.
    session = SelfPilotSession.objects.create(
        organization=organization,
        participant=user,
        ticket_id=ticket_id,
        release_id=revision,
        collection_method="automated_acceptance",
    )
    pilot_path = f"/api/operator/pilots/{session.pk}/"
    detail = expect(client.get(detail_path), 200)
    fields = {
        "request_id": str(uuid.uuid4()),
        "expected_job_id": previous_id,
        "expected_ticket_version": detail["ticket"]["version"],
        "expected_job_version": detail["job"]["version"],
    }
    feedback = fields | {
        "request_id": str(uuid.uuid4()),
        "outcome": "completed",
        "clarity_rating": 3,
        "notes": "Automated API contract fixture. Rating is a test value, not a usability score.",
    }
    expect(client.post(pilot_path, feedback, format="json"), 409, "SELF_TEST_INCOMPLETE")

    def replace():
        return client.post(
            replacement_path,
            fields | {"file": SimpleUploadedFile("corrected.csv", VALID_INPUT)},
            format="multipart",
        )

    created = expect(replace(), 201)
    replay = expect(replace(), 200)
    detail = expect(client.get(detail_path), 200)
    require(
        created["job_id"] == replay["job_id"] == detail["job"]["job_id"],
        "response replay reuses the same new job",
    )
    require(
        detail["ticket"]["state"] == "resolved"
        and detail["verification"]["passed"]
        and len(detail["replacements"]) == 1,
        "one verified corrected upload",
    )
    require(
        previous_bytes == bytes(Job.objects.get(pk=previous_id).input_bytes) == INVALID_INPUT,
        "original input preserved",
    )
    report = expect(client.get(f"/api/jobs/{created['job_id']}/report/"), 200)
    require(
        report["content"]
        == {
            "row_count": 3,
            "total_amount": "30.00",
            "categories": [
                {"category": "books", "row_count": 2, "total_amount": "20.00"},
                {"category": "tools", "row_count": 1, "total_amount": "10.00"},
            ],
        },
        "hand-calculated report reference",
    )
    expect(client.post(detail_path + "feedback/", review_body(detail), format="json"), 201)
    expect(client.post(pilot_path, feedback, format="json"), 409, "STALE_REVIEW")
    current = expect(client.get(detail_path), 200)
    feedback |= {
        "request_id": str(uuid.uuid4()),
        "expected_job_id": current["job"]["job_id"],
        "expected_ticket_version": current["ticket"]["version"],
        "expected_job_version": current["job"]["version"],
    }
    expect(client.post(pilot_path, feedback, format="json"), 201)
    expect(client.post(pilot_path, feedback, format="json"), 200)
    expect(
        client.post(pilot_path, feedback | {"clarity_rating": 5}, format="json"),
        409,
        "IDEMPOTENCY_CONFLICT",
    )
    other = ensure_principal(
        "foreign-" + uuid.uuid4().hex[:12],
        ensure_organization("foreign-" + uuid.uuid4().hex[:12]),
        Membership.Role.OPERATOR,
    )
    client.credentials(HTTP_AUTHORIZATION="Token " + Token.objects.create(user=other).key)
    expect(client.get(detail_path), 404)
    expect(client.get(pilot_path), 404)
    session.refresh_from_db()
    summary = shareable_report(session)
    require(summary["participant_evidence"] is False, "no participant claim")
    require("feedback_notes" not in summary and "operator_token" not in summary, "bounded export")
    return {
        "ticket_state": current["ticket"]["state"],
        "report": report["content"],
        "replacement_uploads": summary["measurements"]["replacement_uploads"],
        "verified_replacements": summary["measurements"]["verified_replacements"],
        "automated_operator_reviews": summary["measurements"]["participant_reviews"],
        "original_input_preserved": True,
        "duplicate_upload_created_jobs": 0,
        "feedback_submission": "automated_contract_only",
        "premature_completion_rejected": True,
        "stale_feedback_rejected": True,
        "changed_feedback_replay_rejected": True,
        "cross_organization_reads_rejected": True,
        "participant_evidence": False,
    }


class Command(BaseCommand):
    help = "Run a no-model reviewer demo in isolated in-memory SQLite; export a bounded evidence report."

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path, default=Path("artifacts/showcase"))
        parser.add_argument("--allow-dirty", action="store_true")

    def handle(self, *args, **options):
        if not (
            getattr(settings, "SHOWCASE_ISOLATED", False)
            and connection.vendor == "sqlite"
            and connection.settings_dict["NAME"] == ":memory:"
            and settings.CELERY_TASK_ALWAYS_EAGER
            and settings.SIMULATOR_ENABLED
            and settings.CELERY_BROKER_URL == "memory://"
            and not settings.OPENAI_API_KEY
            and not settings.OPENAI_MODEL
        ):
            raise CommandError(
                "Use --settings=support_agent.showcase_settings; application DBs are refused."
            )
        path = options["output"]
        if path.exists():
            raise CommandError(
                "Choose a new output directory; existing reports are never overwritten."
            )
        source = source_identity(options["allow_dirty"])
        call_command("migrate", interactive=False, verbosity=0, stdout=io.StringIO())
        results = {}
        for name in ["smoke_demo", "smoke_recovery"]:
            stdout = io.StringIO()
            call_command(name, stdout=stdout)
            results[name] = json.loads(stdout.getvalue())
        require(
            results["smoke_demo"]
            == {"mode": "inline", "verified_reports": 1, "typed_failures": 2, "held_jobs": 1},
            "expected simulator outcomes",
        )
        require(
            results["smoke_recovery"]
            == {
                "mode": "inline",
                "synthetic_control_plane": True,
                "model_calls": 0,
                "approved_retries": 1,
                "verified_resolutions": 1,
                "attempts": 2,
                "replay_created_attempts": 0,
                "scheduled_recovery": False,
            },
            "one verified retry and safe replay",
        )
        corrected = corrected_input_demo(source["revision"])
        require(ModelCall.objects.count() == 0, "zero persisted model calls")
        report = {
            "schema_version": "showcase-v1",
            "source": source,
            "environment": {
                "python": platform.python_version(),
                "django": django.get_version(),
                "database": "disposable_in_memory_sqlite",
                "dispatch": "inline",
                "api_transport": "in_process_drf_client",
            },
            "scope": {
                "authored_fixtures": True,
                "synthetic_recovery_decision": True,
                "model_calls": 0,
                "holdout_consumed": False,
                "participant_evidence": False,
                "model_quality_measured": False,
                "hosted_production_measured": False,
            },
            "simulator": results["smoke_demo"],
            "approved_recovery": results["smoke_recovery"],
            "corrected_input": corrected,
        }
        path.mkdir(parents=True, exist_ok=False)
        with (path / "report.json").open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2)
            output.write("\n")
        with (path / "report.md").open("x", encoding="utf-8") as output:
            output.write(
                "# Resolve: reproducible workflow demonstration\n\n"
                f"Source: `{source['revision']}`; dirty tree: `{source['working_tree_dirty']}`.\n\n"
                "| Observed check | Result |\n| --- | --- |\n"
                "| Approved recovery | One retry, two attempts, verified report |\n"
                "| Retry response replay | Zero new attempts |\n"
                "| Corrected input | One linked new job, preserved original, verified report |\n"
                "| Upload response replay | Zero extra jobs |\n"
                "| Report reference | 3 rows; books 20.00 + tools 10.00 = 30.00 |\n"
                "| Access and review | Foreign reads, stale context and conflicting replay refused |\n"
                "| Model calls / holdout execution | 0 / none |\n\n"
                "Authored fixtures and a synthetic recovery decision; automated acceptance only. "
                "In-process API requests and inline processing in disposable SQLite do not establish "
                "LLM quality, human feedback, real queue delivery, PostgreSQL concurrency, TLS, "
                "hosted operation or performance. See report.json for measured values.\n"
            )
        self.stdout.write(
            json.dumps(
                {"showcase": "passed", "source": source, "model_calls": 0, "output": str(path)}
            )
        )
