"""Authorized corrected input, preserved lineage and verification before closure."""

import hashlib
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from support.access import membership_for, ticket_for
from support.actions import PolicyError
from support.i18n import LANGUAGES
from support.models import Action, Dispatch, Evidence, Job, JobAttempt, ReplacementUpload, Ticket
from support.processing import create_queued_job, verify_report


def replacement_data(row):
    previous_attempt = row.previous_job.current_attempt
    return {
        "replacement_id": str(row.pk),
        "previous_job_id": str(row.previous_job_id),
        "job_id": str(row.job_id),
        "attempt_id": str(row.attempt_id),
        "outcome": row.outcome,
        "error_code": row.error_code,
        "created_at": row.created_at,
        "finished_at": row.finished_at,
        "previous_input_sha256": row.previous_job.input_sha256,
        "input_sha256": row.job.input_sha256,
        "csv_locale": row.job.csv_locale,
        "previous_csv_locale": row.previous_job.csv_locale,
        "previous_failure_code": previous_attempt.failure_code if previous_attempt else "",
        "verification_id": str(row.verification_id) if row.verification_id else None,
    }


@transaction.atomic
def replace_upload(
    user,
    ticket_id,
    raw,
    *,
    request_id,
    expected_job_id,
    expected_ticket_version,
    expected_job_version,
    csv_locale=None,
):
    membership_for(user)
    if csv_locale is not None and csv_locale not in LANGUAGES:
        raise ValidationError({"csv_locale": "Unsupported language or CSV locale."})
    scoped = ticket_for(user, ticket_id)
    # Lock the snapshot job before the ticket, as every other workflow writer does.
    previous = (
        Job.objects.select_for_update(of=("self",))
        .select_related("current_attempt")
        .get(pk=scoped.job_id)
    )
    ticket = Ticket.objects.select_for_update().get(pk=scoped.pk)
    if len(raw) > settings.CSV_MAX_BYTES:
        raise ValidationError({"file": "Upload exceeds the configured byte limit."})
    digest = hashlib.sha256(raw).hexdigest()
    existing = (
        ReplacementUpload.objects.select_related("job", "previous_job")
        .filter(ticket=ticket, request_id=request_id)
        .first()
    )
    if existing:
        if (
            existing.uploaded_by_id != user.pk
            or existing.previous_job_id != expected_job_id
            or existing.expected_ticket_version != expected_ticket_version
            or existing.expected_job_version != expected_job_version
            or existing.job.input_sha256 != digest
            or existing.job.csv_locale != (csv_locale or existing.previous_job.csv_locale)
        ):
            raise PolicyError("IDEMPOTENCY_CONFLICT")
        return existing, False
    if ticket.job_id != previous.pk or (ticket.job_id, ticket.version, previous.version) != (
        expected_job_id,
        expected_ticket_version,
        expected_job_version,
    ):
        raise PolicyError("STALE_REPLACEMENT")
    if ticket.investigations.filter(state__in=["pending", "running"]).exists():
        raise PolicyError("INVESTIGATION_ACTIVE")
    if ticket.actions.filter(execution__isnull=False, execution__finished_at__isnull=True).exists():
        raise PolicyError("EXECUTION_UNRESOLVED")
    if ticket.replacements.filter(finished_at__isnull=True).exists():
        raise PolicyError("REPLACEMENT_PENDING")
    attempt = previous.current_attempt
    if (
        ticket.state != Ticket.State.WAITING_ON_CUSTOMER
        or previous.state != "failed"
        or not attempt
        or attempt.state != "failed"
        or attempt.failure_code != "INPUT_VALIDATION_FAILED"
        or not attempt.validation_errors
    ):
        raise PolicyError("VALIDATION_EVIDENCE_REQUIRED")
    csv_locale = csv_locale or previous.csv_locale
    if digest == previous.input_sha256 and csv_locale == previous.csv_locale:
        raise PolicyError("INPUT_UNCHANGED")
    if ticket.replacements.count() >= 5:
        raise PolicyError("REPLACEMENT_LIMIT_REACHED")
    job = create_queued_job(
        organization=ticket.organization,
        requester=ticket.requester,
        raw=raw,
        version=previous.version + 1,
        csv_locale=csv_locale,
    )
    replacement = ReplacementUpload.objects.create(
        ticket=ticket,
        previous_job=previous,
        job=job,
        attempt=job.current_attempt,
        uploaded_by=user,
        request_id=request_id,
        expected_ticket_version=expected_ticket_version,
        expected_job_version=expected_job_version,
        deadline_at=timezone.now() + timedelta(seconds=settings.REPLACEMENT_PROCESSING_SECONDS),
    )
    ticket.actions.filter(
        state__in=[Action.State.PENDING_APPROVAL, Action.State.AUTHORIZED]
    ).update(state="invalidated", error_code="INPUT_REPLACED")
    ticket.job, ticket.state, ticket.version = job, Ticket.State.VERIFYING, ticket.version + 1
    ticket.save(update_fields=["job", "state", "version"])
    Evidence.objects.create(
        ticket=ticket,
        principal=user,
        tool_name="replace_upload",
        job_version=job.version,
        observation={
            "replacement_id": str(replacement.pk),
            "previous_job_id": str(previous.pk),
            "job_id": str(job.pk),
            "input_sha256": digest,
        },
    )
    return replacement, True


@transaction.atomic
def reconcile_replacement(attempt_id):
    attempt = JobAttempt.objects.filter(pk=attempt_id).first()
    context = ReplacementUpload.objects.filter(attempt_id=attempt_id).first() if attempt else None
    if not context:
        return None
    job = Job.objects.select_for_update().get(pk=context.job_id)
    ticket = Ticket.objects.select_for_update().get(pk=context.ticket_id)
    replacement = ReplacementUpload.objects.select_for_update().get(pk=context.pk)
    if replacement.finished_at:
        return replacement
    now = timezone.now()
    replacement.last_reconciled_at = now
    replacement.save(update_fields=["last_reconciled_at"])
    if ticket.job_id != job.pk or job.current_attempt_id != attempt.pk:
        replacement.outcome, replacement.error_code = "escalated", "REPLACEMENT_BINDING_CHANGED"
        replacement.finished_at = now
        replacement.save(update_fields=["outcome", "error_code", "finished_at"])
        return replacement
    attempt.refresh_from_db()
    if job.state not in {"succeeded", "failed"} or attempt.state != job.state:
        if now >= replacement.deadline_at and replacement.outcome != "unknown":
            replacement.outcome, replacement.error_code = "unknown", "REPLACEMENT_OUTCOME_UNKNOWN"
            replacement.save(update_fields=["outcome", "error_code"])
            Dispatch.objects.filter(attempt=attempt).update(
                state="suspended", last_error="REPLACEMENT_OUTCOME_UNKNOWN"
            )
            ticket.state, ticket.version = Ticket.State.ESCALATED, ticket.version + 1
            ticket.save(update_fields=["state", "version"])
        return replacement
    if job.state == "succeeded":
        verification = verify_report(ticket)
        replacement.verification = verification
        replacement.outcome = "resolved" if verification.passed else "escalated"
        replacement.error_code = "" if verification.passed else "VERIFICATION_FAILED"
    else:
        replacement.outcome = (
            "waiting_on_customer"
            if attempt.failure_code == "INPUT_VALIDATION_FAILED"
            else "escalated"
        )
        replacement.error_code = attempt.failure_code
    replacement.finished_at = now
    replacement.save(update_fields=["outcome", "error_code", "verification", "finished_at"])
    Dispatch.objects.filter(attempt=attempt).update(state="sent", last_error="")
    ticket.state, ticket.version = replacement.outcome, ticket.version + 1
    ticket.save(update_fields=["state", "version"])
    Evidence.objects.create(
        ticket=ticket,
        principal=replacement.uploaded_by,
        tool_name="reconcile_replacement",
        job_version=job.version,
        observation={
            "replacement_id": str(replacement.pk),
            "job_id": str(job.pk),
            "outcome": replacement.outcome,
            "verification_id": str(replacement.verification_id)
            if replacement.verification_id
            else None,
        },
    )
    return replacement
