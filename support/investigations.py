import copy
import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from support.access import ticket_for
from support.actions import PolicyError, require_operator
from support.agent.client import InvestigationClient
from support.agent.context import ENCODER_VERSION, LEGACY
from support.agent.loop import PROMPT_VERSION, instructions_for, investigate
from support.agent.openai_provider import OpenAIProvider
from support.agent.protocol import AgentStop
from support.agent.results import finalize
from support.agent.tools import definitions
from support.models import Action, InvestigationRun, Job, ModelCall, Ticket


def configuration(language="en"):
    return {
        "provider": "openai-responses",
        "instructions_sha256": hashlib.sha256(instructions_for(language).encode()).hexdigest(),
        "language": language,
        "tools_sha256": hashlib.sha256(
            json.dumps(definitions(proposals=True), sort_keys=True).encode()
        ).hexdigest(),
        "retry_limit": settings.RETRY_LIMIT,
        "action_lifetime_seconds": settings.ACTION_LIFETIME_SECONDS,
        "approval_lifetime_seconds": settings.APPROVAL_LIFETIME_SECONDS,
        "execution_seconds": settings.ACTION_EXECUTION_SECONDS,
        "store": False,
        "automatic_retries": 0,
        "context_profile": settings.INVESTIGATION_CONTEXT_PROFILE,
        "context_encoder_version": ENCODER_VERSION,
    }


@transaction.atomic
def create_run(user, ticket_id):
    require_operator(user)
    authorized = ticket_for(user, ticket_id)
    job = Job.objects.select_for_update().get(pk=authorized.job_id)
    ticket = Ticket.objects.select_for_update().get(pk=authorized.pk)
    if ticket.job_id != job.pk:
        raise PolicyError("STALE_STATE")
    if ticket.replacements.filter(finished_at__isnull=True).exists():
        raise PolicyError("REPLACEMENT_PENDING")
    existing = ticket.investigations.filter(state__in=["pending", "running"]).first()
    if existing:
        return existing, False
    if not settings.OPENAI_MODEL or not settings.OPENAI_API_KEY:
        raise AgentStop("MODEL_NOT_CONFIGURED")
    if ticket.state in {Ticket.State.EXECUTING, Ticket.State.VERIFYING}:
        raise PolicyError()
    if ticket.actions.filter(execution__isnull=False, execution__finished_at__isnull=True).exists():
        raise PolicyError("EXECUTION_UNRESOLVED")
    # Re-investigation supersedes old proposals; it never silently updates one.
    ticket.actions.filter(
        state__in=[Action.State.PENDING_APPROVAL, Action.State.AUTHORIZED]
    ).update(state=Action.State.INVALIDATED)
    run = InvestigationRun.objects.create(
        ticket=ticket,
        principal=user,
        model=settings.OPENAI_MODEL,
        prompt_version=PROMPT_VERSION,
        budget=copy.deepcopy(settings.INVESTIGATION_BUDGET),
        configuration={**configuration(ticket.language), "job_id": str(job.pk)},
    )
    ticket.state, ticket.version = Ticket.State.INVESTIGATING, ticket.version + 1
    ticket.save(update_fields=["state", "version"])
    transaction.on_commit(lambda: publish_run(run.pk))
    return run, True


def publish_run(run_id):
    from support.tasks import investigate_ticket

    if not InvestigationRun.objects.filter(pk=run_id, state="pending").exists():
        return False
    try:
        investigate_ticket.apply_async(args=[str(run_id)], task_id=str(run_id), retry=False)
    except Exception:
        # The pending row is the durable dispatch intent. Never include broker URLs.
        InvestigationRun.objects.filter(pk=run_id, state="pending").update(
            dispatch_error="BROKER_UNAVAILABLE"
        )
        return False
    InvestigationRun.objects.filter(pk=run_id).update(dispatch_error="")
    return True


@transaction.atomic
def fail_run(run_id, code):
    context = InvestigationRun.objects.select_related("ticket").get(pk=run_id)
    job = Job.objects.select_for_update().get(pk=context.ticket.job_id)
    ticket = Ticket.objects.select_for_update().get(pk=context.ticket_id)
    run = InvestigationRun.objects.select_for_update().get(pk=run_id)
    if run.state not in {"pending", "running"}:
        return run
    run.state, run.error_code, run.finished_at = InvestigationRun.State.FAILED, code, timezone.now()
    run.save(update_fields=["state", "error_code", "finished_at"])
    run.actions.filter(state=Action.State.PENDING_APPROVAL).update(state=Action.State.INVALIDATED)
    if ticket.job_id == job.pk and run.created_at >= job.created_at:
        ticket.state, ticket.version = Ticket.State.ESCALATED, ticket.version + 1
        ticket.save(update_fields=["state", "version"])
    return run


def run_investigation(run_id, *, provider=None):
    owns_provider = provider is None
    with transaction.atomic():
        # Claim once. A redelivered RUNNING task is not permission to repeat paid calls.
        run = InvestigationRun.objects.select_for_update().get(pk=run_id)
        if run.state != InvestigationRun.State.PENDING:
            return run
        run.state, run.started_at = InvestigationRun.State.RUNNING, timezone.now()
        run.deadline_at = run.started_at + timedelta(seconds=run.budget["wall_seconds"])
        run.save(update_fields=["state", "started_at", "deadline_at"])

    def record_call(sequence, values, record=None):
        if values is None:
            current = InvestigationRun.objects.get(pk=run_id)
            if current.state != "running" or current.deadline_at <= timezone.now():
                raise AgentStop("BUDGET_EXCEEDED")
            return ModelCall.objects.create(run=run, sequence=sequence)
        for key, value in values.items():
            setattr(record, key, value)
        record.save(update_fields=list(values))

    try:
        require_operator(run.principal)
        ticket_for(run.principal, run.ticket_id)
        language = run.configuration.get("language", "en")
        current_configuration = configuration(language)
        if run.prompt_version != PROMPT_VERSION or any(
            run.configuration.get(key) != current_configuration[key]
            for key in ["instructions_sha256", "tools_sha256"]
        ):
            raise AgentStop("INVESTIGATION_CONFIGURATION_CHANGED")
        if run.configuration.get("context_encoder_version", ENCODER_VERSION) != ENCODER_VERSION:
            raise AgentStop("INVESTIGATION_CONFIGURATION_CHANGED")
        provider = provider or OpenAIProvider(model=run.model, language=language)
        decision = investigate(
            InvestigationClient(run),
            provider,
            run.budget,
            on_call=record_call,
            context_profile=run.configuration.get("context_profile", LEGACY),
            language=language,
        )
        return finalize(run.pk, decision)
    except (AgentStop, PolicyError) as exc:
        return fail_run(run_id, exc.code if isinstance(exc, AgentStop) else exc.policy_code)
    except Exception:
        # Unexpected exceptions are represented without persisting credentials or prompts.
        return fail_run(run_id, "INVESTIGATION_INTERNAL_ERROR")
    finally:
        if owns_provider and provider is not None and hasattr(provider, "close"):
            provider.close()
