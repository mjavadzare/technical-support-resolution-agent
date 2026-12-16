from django.conf import settings
from rest_framework.exceptions import NotFound
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from support.access import job_for, ticket_for, tickets_for
from support.actions import action_data, action_for, require_operator
from support.agent.protocol import AgentStop
from support.approvals import review_action
from support.investigations import create_run
from support.models import Approval, InvestigationRun
from support.observations import ObservationTools
from support.processing import submit_upload, verify_report
from support.recovery import execute_retry
from support.serializers import (
    TOOL_SERIALIZERS,
    ExecuteActionSerializer,
    ReplacementSerializer,
    ReviewActionSerializer,
    StrictSerializer,
    UploadSerializer,
)
from support.throttling import ThrottledAPIViewMixin


class PrivateAPIView(ThrottledAPIViewMixin, APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Referrer-Policy"] = "no-referrer"
        if isinstance(getattr(response, "data", None), dict) and "error" in response.data:
            from support.i18n import text

            response.data["error"].setdefault(
                "message",
                text("The request could not be completed. Check the details and try again."),
            )
        return response


def operator_action_data(action):
    data = action_data(action)
    approval = Approval.objects.filter(action=action).first()
    data["approval"] = (
        None
        if approval is None
        else {
            "approval_id": str(approval.pk),
            "approver_id": approval.approver_id,
            "decision": approval.decision,
            "request_hash": approval.request_hash,
            "expected_job_version": approval.expected_job_version,
            "expires_at": approval.expires_at.isoformat(),
            "comment": approval.comment,
        }
    )
    return data


class ActionView(PrivateAPIView):
    def get(self, request, ticket_id, action_id):
        return Response(operator_action_data(action_for(request.user, ticket_id, action_id)))


class ActionReviewView(PrivateAPIView):
    def post(self, request, ticket_id, action_id):
        action_for(request.user, ticket_id, action_id)
        serializer = ReviewActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _, created = review_action(request.user, ticket_id, action_id, **serializer.validated_data)
        return Response(
            operator_action_data(action_for(request.user, ticket_id, action_id)),
            status=201 if created else 200,
        )


class ActionExecuteView(PrivateAPIView):
    def post(self, request, ticket_id, action_id):
        action_for(request.user, ticket_id, action_id)
        serializer = ExecuteActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        action = execute_retry(request.user, ticket_id, action_id, **serializer.validated_data)
        return Response(
            operator_action_data(action), status=200 if action.execution.finished_at else 202
        )


class UploadView(PrivateAPIView):
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        serializer = UploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        raw = values["file"].read(settings.CSV_MAX_BYTES + 1)
        ticket = submit_upload(
            request.user,
            raw,
            values["message"],
            values["fault_mode"],
            language=values.get("language", request.LANGUAGE_CODE),
            csv_locale=values["csv_locale"],
        )
        return Response({"ticket_id": str(ticket.pk), "job_id": str(ticket.job_id)}, status=201)


class ReplacementView(PrivateAPIView):
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request, ticket_id):
        from support.replacements import replacement_data

        ticket = ticket_for(request.user, ticket_id)
        rows = ticket.replacements.select_related("job", "previous_job__current_attempt").order_by(
            "-created_at", "-id"
        )[:5]
        return Response({"results": [replacement_data(row) for row in rows]})

    def post(self, request, ticket_id):
        from support.replacements import replace_upload

        ticket_for(request.user, ticket_id)
        serializer = ReplacementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        raw = values.pop("file").read(settings.CSV_MAX_BYTES + 1)
        replacement, created = replace_upload(request.user, ticket_id, raw, **values)
        replacement.refresh_from_db()
        return Response(
            {
                "replacement_id": str(replacement.pk),
                "ticket_id": str(replacement.ticket_id),
                "previous_job_id": str(replacement.previous_job_id),
                "job_id": str(replacement.job_id),
                "outcome": replacement.outcome,
            },
            status=201 if created else 200,
        )


class TicketListView(PrivateAPIView):
    def get(self, request):
        tickets = tickets_for(request.user).order_by("-created_at", "id")[:50]
        return Response(
            {
                "results": [
                    {
                        "ticket_id": str(ticket.pk),
                        "job_id": str(ticket.job_id),
                        "state": ticket.state,
                        "message": ticket.message,
                    }
                    for ticket in tickets
                ],
                "limit": 50,
            }
        )


class TicketView(PrivateAPIView):
    def get(self, request, ticket_id):
        return Response(ObservationTools(request.user, ticket_id).get_ticket())


class JobView(PrivateAPIView):
    def get(self, request, job_id):
        job = job_for(request.user, job_id)
        return Response(ObservationTools(request.user, job.ticket.pk).get_job(job_id))


class ToolView(PrivateAPIView):
    def post(self, request, ticket_id, tool_name):
        tools = ObservationTools(request.user, ticket_id)
        serializer_class = TOOL_SERIALIZERS.get(tool_name)
        if serializer_class is None:
            raise NotFound()
        serializer = serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(getattr(tools, tool_name)(**serializer.validated_data))


class ReportView(PrivateAPIView):
    def get(self, request, job_id):
        job = job_for(request.user, job_id)
        verification = verify_report(job.ticket)
        if not verification.passed:
            return Response(
                {"error": {"code": "REPORT_NOT_VERIFIED", "checks": verification.checks}},
                status=409,
            )
        return Response(verification.artifact.payload)


class InvestigationListView(PrivateAPIView):
    def post(self, request, ticket_id):
        require_operator(request.user)
        ticket_for(request.user, ticket_id)
        serializer = StrictSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            run, created = create_run(request.user, ticket_id)
        except AgentStop as exc:
            return Response({"error": {"code": exc.code}}, status=503)
        return Response({"run_id": str(run.pk), "state": run.state, "created": created}, status=202)


class InvestigationView(PrivateAPIView):
    def get(self, request, ticket_id, run_id):
        require_operator(request.user)
        ticket = ticket_for(request.user, ticket_id)
        run = InvestigationRun.objects.filter(ticket=ticket, pk=run_id).first()
        if run is None:
            raise NotFound()
        return Response(
            {
                "run_id": str(run.pk),
                "state": run.state,
                "model": run.model,
                "prompt_version": run.prompt_version,
                "budget": run.budget,
                "configuration": run.configuration,
                "error_code": run.error_code or None,
                "dispatch_error": run.dispatch_error or None,
                "result": run.result,
                "usage": {
                    "tool_calls": run.tool_calls,
                    "model_calls": list(
                        run.model_calls.order_by("sequence").values(
                            "sequence",
                            "status",
                            "response_id",
                            "model",
                            "input_tokens",
                            "output_tokens",
                            "cached_tokens",
                            "context_bytes",
                            "latency_ms",
                            "error_code",
                        )
                    ),
                    "model_cost_usd": None,
                },
                "evidence": list(
                    run.evidence.order_by("created_at", "id").values(
                        "id",
                        "tool_name",
                        "job_version",
                        "observation",
                        "status",
                        "latency_ms",
                        "created_at",
                    )
                ),
            }
        )
