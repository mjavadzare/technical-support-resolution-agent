"""Proposal policy. This module never dispatches work or grants approval."""

import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound

from support.access import job_for, membership_for
from support.models import Action, Evidence, InvestigationRun, Job, JobState, Membership


class PolicyError(APIException):
    status_code = 409
    default_code = "POLICY_DENIED"

    def __init__(self, code="POLICY_DENIED"):
        self.policy_code = code
        super().__init__(code)


def require_operator(user):
    if membership_for(user).role != Membership.Role.OPERATOR:
        raise NotFound()


def bound_evidence(run, evidence_ids):
    if not evidence_ids or len(evidence_ids) > 10 or len(set(evidence_ids)) != len(evidence_ids):
        raise PolicyError("INVALID_ARGUMENT")
    try:
        rows = list(
            Evidence.objects.filter(
                pk__in=evidence_ids, run=run, ticket=run.ticket, principal=run.principal
            )
        )
    except (ValueError, TypeError, ValidationError):
        # UUID coercion errors must not become a server error or reveal other evidence.
        raise PolicyError("INVALID_ARGUMENT") from None
    if len(rows) != len(evidence_ids):
        raise PolicyError("POLICY_DENIED")
    return rows


@transaction.atomic
def propose_retry(user, run, job_id, expected_job_version, reason, evidence_ids):
    require_operator(user)
    evidence_ids = [str(value) for value in evidence_ids]
    authorized = job_for(user, job_id)
    if run.principal_id != user.pk or run.ticket.job_id != authorized.pk:
        raise NotFound()
    # All proposal/finalization paths lock job, then ticket/run in this order.
    job = (
        Job.objects.select_for_update(of=("self",))
        .select_related("current_attempt")
        .get(pk=authorized.pk)
    )
    locked_run = InvestigationRun.objects.select_for_update().get(pk=run.pk)
    if locked_run.state != InvestigationRun.State.RUNNING:
        raise PolicyError("POLICY_DENIED")
    if locked_run.deadline_at and locked_run.deadline_at <= timezone.now():
        raise PolicyError("BUDGET_EXCEEDED")
    if job.version != expected_job_version:
        raise PolicyError("STALE_STATE")
    rows = bound_evidence(run, evidence_ids)
    if any(row.job_version != job.version for row in rows):
        raise PolicyError("STALE_STATE")
    attempt = job.current_attempt
    if (
        job.state != JobState.FAILED
        or not attempt
        or attempt.state != JobState.FAILED
        or attempt.failure_code != "DEPENDENCY_UNAVAILABLE"
        or job.attempts.count() > settings.RETRY_LIMIT
        or job.attempts.filter(state__in=[JobState.QUEUED, JobState.RUNNING]).exists()
        or job.artifacts.exists()
    ):
        raise PolicyError()
    tools = {row.tool_name: row for row in rows if row.status == "ok"}
    observed_job = tools.get("get_job")
    events = tools.get("get_job_events")
    books = tools.get("search_runbooks")
    if (
        not observed_job
        or observed_job.observation.get("attempt_id") != str(attempt.pk)
        or not events
        or not any(
            event.get("code") == "DEPENDENCY_UNAVAILABLE"
            for event in events.observation.get("events", [])
        )
        or not books
        or not any(
            book.get("failure_code") == "DEPENDENCY_UNAVAILABLE"
            for book in books.observation.get("results", [])
        )
    ):
        raise PolicyError()
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 1000:
        raise PolicyError("INVALID_ARGUMENT")
    request = {
        "job_id": str(job.pk),
        "expected_job_version": expected_job_version,
        "operation": "retry_job",
        "evidence_ids": sorted(evidence_ids),
        "reason": reason,
    }
    request_hash = hashlib.sha256(
        json.dumps(request, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    existing = Action.objects.filter(run=run, operation="retry_job").first()
    if existing:
        if existing.request_hash != request_hash:
            raise PolicyError("IDEMPOTENCY_CONFLICT")
        if existing.expires_at <= timezone.now() or existing.state != Action.State.PENDING_APPROVAL:
            raise PolicyError()
        return existing
    return Action.objects.create(
        run=run,
        ticket=run.ticket,
        job=job,
        expected_job_version=expected_job_version,
        request_hash=request_hash,
        evidence_ids=sorted(evidence_ids),
        reason=reason,
        expires_at=timezone.now() + timedelta(seconds=settings.ACTION_LIFETIME_SECONDS),
    )
