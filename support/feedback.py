"""Human corrections and handoffs share the recovery workflow's lock ordering."""

from django.db import transaction

from support.access import ticket_for
from support.actions import PolicyError, require_operator
from support.models import Action, Feedback, Job, Ticket


@transaction.atomic
def record_feedback(user, ticket_id, **values):
    require_operator(user)
    scoped = ticket_for(user, ticket_id)
    job = (
        Job.objects.select_for_update(of=("self",))
        .select_related("current_attempt")
        .get(pk=scoped.job_id)
    )
    ticket = Ticket.objects.select_for_update().get(pk=scoped.pk)
    previous = Feedback.objects.filter(ticket=ticket, request_id=values["request_id"]).first()
    if previous:
        if previous.operator_id != user.pk or any(
            getattr(previous, field) != value for field, value in values.items()
        ):
            raise PolicyError("IDEMPOTENCY_CONFLICT")
        return previous, False
    if ticket.job_id != job.pk:
        raise PolicyError("STALE_REVIEW")
    if ticket.replacements.filter(finished_at__isnull=True).exists():
        raise PolicyError("REPLACEMENT_PENDING")
    if (ticket.version, job.version) != (
        values["expected_ticket_version"],
        values["expected_job_version"],
    ):
        raise PolicyError("STALE_REVIEW")
    if ticket.investigations.filter(state__in=["pending", "running"]).exists():
        raise PolicyError("INVESTIGATION_ACTIVE")
    if ticket.actions.filter(execution__isnull=False, execution__finished_at__isnull=True).exists():
        raise PolicyError("EXECUTION_UNRESOLVED")
    latest = (
        ticket.investigations.filter(created_at__gte=job.created_at)
        .order_by("-created_at", "-id")
        .first()
    )
    if values["run_id"] != (latest.pk if latest else None):
        raise PolicyError("STALE_REVIEW")
    disposition = values["disposition"]
    if disposition != "keep" and ticket.state == Ticket.State.RESOLVED:
        raise PolicyError("VERIFIED_TICKET_TERMINAL")
    if disposition == "waiting_on_customer" and (
        job.state != "failed"
        or not job.current_attempt
        or job.current_attempt.failure_code != "INPUT_VALIDATION_FAILED"
        or not job.current_attempt.validation_errors
    ):
        raise PolicyError("VALIDATION_EVIDENCE_REQUIRED")
    if values["verdict"] != "accept":
        ticket.actions.filter(
            state__in=[Action.State.PENDING_APPROVAL, Action.State.AUTHORIZED]
        ).update(state=Action.State.INVALIDATED, error_code="OPERATOR_CORRECTION")
        if ticket.state == Ticket.State.AWAITING_APPROVAL:
            ticket.state = Ticket.State.INVESTIGATING
    if disposition != "keep":
        ticket.state = disposition
    feedback = Feedback.objects.create(ticket=ticket, operator=user, **values)
    ticket.version += 1
    ticket.save(update_fields=["state", "version"])
    return feedback, True
