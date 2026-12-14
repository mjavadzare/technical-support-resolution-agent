"""Operator-authorized retry execution and reconciliation of one durable attempt."""

import json
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from jsonschema import Draft202012Validator, FormatChecker
from rest_framework.exceptions import NotFound

from support.access import membership_for
from support.actions import (
    PolicyError,
    finalized_proposal,
    invalidate,
    locked_action,
    retry_eligible,
    retry_evidence,
)
from support.approvals import check_request
from support.i18n import text
from support.models import (
    Action,
    ActionExecution,
    Approval,
    Dispatch,
    Evidence,
    Job,
    JobAttempt,
    JobEvent,
    Membership,
    Ticket,
)
from support.observations import timestamp
from support.processing import publish_dispatch, verify_report


def execute_retry(user, ticket_id, action_id, *, request_hash):
    error = None
    with transaction.atomic():
        job, ticket, action = locked_action(user, ticket_id, action_id)
        execution = ActionExecution.objects.filter(action=action).first()
        if execution:
            # Reconcile before checking a now-stale job version or expired approval.
            if request_hash != execution.request_hash:
                raise PolicyError("IDEMPOTENCY_CONFLICT")
            _reconcile_locked(job, ticket, action, execution)
        else:
            if request_hash != action.request_hash:
                raise PolicyError("REQUEST_MISMATCH")
            approval = Approval.objects.filter(action=action, decision="approve").first()
            if not approval:
                raise PolicyError("APPROVAL_REQUIRED")
            if action.state != Action.State.AUTHORIZED:
                raise PolicyError("POLICY_DENIED")
            try:
                check_request(action)
                if (
                    approval.request_hash != action.request_hash
                    or approval.expected_job_version != action.expected_job_version
                ):
                    raise PolicyError("REQUEST_CHANGED")
                if min(action.expires_at, approval.expires_at) <= timezone.now():
                    raise PolicyError("APPROVAL_EXPIRED")
                approver = membership_for(approval.approver)
                if (
                    approver.role != Membership.Role.OPERATOR
                    or approver.organization_id != ticket.organization_id
                ):
                    raise PolicyError("APPROVER_REVOKED")
                if not finalized_proposal(action) or ticket.state != Ticket.State.AWAITING_APPROVAL:
                    raise PolicyError("POLICY_DENIED")
                retry_eligible(job, action.expected_job_version)
                retry_evidence(action.run, action.evidence_ids, job)
            except (PolicyError, NotFound) as exc:
                error = exc.policy_code if isinstance(exc, PolicyError) else "APPROVER_REVOKED"
                invalidate(action, ticket, error, expired=error == "APPROVAL_EXPIRED")
            if not error:
                number = max(job.attempts.values_list("number", flat=True)) + 1
                attempt = JobAttempt.objects.create(job=job, number=number)
                job.current_attempt, job.state, job.version = attempt, "queued", job.version + 1
                job.save(update_fields=["current_attempt", "state", "version"])
                execution = ActionExecution.objects.create(
                    action=action,
                    approval=approval,
                    attempt=attempt,
                    request_hash=action.request_hash,
                    idempotency_key=action.idempotency_key,
                    input_sha256=job.input_sha256,
                    deadline_at=timezone.now()
                    + timedelta(seconds=settings.ACTION_EXECUTION_SECONDS),
                )
                dispatch = Dispatch.objects.create(attempt=attempt)
                action.state, action.error_code = Action.State.DISPATCHING, ""
                action.save(update_fields=["state", "error_code"])
                ticket.state, ticket.version = Ticket.State.EXECUTING, ticket.version + 1
                ticket.save(update_fields=["state", "version"])
                JobEvent.objects.create(
                    job=job,
                    attempt=attempt,
                    code="APPROVED_RETRY_QUEUED",
                    details={"action_id": str(action.pk)},
                )
                _evidence(
                    action,
                    "retry_dispatched",
                    {
                        "action_id": str(action.pk),
                        "attempt_id": str(attempt.pk),
                        "approval_id": str(approval.pk),
                        "request_hash": action.request_hash,
                    },
                    job.version,
                )
                transaction.on_commit(lambda: publish_dispatch(dispatch.pk))
    if error:
        raise PolicyError(error)
    return Action.objects.get(pk=action.pk)


def _evidence(action, tool_name, observation, job_version):
    return Evidence.objects.create(
        run=action.run,
        ticket=action.ticket,
        principal=action.approval.approver,
        tool_name=tool_name,
        job_version=job_version,
        observation=observation,
    )


def _unknown(job, ticket, action, execution, code):
    Dispatch.objects.filter(attempt=execution.attempt, state=Dispatch.State.PENDING).update(
        state=Dispatch.State.SUSPENDED, last_error=code
    )
    if action.state != Action.State.UNKNOWN or action.error_code != code:
        _evidence(
            action,
            "reconcile_retry",
            {
                "action_id": str(action.pk),
                "attempt_id": str(execution.attempt_id),
                "state": "unknown",
                "error_code": code,
            },
            job.version,
        )
        action.state, action.error_code = Action.State.UNKNOWN, code
        action.save(update_fields=["state", "error_code"])
    if ticket.state != Ticket.State.ESCALATED:
        ticket.state, ticket.version = Ticket.State.ESCALATED, ticket.version + 1
        ticket.save(update_fields=["state", "version"])


def _reconcile_locked(job, ticket, action, execution):
    if execution.finished_at:
        return
    now = timezone.now()
    execution.last_reconciled_at = now
    execution.save(update_fields=["last_reconciled_at"])
    attempt = JobAttempt.objects.get(pk=execution.attempt_id)
    if (
        job.current_attempt_id != attempt.pk
        or attempt.job_id != job.pk
        or ticket.job_id != job.pk
        or job.input_sha256 != execution.input_sha256
    ):
        _unknown(job, ticket, action, execution, "EXECUTION_BINDING_CHANGED")
        return
    if attempt.state not in {"succeeded", "failed"}:
        if now >= execution.deadline_at:
            _unknown(job, ticket, action, execution, "RECONCILIATION_DEADLINE_EXCEEDED")
        return
    if job.state != attempt.state:
        _unknown(job, ticket, action, execution, "EXECUTION_BINDING_CHANGED")
        return
    verification, proof, evidence = None, None, []
    success, reason = False, "action_failed"
    if attempt.state == "succeeded":
        ticket.state = Ticket.State.VERIFYING
        ticket.save(update_fields=["state"])
        verification = verify_report(ticket)
        observed = _evidence(
            action,
            "inspect_report",
            {
                "verification_id": str(verification.pk),
                "passed": verification.passed,
                "artifact_id": str(verification.artifact_id) if verification.artifact_id else None,
                "checks": verification.checks,
            },
            job.version,
        )
        evidence.append(
            {
                "evidence_id": str(observed.pk),
                "source": "report_check",
                "summary": text(
                    "Backend checked the retry report against its job, attempt and immutable input.",
                    ticket.language,
                ),
            }
        )
        success, reason = verification.passed, "verification_failed"
        if success:
            proof = {
                "verification_id": str(verification.pk),
                "action_id": str(action.pk),
                "attempt_id": str(attempt.pk),
                "artifact_id": str(verification.artifact_id),
                "verified_at": timestamp(verification.created_at),
                "checks": verification.checks,
            }
    action.state = Action.State.SUCCEEDED if success else Action.State.FAILED
    action.error_code = "" if success else reason.upper()
    action.save(update_fields=["state", "error_code"])
    observed = _evidence(
        action,
        "reconcile_retry",
        {
            "action_id": str(action.pk),
            "attempt_id": str(attempt.pk),
            "attempt_state": attempt.state,
            "failure_code": attempt.failure_code,
            "state": action.state,
            "request_hash": execution.request_hash,
        },
        job.version,
    )
    evidence.append(
        {
            "evidence_id": str(observed.pk),
            "source": "action_result",
            "summary": text(
                "The control service reconciled the one attempt committed for this approved action.",
                ticket.language,
            ),
        }
    )
    result = {
        "schema_version": "1.0",
        "ticket_id": str(ticket.pk),
        "job_id": str(job.pk),
        "job_version": job.version,
        "observed_at": timestamp(now),
        "outcome": "resolved" if success else "escalated",
        "diagnosis": "processing_completed" if success else "insufficient_evidence",
        "summary": text(
            "The approved retry produced an independently verified report.", ticket.language
        )
        if success
        else text(
            "The approved retry failed processing or report verification; operator attention is required.",
            ticket.language,
        ),
        "uncertainty": text(
            "This result describes the persisted simulator attempt and checks at the recorded time.",
            ticket.language,
        ),
        "evidence": evidence,
        "proposed_action": None,
        "customer_action": None,
        "escalation_reason": None if success else reason,
        "verification": proof,
        "customer_reply_draft": text(
            "Your report was regenerated and passed verification.", ticket.language
        )
        if success
        else text(
            "The retry did not establish a correct report. We have escalated the case for review.",
            ticket.language,
        ),
    }
    schema = json.loads(
        (settings.BASE_DIR / "contracts/investigation-result.schema.json").read_text(
            encoding="utf-8"
        )
    )
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(result)
    execution.verification, execution.result, execution.finished_at = verification, result, now
    execution.save(update_fields=["verification", "result", "finished_at"])
    Dispatch.objects.filter(attempt=attempt).update(state=Dispatch.State.SENT, last_error="")
    ticket.state, ticket.version = (
        (Ticket.State.RESOLVED if success else Ticket.State.ESCALATED),
        ticket.version + 1,
    )
    ticket.save(update_fields=["state", "version"])


@transaction.atomic
def reconcile_action(action_id):
    """Trusted worker/recovery entry point; HTTP callers authenticate before reaching it."""
    context = Action.objects.select_related("ticket").get(pk=action_id)
    job = Job.objects.select_for_update().get(pk=context.job_id)
    ticket = Ticket.objects.select_for_update().get(pk=context.ticket_id)
    action = Action.objects.select_for_update().get(pk=action_id)
    execution = ActionExecution.objects.filter(action=action).first()
    if execution:
        _reconcile_locked(job, ticket, action, execution)
    elif action.state in {Action.State.PENDING_APPROVAL, Action.State.AUTHORIZED}:
        approval = Approval.objects.filter(action=action).first()
        if action.expires_at <= timezone.now() or (
            approval and approval.expires_at <= timezone.now()
        ):
            invalidate(
                action, ticket, "APPROVAL_EXPIRED" if approval else "ACTION_EXPIRED", expired=True
            )
        elif action.state == Action.State.AUTHORIZED:
            try:
                if not approval or approval.decision != "approve":
                    raise PolicyError("APPROVAL_REQUIRED")
                membership = membership_for(approval.approver)
                if (
                    membership.role != Membership.Role.OPERATOR
                    or membership.organization_id != ticket.organization_id
                ):
                    raise PolicyError("APPROVER_REVOKED")
            except (NotFound, PolicyError) as exc:
                invalidate(
                    action,
                    ticket,
                    exc.policy_code if isinstance(exc, PolicyError) else "APPROVER_REVOKED",
                )
    return action


def reconcile_attempt(attempt_id):
    action_id = (
        ActionExecution.objects.filter(attempt_id=attempt_id)
        .values_list("action_id", flat=True)
        .first()
    )
    if action_id:
        reconcile_action(action_id)
