from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from support.actions import (
    PolicyError,
    finalized_proposal,
    invalidate,
    locked_action,
    request_hash,
    retry_eligible,
    retry_evidence,
)
from support.models import Action, Approval, Ticket


def check_request(action):
    if action.operation != "retry_job" or action.request_hash != request_hash(
        action.job_id, action.expected_job_version, action.reason, action.evidence_ids
    ):
        raise PolicyError("REQUEST_CHANGED")


def review_action(
    user, ticket_id, action_id, *, decision, request_hash, expected_job_version, comment=""
):
    error, approval, created = None, None, False
    with transaction.atomic():
        job, ticket, action = locked_action(user, ticket_id, action_id)
        if (
            request_hash != action.request_hash
            or expected_job_version != action.expected_job_version
        ):
            raise PolicyError("REQUEST_MISMATCH")
        if decision not in Approval.Decision.values or len(comment) > 1000:
            raise PolicyError("INVALID_ARGUMENT")
        approval = Approval.objects.filter(action=action).first()
        if approval:
            if (
                approval.decision != decision
                or approval.comment != comment
                or approval.request_hash != request_hash
                or approval.expected_job_version != expected_job_version
            ):
                raise PolicyError("IDEMPOTENCY_CONFLICT")
            return approval, False
        if not finalized_proposal(action):
            raise PolicyError("PROPOSAL_NOT_FINALIZED")
        if (
            action.state != Action.State.PENDING_APPROVAL
            or ticket.state != Ticket.State.AWAITING_APPROVAL
        ):
            raise PolicyError("POLICY_DENIED")
        try:
            check_request(action)
            if action.expires_at <= timezone.now():
                raise PolicyError("ACTION_EXPIRED")
            retry_eligible(job, action.expected_job_version)
            retry_evidence(action.run, action.evidence_ids, job)
        except PolicyError as exc:
            error = exc.policy_code
            invalidate(action, ticket, error, expired=error == "ACTION_EXPIRED")
        if not error:
            approval = Approval.objects.create(
                action=action,
                approver=user,
                decision=decision,
                request_hash=action.request_hash,
                expected_job_version=action.expected_job_version,
                expires_at=min(
                    action.expires_at,
                    timezone.now() + timedelta(seconds=settings.APPROVAL_LIFETIME_SECONDS),
                ),
                comment=comment,
            )
            created = True
            action.state = (
                Action.State.AUTHORIZED if decision == "approve" else Action.State.REJECTED
            )
            action.save(update_fields=["state"])
            if decision == "reject":
                ticket.state, ticket.version = Ticket.State.INVESTIGATING, ticket.version + 1
                ticket.save(update_fields=["state", "version"])
    # Raise after commit so expiry/invalidation is not rolled back with the response.
    if error:
        raise PolicyError(error)
    return approval, created
