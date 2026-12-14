"""Proposal policy. This module never dispatches work or grants approval."""

import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound

from support.access import job_for, membership_for, ticket_for
from support.models import (
    Action,
    ActionExecution,
    Evidence,
    InvestigationRun,
    Job,
    JobState,
    Membership,
    Runbook,
    Ticket,
)


class PolicyError(APIException):
    status_code = 409
    default_code = "POLICY_DENIED"

    def __init__(self, code="POLICY_DENIED"):
        self.policy_code = code
        super().__init__(code)


def require_operator(user):
    if membership_for(user).role != Membership.Role.OPERATOR:
        raise NotFound()


def action_for(user, ticket_id, action_id):
    require_operator(user)
    ticket = ticket_for(user, ticket_id)
    action = Action.objects.filter(pk=action_id, ticket=ticket, job_id=ticket.job_id).first()
    if action is None:
        raise NotFound()
    return action


def action_data(action):
    execution = (
        ActionExecution.objects.filter(action=action).select_related("attempt__dispatch").first()
    )
    return {
        "action_id": str(action.pk),
        "ticket_id": str(action.ticket_id),
        "job_id": str(action.job_id),
        "run_id": str(action.run_id),
        "operation": action.operation,
        "state": action.state,
        "expected_job_version": action.expected_job_version,
        "request_hash": action.request_hash,
        "expires_at": action.expires_at.isoformat(),
        "approval_required": action.state == Action.State.PENDING_APPROVAL,
        "evidence_ids": action.evidence_ids,
        "reason": action.reason,
        "error_code": action.error_code or None,
        "execution": None
        if execution is None
        else {
            "execution_id": str(execution.pk),
            "attempt_id": str(execution.attempt_id),
            "deadline_at": execution.deadline_at.isoformat(),
            "finished_at": execution.finished_at.isoformat() if execution.finished_at else None,
            "last_reconciled_at": execution.last_reconciled_at.isoformat()
            if execution.last_reconciled_at
            else None,
            "verification_id": str(execution.verification_id)
            if execution.verification_id
            else None,
            "dispatch": {
                "state": execution.attempt.dispatch.state,
                "last_error": execution.attempt.dispatch.last_error or None,
            },
            "result": execution.result,
        },
    }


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


def request_hash(job_id, expected_job_version, reason, evidence_ids):
    request = {
        "job_id": str(job_id),
        "expected_job_version": expected_job_version,
        "operation": "retry_job",
        "evidence_ids": sorted(str(value) for value in evidence_ids),
        "reason": reason,
    }
    return hashlib.sha256(
        json.dumps(request, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def retry_eligible(job, expected_job_version):
    if job.version != expected_job_version:
        raise PolicyError("STALE_STATE")
    attempt = job.current_attempt
    if (
        job.state != JobState.FAILED
        or not attempt
        or attempt.job_id != job.pk
        or attempt.state != JobState.FAILED
        or attempt.failure_code != "DEPENDENCY_UNAVAILABLE"
        or job.attempts.count() > settings.RETRY_LIMIT
        or attempt.number > settings.RETRY_LIMIT
        or job.attempts.filter(state__in=[JobState.QUEUED, JobState.RUNNING]).exists()
        or job.artifacts.exists()
        or hashlib.sha256(bytes(job.input_bytes)).hexdigest() != job.input_sha256
    ):
        raise PolicyError()


def retry_evidence(run, evidence_ids, job):
    rows = bound_evidence(run, evidence_ids)
    if any(row.job_version != job.version for row in rows):
        raise PolicyError("STALE_STATE")
    tools = {
        row.tool_name: row
        for row in sorted(rows, key=lambda row: row.created_at)
        if row.status == "ok"
    }
    observed_job, events, books = (
        tools.get(name) for name in ["get_job", "get_job_events", "search_runbooks"]
    )
    if (
        not observed_job
        or observed_job.observation.get("attempt_id") != str(job.current_attempt_id)
        or observed_job.observation.get("input_sha256") != job.input_sha256
        or not events
        or not any(
            event.get("code") == "DEPENDENCY_UNAVAILABLE"
            for event in events.observation.get("events", [])
        )
        or not books
    ):
        raise PolicyError()
    # A retrieved revision must still exist in the ticket's authorized scope.
    from django.db.models import Q

    for book in books.observation.get("results", []):
        if book.get("failure_code") != "DEPENDENCY_UNAVAILABLE":
            continue
        if Runbook.objects.filter(
            Q(organization_id=job.organization_id) | Q(organization__isnull=True),
            pk=book["runbook_id"],
            revision=book["revision"],
            failure_code="DEPENDENCY_UNAVAILABLE",
        ).exists():
            return rows
    raise PolicyError()


def locked_action(user, ticket_id, action_id):
    """Call inside atomic; all recovery writers lock job, ticket, then action."""
    require_operator(user)
    authorized = ticket_for(user, ticket_id)
    job = (
        Job.objects.select_for_update(of=("self",))
        .select_related("current_attempt")
        .get(pk=authorized.job_id)
    )
    ticket = Ticket.objects.select_for_update().get(pk=authorized.pk)
    if ticket.job_id != job.pk:
        raise PolicyError("STALE_STATE")
    action = Action.objects.select_for_update().filter(pk=action_id, ticket=ticket, job=job).first()
    if action is None:
        raise NotFound()
    return job, ticket, action


def finalized_proposal(action):
    run = action.run
    result = (run.result or {}).get("investigation_result") or {}
    proposal = result.get("proposed_action") or {}
    return (
        run.state == "completed"
        and result.get("outcome") == "action_proposed"
        and proposal.get("action_id") == str(action.pk)
    )


def invalidate(action, ticket, code, *, expired=False):
    action.state = Action.State.EXPIRED if expired else Action.State.INVALIDATED
    action.error_code = code
    action.save(update_fields=["state", "error_code"])
    if ticket.state == Ticket.State.AWAITING_APPROVAL:
        ticket.state, ticket.version = Ticket.State.INVESTIGATING, ticket.version + 1
        ticket.save(update_fields=["state", "version"])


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
    retry_eligible(job, expected_job_version)
    retry_evidence(run, evidence_ids, job)
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 1000:
        raise PolicyError("INVALID_ARGUMENT")
    digest = request_hash(job.pk, expected_job_version, reason, evidence_ids)
    existing = Action.objects.filter(run=run, operation="retry_job").first()
    if existing:
        if existing.request_hash != digest:
            raise PolicyError("IDEMPOTENCY_CONFLICT")
        if existing.expires_at <= timezone.now() or existing.state != Action.State.PENDING_APPROVAL:
            raise PolicyError()
        return existing
    return Action.objects.create(
        run=run,
        ticket=run.ticket,
        job=job,
        expected_job_version=expected_job_version,
        request_hash=digest,
        evidence_ids=sorted(evidence_ids),
        reason=reason,
        expires_at=timezone.now() + timedelta(seconds=settings.ACTION_LIFETIME_SECONDS),
    )
