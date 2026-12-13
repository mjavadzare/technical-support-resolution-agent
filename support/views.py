from django.conf import settings
from rest_framework.exceptions import NotFound
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from support.access import job_for, tickets_for
from support.observations import ObservationTools
from support.processing import submit_upload, verify_report
from support.serializers import TOOL_SERIALIZERS, UploadSerializer


class PrivateAPIView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response


class UploadView(PrivateAPIView):
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        serializer = UploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        raw = values["file"].read(settings.CSV_MAX_BYTES + 1)
        ticket = submit_upload(request.user, raw, values["message"], values["fault_mode"])
        return Response({"ticket_id": str(ticket.pk), "job_id": str(ticket.job_id)}, status=201)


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
