import copy
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.utils import timezone

from support.agent.protocol import Decision
from support.agent.results import finalize
from support.demo import VALID_INPUT, ensure_organization, ensure_principal
from support.models import Action, Dispatch, InvestigationRun, Job, Membership, Runbook
from support.observations import ObservationTools
from support.processing import process_attempt, submit_upload


def make_proposal():
    """Real service policy and result construction, without a model or broker call."""
    label = uuid.uuid4().hex[:12]
    organization = ensure_organization(f"recovery-{label}")
    user = ensure_principal(f"recovery-{label}", organization, Membership.Role.OPERATOR)
    with patch("support.processing.publish_dispatch"):
        ticket = submit_upload(user, VALID_INPUT, "Investigate failed report", Job.Fault.TRANSIENT)
    process_attempt(ticket.job.current_attempt_id)
    Dispatch.objects.filter(attempt_id=ticket.job.current_attempt_id).update(
        state=Dispatch.State.SENT
    )
    Runbook.objects.create(
        organization=organization,
        slug="dependency",
        failure_code="DEPENDENCY_UNAVAILABLE",
        title="Reviewed retry",
        content="One approved retry.",
    )
    run = InvestigationRun.objects.create(
        ticket=ticket,
        principal=user,
        state="running",
        model="offline-control-plane-test",
        budget=copy.deepcopy(settings.INVESTIGATION_BUDGET),
        deadline_at=timezone.now() + timedelta(seconds=90),
    )
    tools = ObservationTools(user, ticket.pk, run=run)
    responses = [
        tools.get_job(ticket.job_id),
        tools.get_job_events(ticket.job_id),
        tools.search_runbooks(failure_code="DEPENDENCY_UNAVAILABLE"),
    ]
    finalize(
        run.pk,
        Decision(
            disposition="retry_recommended",
            diagnosis="transient_dependency_failure",
            reason="approved_retry_required",
            evidence_ids=[response["evidence_id"] for response in responses],
            job_version=responses[0]["job_version"],
            validation_field=None,
            summary="Dependency failure and matching runbook support a reviewed retry.",
            uncertainty="Simulator evidence; operator approval required.",
            customer_reply_draft="The dependency failed. A retry requires operator approval.",
        ),
    )
    ticket.refresh_from_db()
    return user, ticket, Action.objects.get(run=run)
