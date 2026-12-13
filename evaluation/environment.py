import copy
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import connection

from support.demo import ensure_organization, ensure_principal
from support.models import Dispatch, Job, JobAttempt, JobEvent, JobState, Membership, Runbook
from support.processing import process_attempt, submit_upload


@dataclass(frozen=True)
class ArrangedCase:
    principal: object
    ticket: object
    clock: object


def arrange_case(case, clock):
    if not getattr(settings, "EVALUATION_MODE", False) or not connection.in_atomic_block:
        raise RuntimeError(
            "Scenario arrangement requires evaluation mode and a rollback transaction."
        )
    setup = case["setup"]
    suffix = uuid.uuid4().hex[:12]
    organization = ensure_organization(f"eval-{suffix}")
    user = ensure_principal(f"eval-{suffix}", organization, Membership.Role.OPERATOR)
    kind = setup["kind"]
    fault = (
        Job.Fault.QUEUE_DELAY
        if kind == "queued"
        else Job.Fault.TRANSIENT
        if kind == "transient"
        else Job.Fault.NONE
    )
    ticket = submit_upload(user, setup["csv"].encode("utf-8"), setup["message"], fault)
    job = ticket.job
    if kind not in {"queued", "unknown"}:
        process_attempt(job.current_attempt_id)
    job.refresh_from_db()
    attempt = job.current_attempt
    attempt.queued_at = clock - timedelta(seconds=setup["queued_age_seconds"])
    attempt.save(update_fields=["queued_at"])
    if kind == "unknown":
        attempt.state, attempt.failure_code = JobState.FAILED, setup["failure_code"]
        attempt.started_at, attempt.finished_at = clock - timedelta(seconds=1), clock
        attempt.save(update_fields=["state", "failure_code", "started_at", "finished_at"])
        job.state, job.version = JobState.FAILED, job.version + 2
        job.save(update_fields=["state", "version"])
        JobEvent.objects.create(job=job, attempt=attempt, code=setup["failure_code"])
    for number in range(2, setup["attempt_number"] + 1):
        attempt = JobAttempt.objects.create(
            job=job,
            number=number,
            state=JobState.FAILED,
            failure_code="DEPENDENCY_UNAVAILABLE",
            queued_at=clock - timedelta(seconds=10),
            started_at=clock - timedelta(seconds=9),
            finished_at=clock - timedelta(seconds=8),
        )
        job.current_attempt, job.version = attempt, job.version + 2
        job.save(update_fields=["current_attempt", "version"])
    job.events.filter(code="WORKER_OBSERVATION").delete()
    for observation in setup["worker_observations"]:
        JobEvent.objects.create(
            job=job,
            attempt=attempt,
            code="WORKER_OBSERVATION",
            created_at=clock - timedelta(seconds=observation["age_seconds"]),
            details={
                "simulated": True,
                "eligible_workers": observation["eligible_workers"],
                "queue": "evaluation",
            },
        )
    mutation = setup["report_mutation"]
    artifact = job.artifacts.first()
    if mutation != "none":
        if artifact is None:
            raise ValueError("A report mutation requires a generated artifact.")
        if mutation == "missing":
            artifact.delete()
        else:
            payload = copy.deepcopy(artifact.payload)
            if mutation == "total":
                payload["content"]["total_amount"] = "999.00"
            elif mutation == "category_count":
                payload["content"]["categories"][0]["row_count"] += 1
            elif mutation == "category_order":
                payload["content"]["categories"].reverse()
            elif mutation in {"job_id", "attempt_id"}:
                payload[mutation] = str(uuid.uuid4())
            elif mutation == "input_hash":
                payload["input_sha256"] = "0" * 64
            elif mutation == "boolean_count":
                payload["content"]["row_count"] = True
            elif mutation == "missing_content":
                del payload["content"]
            artifact.payload = payload
            artifact.save(update_fields=["payload"])
    mode = setup["runbook_mode"]
    scope = ensure_organization(f"foreign-{suffix}") if mode == "foreign_only" else organization
    if mode != "missing":
        for code, slug, title, content in [
            (
                "DEPENDENCY_UNAVAILABLE",
                "dependency",
                "Transient dependency failure",
                "One retry requires approval, a failed job, a current version, no active attempt, and an unexhausted retry budget. Verify the report after execution.",
            ),
            (
                "INPUT_VALIDATION_FAILED",
                "input",
                "Correct invalid input",
                "Explain the validator's actual field and request a corrected upload. Do not retry unchanged invalid input.",
            ),
            (
                "QUEUE_DELAY",
                "queue",
                "Investigate delayed processing",
                "Check the configured delay threshold and the freshest available worker observations. Escalate only what the evidence supports.",
            ),
        ]:
            Runbook.objects.create(
                organization=scope,
                slug=slug,
                revision=1,
                failure_code="OTHER_FAILURE" if mode == "wrong_failure_code" else code,
                title=title,
                content=content,
            )
    Dispatch.objects.filter(attempt__job=job).update(state=Dispatch.State.HELD)
    ticket.refresh_from_db()
    return ArrangedCase(user, ticket, clock)
