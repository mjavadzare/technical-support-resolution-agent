import json
import time

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound

from support.actions import PolicyError, propose_retry, require_operator
from support.agent.protocol import AgentStop, ToolFailure
from support.models import Action, Evidence, InvestigationRun
from support.observations import ObservationTools
from support.serializers import AGENT_TOOL_SERIALIZERS


def action_data(action):
    return {
        "action_id": str(action.pk),
        "operation": action.operation,
        "state": action.state,
        "expected_job_version": action.expected_job_version,
        "request_hash": action.request_hash,
        "expires_at": action.expires_at.isoformat(),
        "approval_required": True,
        "evidence_ids": action.evidence_ids,
        "reason": action.reason,
    }


class InvestigationClient:
    supports_proposals = True

    def __init__(self, run):
        self.run = run
        self.ticket_id = str(run.ticket_id)
        self.clock = timezone.now()
        self.tools = ObservationTools(run.principal, run.ticket_id, run=run)

    def call(self, name, **arguments):
        started = time.perf_counter()
        arguments = json.loads(json.dumps(arguments, cls=DjangoJSONEncoder))
        with transaction.atomic():
            run = InvestigationRun.objects.select_for_update().get(pk=self.run.pk)
            if run.state != InvestigationRun.State.RUNNING or run.deadline_at <= timezone.now():
                raise AgentStop("BUDGET_EXCEEDED")
            if run.tool_calls >= run.budget["max_tool_calls"]:
                raise AgentStop("BUDGET_EXCEEDED")
            run.tool_calls += 1
            run.save(update_fields=["tool_calls"])
        try:
            require_operator(self.run.principal)
            serializer_class = AGENT_TOOL_SERIALIZERS.get(name)
            if serializer_class is None:
                raise PolicyError()
            if len(json.dumps(arguments).encode()) > 6000:
                raise PolicyError("INVALID_ARGUMENT")
            serializer = serializer_class(data=arguments)
            serializer.is_valid(raise_exception=True)
            values = serializer.validated_data
            if name == "propose_retry":
                action = propose_retry(self.run.principal, self.run, **values)
                response = self.tools._record(
                    name, action_data(action), action.expected_job_version
                )
            elif name == "get_action":
                action = Action.objects.filter(run=self.run, pk=values["action_id"]).first()
                if action is None:
                    raise NotFound()
                response = self.tools._record(
                    name, action_data(action), action.expected_job_version
                )
            else:
                response = getattr(self.tools, name)(**values)
        except (APIException, Http404) as exc:
            code = (
                exc.policy_code
                if isinstance(exc, PolicyError)
                else "POLICY_DENIED"
                if getattr(exc, "status_code", 404) in {403, 404}
                else "INVALID_ARGUMENT"
            )
            evidence = Evidence.objects.create(
                run=self.run,
                ticket=self.run.ticket,
                principal=self.run.principal,
                tool_name=name[:64],
                job_version=self.run.ticket.job.version,
                observation={"error": {"code": code}},
                arguments=arguments if len(json.dumps(arguments)) <= 6000 else {},
                status=code,
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
            raise ToolFailure(code, str(evidence.pk)) from None
        Evidence.objects.filter(pk=response["evidence_id"]).update(
            arguments=arguments, latency_ms=int((time.perf_counter() - started) * 1000)
        )
        return response
