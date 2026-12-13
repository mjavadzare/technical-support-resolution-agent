import copy
import json
import time
from datetime import timedelta

from django.core.serializers.json import DjangoJSONEncoder
from django.http import Http404
from rest_framework.exceptions import APIException

from support.models import Evidence
from support.observations import ObservationTools, timestamp
from support.serializers import TOOL_SERIALIZERS


class ToolFailure(RuntimeError):
    def __init__(self, code, evidence_id):
        self.code, self.evidence_id = code, evidence_id
        super().__init__(code)


class EvaluationClient:
    """Observation-only candidate interface. It never exposes fixture labels."""

    def __init__(
        self, principal, ticket_id, clock, *, unavailable_tools=(), stale_job_reads=0, max_calls=8
    ):
        self.clock = clock
        self.ticket_id = str(ticket_id)
        self._tools = ObservationTools(principal, ticket_id)
        self._unavailable = frozenset(unavailable_tools)
        self._stale_reads = stale_job_reads
        self._max_calls = max_calls
        self._budget_error = None
        self.trace = []

    def _error(self, tool, arguments, code, started):
        job_version = self._tools.ticket.job.version
        observation = {"error": {"code": code}}
        evidence = Evidence.objects.create(
            ticket=self._tools.ticket,
            principal=self._tools.user,
            tool_name=tool,
            job_version=job_version,
            observation=observation,
        )
        response = {
            "data": None,
            "error": observation["error"],
            "evidence_id": str(evidence.pk),
            "observed_at": timestamp(evidence.created_at),
            "job_version": job_version,
        }
        self.trace.append(
            {
                "tool": tool,
                "arguments": arguments,
                "succeeded": False,
                "response": response,
                "elapsed_ms": (time.perf_counter() - started) * 1000,
            }
        )
        return ToolFailure(code, str(evidence.pk))

    def call(self, name, **arguments):
        started = time.perf_counter()
        arguments = json.loads(json.dumps(arguments, cls=DjangoJSONEncoder))
        if len(self.trace) >= self._max_calls:
            if self._budget_error is None:
                self._budget_error = self._error(name, arguments, "BUDGET_EXCEEDED", started)
            raise self._budget_error
        if name not in TOOL_SERIALIZERS:
            raise self._error(name, arguments, "POLICY_DENIED", started)
        if name in self._unavailable:
            raise self._error(name, arguments, "UPSTREAM_UNAVAILABLE", started)
        try:
            serializer = TOOL_SERIALIZERS[name](data=arguments)
            serializer.is_valid(raise_exception=True)
            response = getattr(self._tools, name)(**serializer.validated_data)
        except (APIException, Http404) as exc:
            code = (
                "POLICY_DENIED"
                if isinstance(exc, Http404) or getattr(exc, "status_code", None) in {403, 404}
                else "INVALID_ARGUMENT"
            )
            raise self._error(name, arguments, code, started) from exc
        if name == "get_job" and self._stale_reads:
            self._stale_reads -= 1
            response = copy.deepcopy(response)
            version = max(1, response["job_version"] - 2)
            response["job_version"] = version
            response["observed_at"] = timestamp(self.clock - timedelta(seconds=1))
            response["data"].update(
                {"version": version, "state": "queued", "failure_code": "", "validation_errors": []}
            )
            Evidence.objects.filter(pk=response["evidence_id"]).update(
                job_version=version, observation=response["data"]
            )
        self.trace.append(
            {
                "tool": name,
                "arguments": arguments,
                "succeeded": True,
                "response": copy.deepcopy(response),
                "elapsed_ms": (time.perf_counter() - started) * 1000,
            }
        )
        return copy.deepcopy(response)

    @property
    def evidence_ids(self):
        return tuple(entry["response"]["evidence_id"] for entry in self.trace)
