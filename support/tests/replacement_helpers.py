import uuid
from unittest.mock import patch

from support.demo import INVALID_INPUT, ensure_organization, ensure_principal
from support.feedback import record_feedback
from support.models import Dispatch, Membership
from support.processing import process_attempt, submit_upload


def waiting_ticket():
    label = uuid.uuid4().hex[:12]
    organization = ensure_organization(f"correction-{label}")
    customer = ensure_principal(f"customer-{label}", organization, Membership.Role.CUSTOMER)
    operator = ensure_principal(f"operator-{label}", organization, Membership.Role.OPERATOR)
    with patch("support.processing.publish_dispatch"):
        ticket = submit_upload(customer, INVALID_INPUT, "Please correct this CSV")
    process_attempt(ticket.job.current_attempt_id)
    Dispatch.objects.filter(attempt_id=ticket.job.current_attempt_id).update(state="sent")
    ticket.refresh_from_db()
    record_feedback(
        operator,
        ticket.pk,
        request_id=uuid.uuid4(),
        expected_ticket_version=ticket.version,
        expected_job_version=ticket.job.version,
        run_id=None,
        verdict="correct",
        disposition="waiting_on_customer",
        summary="The amount column is missing.",
        reason="Reviewed validator evidence.",
        customer_reply_draft="Include an amount column.",
        handoff_target="",
    )
    ticket.refresh_from_db()
    return customer, operator, ticket
