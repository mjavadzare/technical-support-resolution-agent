import hashlib
from datetime import timedelta
from decimal import localcontext

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from kombu.exceptions import OperationalError
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied, ValidationError

from support.access import membership_for
from support.csv_report import CsvValidationError, build_content, parse_csv
from support.i18n import LANGUAGES
from support.models import (
    Dispatch,
    Job,
    JobAttempt,
    JobEvent,
    JobState,
    Membership,
    ReportArtifact,
    Ticket,
    Verification,
)


def submit_upload(user, raw, message, fault_mode=Job.Fault.NONE, *, language="en", csv_locale="en"):
    membership = membership_for(user)
    if language not in LANGUAGES or csv_locale not in LANGUAGES:
        raise ValidationError("Unsupported language or CSV locale.")
    if len(raw) > settings.CSV_MAX_BYTES:
        raise ValidationError({"file": "Upload exceeds the configured byte limit."})
    if fault_mode not in Job.Fault.values:
        raise ValidationError({"fault_mode": "Unknown simulator mode."})
    if fault_mode != Job.Fault.NONE and (
        not settings.SIMULATOR_ENABLED or membership.role != Membership.Role.OPERATOR
    ):
        raise PermissionDenied("Simulator faults require an enabled simulator and operator role.")
    with transaction.atomic():
        job = create_queued_job(
            organization=membership.organization,
            requester=user,
            raw=raw,
            fault_mode=fault_mode,
            csv_locale=csv_locale,
        )
        ticket = Ticket.objects.create(
            organization=membership.organization,
            requester=user,
            job=job,
            message=message,
            language=language,
        )
    return ticket


def create_queued_job(
    *, organization, requester, raw, fault_mode=Job.Fault.NONE, version=1, csv_locale="en"
):
    """Internal factory; callers authorize and validate size inside their transaction."""
    job = Job.objects.create(
        organization=organization,
        requester=requester,
        input_bytes=raw,
        input_sha256=hashlib.sha256(raw).hexdigest(),
        fault_mode=fault_mode,
        version=version,
        csv_locale=csv_locale,
    )
    queued_at = timezone.now()
    held = fault_mode == Job.Fault.QUEUE_DELAY
    if held:
        queued_at -= timedelta(seconds=settings.QUEUE_DELAY_SECONDS + 5)
    attempt = JobAttempt.objects.create(job=job, number=1, queued_at=queued_at)
    job.current_attempt = attempt
    job.save(update_fields=["current_attempt"])
    dispatch = Dispatch.objects.create(
        attempt=attempt,
        state=Dispatch.State.HELD if held else Dispatch.State.PENDING,
    )
    JobEvent.objects.create(job=job, attempt=attempt, code="JOB_QUEUED")
    if held:
        JobEvent.objects.create(
            job=job,
            attempt=attempt,
            code="WORKER_OBSERVATION",
            details={"simulated": True, "eligible_workers": 0, "queue": "held-simulator"},
        )
    else:
        transaction.on_commit(lambda: publish_dispatch(dispatch.pk))
    return job


def publish_dispatch(dispatch_id, *, republish=False):
    from support.tasks import generate_report

    dispatch = Dispatch.objects.get(pk=dispatch_id)
    if dispatch.state != Dispatch.State.PENDING and not (
        republish and dispatch.state == Dispatch.State.SENT
    ):
        return False
    from support.models import ActionExecution, ReplacementUpload

    replacement = ReplacementUpload.objects.filter(attempt_id=dispatch.attempt_id).first()
    if replacement and (
        replacement.finished_at
        or replacement.outcome == "unknown"
        or replacement.deadline_at <= timezone.now()
    ):
        from support.replacements import reconcile_replacement

        reconcile_replacement(dispatch.attempt_id)
        return False
    if (
        republish
        and dispatch.last_attempt_at
        and (timezone.now() - dispatch.last_attempt_at).total_seconds()
        < settings.ACTION_REDISPATCH_SECONDS
    ):
        return False

    execution = (
        ActionExecution.objects.select_related("action", "attempt__job")
        .filter(attempt_id=dispatch.attempt_id)
        .first()
    )
    if execution:
        from support.recovery import reconcile_action

        if (
            execution.finished_at
            or execution.deadline_at <= timezone.now()
            or execution.action.state != "dispatching"
            or execution.attempt.state in {"succeeded", "failed"}
            or execution.attempt.job.current_attempt_id != execution.attempt_id
            or execution.attempt.job.input_sha256 != execution.input_sha256
        ):
            reconcile_action(execution.action_id)
            return False
        if (
            republish
            and dispatch.last_attempt_at
            and (timezone.now() - dispatch.last_attempt_at).total_seconds()
            < settings.ACTION_REDISPATCH_SECONDS
        ):
            return False
    # Persist the publication attempt before I/O. A lost response may still mean accepted;
    # any replay uses the same attempt/task ID and reconciles the existing business state.
    attempted_at = timezone.now()
    claimed = Dispatch.objects.filter(
        pk=dispatch.pk, last_attempt_at=dispatch.last_attempt_at
    ).update(last_attempt_at=attempted_at)
    if not claimed:
        return False
    try:
        generate_report.apply_async(
            args=[str(dispatch.attempt_id)],
            task_id=str(dispatch.attempt_id),
            retry=False,
        )
    except (OperationalError, RedisError, OSError):
        Dispatch.objects.filter(pk=dispatch.pk, last_attempt_at=attempted_at).update(
            last_error="UPSTREAM_UNAVAILABLE",
            last_attempt_at=attempted_at,
        )
        return False
    Dispatch.objects.filter(pk=dispatch.pk, last_attempt_at=attempted_at).update(
        state=Dispatch.State.SENT,
        last_error="",
        last_attempt_at=attempted_at,
    )
    return True


def process_attempt(attempt_id):
    """Redelivery may repeat pure calculation; only one terminal result is committed."""
    attempt = JobAttempt.objects.filter(pk=attempt_id).first()
    if attempt is None:
        return
    with transaction.atomic():
        job = Job.objects.select_for_update().get(pk=attempt.job_id)
        attempt.refresh_from_db()
        if job.current_attempt_id != attempt.pk or attempt.state not in {
            JobState.QUEUED,
            JobState.RUNNING,
        }:
            return
        if attempt.state == JobState.QUEUED:
            attempt.state, attempt.started_at = JobState.RUNNING, timezone.now()
            attempt.save(update_fields=["state", "started_at"])
            job.state, job.version = JobState.RUNNING, job.version + 1
            job.save(update_fields=["state", "version"])
            JobEvent.objects.create(job=job, attempt=attempt, code="PROCESSING_STARTED")
        raw = bytes(job.input_bytes)
    failure_code, errors, payload = "", [], None
    if hashlib.sha256(raw).hexdigest() != job.input_sha256:
        failure_code = "INPUT_INTEGRITY_FAILED"
    else:
        try:
            parsed = parse_csv(
                raw,
                max_bytes=settings.CSV_MAX_BYTES,
                max_rows=settings.CSV_MAX_ROWS,
                csv_locale=job.csv_locale,
            )
            if job.fault_mode == Job.Fault.TRANSIENT and attempt.number == 1:
                failure_code = "DEPENDENCY_UNAVAILABLE"
            else:
                payload = {
                    "schema_version": "1.0",
                    "job_id": str(job.pk),
                    "attempt_id": str(attempt.pk),
                    "input_sha256": parsed.input_sha256,
                    "content": build_content(parsed),
                }
        except CsvValidationError as exc:
            failure_code, errors = "INPUT_VALIDATION_FAILED", [exc.issue]
    with transaction.atomic():
        job = Job.objects.select_for_update().get(pk=job.pk)
        attempt.refresh_from_db()
        if job.current_attempt_id != attempt.pk or attempt.state != JobState.RUNNING:
            return
        attempt.state = JobState.FAILED if failure_code else JobState.SUCCEEDED
        attempt.failure_code, attempt.validation_errors = failure_code, errors
        attempt.finished_at = timezone.now()
        attempt.save(update_fields=["state", "failure_code", "validation_errors", "finished_at"])
        job.state, job.version = attempt.state, job.version + 1
        job.save(update_fields=["state", "version"])
        if payload is not None:
            ReportArtifact.objects.create(
                job=job,
                attempt=attempt,
                input_sha256=job.input_sha256,
                payload=payload,
            )
        JobEvent.objects.create(
            job=job,
            attempt=attempt,
            code=failure_code or "REPORT_GENERATED",
            details={"validation_errors": errors} if errors else {},
        )


def report_shape_valid(payload):
    if not isinstance(payload, dict) or set(payload) != {
        "schema_version",
        "job_id",
        "attempt_id",
        "input_sha256",
        "content",
    }:
        return False
    if payload["schema_version"] != "1.0" or any(
        not isinstance(payload[key], str) for key in ["job_id", "attempt_id", "input_sha256"]
    ):
        return False
    content = payload["content"]
    if not isinstance(content, dict) or set(content) != {"row_count", "total_amount", "categories"}:
        return False
    if (
        type(content["row_count"]) is not int
        or content["row_count"] < 1
        or not isinstance(content["total_amount"], str)
    ):
        return False
    if not isinstance(content["categories"], list) or not content["categories"]:
        return False
    return all(
        isinstance(item, dict)
        and set(item) == {"category", "row_count", "total_amount"}
        and isinstance(item["category"], str)
        and type(item["row_count"]) is int
        and item["row_count"] > 0
        and isinstance(item["total_amount"], str)
        for item in content["categories"]
    )


def independently_expected_content(parsed):
    """Separate arithmetic path from report generation, with hand-calculated test fixtures."""
    with localcontext() as context:
        context.prec = 40
        totals, counts = {}, {}
        for row in parsed.rows:
            totals[row.category] = totals.get(row.category, 0) + row.amount
            counts[row.category] = counts.get(row.category, 0) + 1
        return {
            "row_count": len(parsed.rows),
            "total_amount": format(sum(totals.values()), ".2f"),
            "categories": [
                {
                    "category": category,
                    "row_count": counts[category],
                    "total_amount": format(totals[category], ".2f"),
                }
                for category in sorted(totals)
            ],
        }


@transaction.atomic
def verify_report(ticket):
    job = Job.objects.select_for_update().get(pk=ticket.job_id)
    attempt = job.current_attempt
    artifact = ReportArtifact.objects.filter(job=job, attempt=attempt).first() if attempt else None
    checks = {
        "job_succeeded": bool(attempt and job.state == attempt.state == JobState.SUCCEEDED),
        "artifact_exists": artifact is not None,
        "schema_valid": bool(artifact and report_shape_valid(artifact.payload)),
        "request_matches": False,
        "content_valid": False,
    }
    if checks["schema_valid"]:
        payload = artifact.payload
        checks["request_matches"] = (
            job.organization_id == ticket.organization_id
            and job.requester_id == ticket.requester_id
            and payload["job_id"] == str(job.pk)
            and payload["attempt_id"] == str(attempt.pk)
            and payload["input_sha256"] == artifact.input_sha256 == job.input_sha256
            and hashlib.sha256(bytes(job.input_bytes)).hexdigest() == job.input_sha256
        )
        try:
            parsed = parse_csv(
                bytes(job.input_bytes),
                max_bytes=settings.CSV_MAX_BYTES,
                max_rows=settings.CSV_MAX_ROWS,
                csv_locale=job.csv_locale,
            )
            checks["content_valid"] = payload["content"] == independently_expected_content(parsed)
        except CsvValidationError:
            pass
    return Verification.objects.create(
        ticket=ticket,
        artifact=artifact,
        job_version=job.version,
        checks=checks,
        passed=all(checks.values()),
    )
