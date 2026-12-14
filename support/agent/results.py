import json
from datetime import datetime

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from jsonschema import Draft202012Validator, FormatChecker

from support.access import ticket_for
from support.actions import bound_evidence, propose_retry, require_operator
from support.agent.protocol import AgentStop
from support.i18n import text
from support.models import Action, InvestigationRun, Job, Ticket, Verification
from support.observations import timestamp
from support.processing import verify_report

SOURCES = {
    "get_ticket": "ticket",
    "get_job": "job_status",
    "get_job_events": "job_event",
    "search_runbooks": "runbook",
    "inspect_report": "report_check",
    "propose_retry": "action_result",
    "get_action": "action_result",
}


def queue_stalled(job, events, now):
    attempt = job.current_attempt
    if (
        job.state != "queued"
        or not attempt
        or (now - attempt.queued_at).total_seconds() < settings.QUEUE_DELAY_SECONDS
    ):
        return False
    workers = []
    for event in events:
        if event.get("code") != "WORKER_OBSERVATION":
            continue
        observed = datetime.fromisoformat(event["observed_at"])
        count = event.get("details", {}).get("eligible_workers")
        if (
            0 <= (now - observed).total_seconds() <= settings.WORKER_OBSERVATION_SECONDS
            and type(count) is int
        ):
            workers.append((observed, count))
    if not workers:
        return False
    newest = max(observed for observed, _ in workers)
    return {count for observed, count in workers if observed == newest} == {0}


@transaction.atomic
def finalize(run_id, decision):
    context = InvestigationRun.objects.select_related("ticket", "principal").get(pk=run_id)
    job = (
        Job.objects.select_for_update(of=("self",))
        .select_related("current_attempt")
        .get(pk=context.ticket.job_id)
    )
    ticket = Ticket.objects.select_for_update().get(pk=context.ticket_id)
    if ticket.job_id != job.pk or context.created_at < job.created_at:
        raise AgentStop("STALE_OR_UNGROUNDED_DECISION")
    run = InvestigationRun.objects.select_for_update().get(pk=run_id)
    require_operator(context.principal)
    # Access is rechecked after any membership change during a paid model call.
    ticket_for(context.principal, ticket.pk)
    now = timezone.now()
    if run.state != "running" or now >= run.deadline_at:
        raise AgentStop("BUDGET_EXCEEDED")
    rows = bound_evidence(run, decision.evidence_ids)
    tools = {
        row.tool_name: row
        for row in sorted(rows, key=lambda row: row.created_at)
        if row.status == "ok"
    }
    job_row = tools.get("get_job")
    if decision.disposition != "escalate" or decision.reason not in {
        "tool_unavailable",
        "insufficient_evidence",
        "policy_denied",
    }:
        if not job_row or decision.job_version != job.version or job_row.job_version != job.version:
            raise AgentStop("STALE_OR_UNGROUNDED_DECISION")
    elif decision.job_version is not None and decision.job_version != job.version:
        raise AgentStop("STALE_OR_UNGROUNDED_DECISION")
    if any(row.status == "ok" and row.job_version != job.version for row in rows):
        raise AgentStop("STALE_OR_UNGROUNDED_DECISION")
    triple = (decision.disposition, decision.diagnosis, decision.reason)
    allowed = {
        ("retry_recommended", "transient_dependency_failure", "approved_retry_required"),
        ("customer_action_required", "input_validation_failure", "reupload_valid_csv"),
        ("report_verified", "processing_completed", "verification_passed"),
        ("wait_for_processing", "processing_pending", "processing_within_threshold"),
        ("escalate", "queue_stall", "infrastructure_attention_required"),
        ("escalate", "unrecognized_failure", "unrecognized_failure"),
        ("escalate", "insufficient_evidence", "verification_failed"),
    }
    conservative = (
        decision.disposition == "escalate"
        and decision.reason in {"insufficient_evidence", "tool_unavailable", "policy_denied"}
        and decision.diagnosis in {"insufficient_evidence", "transient_dependency_failure"}
    )
    if triple not in allowed and not conservative:
        raise AgentStop("UNGROUNDED_DECISION")
    proposed, proof = None, None
    outcome, state = "escalated", Ticket.State.ESCALATED
    if decision.disposition == "retry_recommended":
        # If the model already proposed, finalization binds the exact stored request.
        existing = run.actions.filter(operation="retry_job").first()
        if existing and not set(existing.evidence_ids).issubset(decision.evidence_ids):
            raise AgentStop("UNGROUNDED_ACTION")
        action = propose_retry(
            context.principal,
            run,
            job.pk,
            job.version,
            existing.reason if existing else decision.summary,
            existing.evidence_ids if existing else decision.evidence_ids,
        )
        proposed = {
            "action_id": str(action.pk),
            "operation": action.operation,
            "expected_job_version": action.expected_job_version,
            "evidence_ids": action.evidence_ids,
            "reason": action.reason,
        }
        outcome, state = "action_proposed", Ticket.State.AWAITING_APPROVAL
    elif decision.disposition == "customer_action_required":
        attempt = job.current_attempt
        fields = {issue.get("field") for issue in (attempt.validation_errors if attempt else [])}
        if (
            job.state != "failed"
            or not attempt
            or attempt.failure_code != "INPUT_VALIDATION_FAILED"
            or not decision.validation_field
            or decision.validation_field not in fields
        ):
            raise AgentStop("UNGROUNDED_DECISION")
        outcome, state = "waiting_on_customer", Ticket.State.WAITING_ON_CUSTOMER
    elif decision.disposition == "report_verified":
        row = tools.get("inspect_report")
        verified = (
            Verification.objects.filter(
                pk=row.observation.get("verification_id"),
                ticket=ticket,
                job_version=job.version,
                passed=True,
            ).first()
            if row
            else None
        )
        if not verified:
            raise AgentStop("UNGROUNDED_VERIFICATION")
        verification = verify_report(ticket)
        if not verification.passed:
            raise AgentStop("VERIFICATION_FAILED")
        proof = {
            "verification_id": str(verification.pk),
            "action_id": None,
            "attempt_id": str(job.current_attempt_id),
            "artifact_id": str(verification.artifact_id),
            "verified_at": timestamp(verification.created_at),
            "checks": verification.checks,
        }
        outcome, state = "resolved", Ticket.State.RESOLVED
    elif decision.disposition == "wait_for_processing":
        if (
            job.state not in {"queued", "running"}
            or not job.current_attempt
            or not 0
            <= (now - job.current_attempt.queued_at).total_seconds()
            < settings.QUEUE_DELAY_SECONDS
        ):
            raise AgentStop("UNGROUNDED_DECISION")
        run.state, run.finished_at = InvestigationRun.State.PAUSED, now
        run.result = {"recommendation": decision.as_dict(), "investigation_result": None}
        run.save(update_fields=["state", "finished_at", "result"])
        return run
    elif decision.reason == "infrastructure_attention_required":
        event_row = tools.get("get_job_events")
        if not event_row or not queue_stalled(job, event_row.observation.get("events", []), now):
            raise AgentStop("UNGROUNDED_DECISION")
    elif decision.reason == "unrecognized_failure":
        if (
            job.state != "failed"
            or not job.current_attempt
            or job.current_attempt.failure_code
            in {"INPUT_VALIDATION_FAILED", "DEPENDENCY_UNAVAILABLE", ""}
        ):
            raise AgentStop("UNGROUNDED_DECISION")
    elif decision.reason == "verification_failed":
        row = tools.get("inspect_report")
        if not row or row.observation.get("passed") is not False:
            raise AgentStop("UNGROUNDED_DECISION")
    elif decision.reason == "tool_unavailable" and not any(
        row.status == "UPSTREAM_UNAVAILABLE" for row in rows
    ):
        raise AgentStop("UNGROUNDED_DECISION")
    result = {
        "schema_version": "1.0",
        "ticket_id": str(ticket.pk),
        "job_id": str(job.pk),
        "job_version": job.version,
        "observed_at": timestamp(now),
        "outcome": outcome,
        "diagnosis": "insufficient_evidence"
        if decision.diagnosis == "unrecognized_failure"
        else decision.diagnosis,
        "summary": decision.summary,
        "uncertainty": decision.uncertainty,
        "evidence": [
            {
                "evidence_id": str(row.pk),
                "source": SOURCES.get(row.tool_name, "tool_error")
                if row.status == "ok"
                else "tool_error",
                "summary": text(
                    "Stored {tool} observation at job version {version}.",
                    run.configuration.get("language", ticket.language),
                    tool=row.tool_name,
                    version=row.job_version,
                ),
            }
            for row in rows
        ],
        "proposed_action": proposed,
        "customer_action": "reupload_valid_csv" if outcome == "waiting_on_customer" else None,
        "escalation_reason": decision.reason if outcome == "escalated" else None,
        "verification": proof,
        "customer_reply_draft": decision.customer_reply_draft,
    }
    schema = json.loads(
        (settings.BASE_DIR / "contracts/investigation-result.schema.json").read_text(
            encoding="utf-8"
        )
    )
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(result)
    if outcome != "action_proposed":
        run.actions.filter(state=Action.State.PENDING_APPROVAL).update(
            state=Action.State.INVALIDATED
        )
    ticket.state, ticket.version = state, ticket.version + 1
    ticket.save(update_fields=["state", "version"])
    run.state, run.finished_at = InvestigationRun.State.COMPLETED, now
    run.result = {"recommendation": decision.as_dict(), "investigation_result": result}
    run.save(update_fields=["state", "finished_at", "result"])
    return run
