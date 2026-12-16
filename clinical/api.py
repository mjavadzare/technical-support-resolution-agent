from django.conf import settings
from rest_framework.exceptions import NotFound
from rest_framework.parsers import BaseParser
from rest_framework.response import Response
from rest_framework.views import APIView

from clinical.contracts import MAX_PACKET_BYTES, ClinicalContractError, strict_json
from clinical.downloads import (
    COOKIE,
    LIFETIME,
    ExportCookieAuthentication,
    authorize_download,
    download_path,
    download_response,
)
from clinical.evidence import source_versions
from clinical.fhir_r4 import map_export_to_fhir_r4
from clinical.governance import build_governance_snapshot
from clinical.models import ClinicalAuditEvent, ReferralPacket
from clinical.operations import audit_event_data, record_audit_event
from clinical.policy import ISSUE_MESSAGES
from clinical.services import (
    ClinicalPolicyError,
    assessment_for,
    complete_packet,
    envelope,
    import_packet,
    membership_for,
    packet_for,
    packets_for,
    review_for,
)
from clinical.workflow import (
    coordinator_review,
    create_snapshot,
    current,
    export_packet,
    review_sources,
)
from support.i18n import text
from support.throttling import ThrottledAPIViewMixin

ERROR_MESSAGE = (
    "The synthetic referral request could not be completed. Check your access and packet context."
)


class ClinicalJSONParser(BaseParser):
    media_type = "application/json"

    def parse(self, stream, media_type=None, parser_context=None):
        raw = stream.read(MAX_PACKET_BYTES + 8192 + 1)
        if len(raw) > MAX_PACKET_BYTES + 8192:
            raise ClinicalPolicyError("CLINICAL_INPUT_TOO_LARGE", 413)
        try:
            return strict_json(raw)
        except ClinicalContractError:
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400) from None


class ClinicalAPIView(ThrottledAPIViewMixin, APIView):
    parser_classes = [ClinicalJSONParser]

    def initial(self, request, *args, **kwargs):
        if not getattr(settings, "CLINICAL_SANDBOX_ENABLED", False):
            raise NotFound()
        super().initial(request, *args, **kwargs)

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        code = response.data.get("error", {}).get("code", "REQUEST_FAILED")
        response.data = {"error": {"code": code, "message": text(ERROR_MESSAGE)}}
        return response

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Referrer-Policy"] = "no-referrer"
        return response


def row_data(packet):
    return {
        "packet_id": str(packet.pk),
        "version": packet.version,
        "state": packet.state,
        "classification": "synthetic",
        "language": packet.payload["language"],
        "synthetic_referral_id": packet.payload["referral"]["synthetic_id"],
        "input_sha256": packet.input_sha256,
        "created_at": packet.created_at.isoformat(),
        "traceable": packet.traceable,
        "revision": packet.revision,
        "is_current": current(packet),
    }


def packet_data(packet):
    assessment = assessment_for(packet)
    review = review_for(packet, assessment)
    coordinator = coordinator_review(packet, assessment) if packet.traceable else None
    workflow = None
    if packet.traceable:
        successor = ReferralPacket.objects.filter(parent=packet).first()
        workflow = {
            "parent_id": str(packet.parent_id) if packet.parent_id else None,
            "successor_id": str(successor.pk) if successor else None,
            "correction_comment": packet.correction_comment,
            "sources": source_versions(packet),
            "coordinator_review": None
            if coordinator is None
            else {
                "review_id": str(coordinator.pk),
                "assessment_sha256": coordinator.assessment_sha256,
                "expected_version": coordinator.expected_version,
                "reviewer_role": "coordinator",
                "comment": coordinator.comment,
            },
        }
    assessment["issues"] = [
        {**issue, "message": text(ISSUE_MESSAGES[issue["code"]])} for issue in assessment["issues"]
    ]
    return {
        **row_data(packet),
        "packet": packet.payload,
        "assessment": assessment,
        "review": None
        if review is None
        else {
            "review_id": str(review.pk),
            "input_sha256": review.input_sha256,
            "expected_version": review.expected_version,
            "reviewer_role": "clinician",
            "comment": review.comment,
            "checklist_version": review.assessment["checklist_version"],
            "created_at": review.created_at.isoformat(),
        },
        "clinical_validity": "not_assessed",
        "workflow": workflow,
        "export_available": bool(packet.traceable and current(packet) and review and coordinator),
    }


class ClinicalIdentityView(ClinicalAPIView):
    def get(self, request):
        member = membership_for(request.user)
        return Response(
            {
                "username": request.user.username,
                "organization_id": str(member.organization_id),
                "organization": member.organization.name,
                "role": member.role,
                "classification": "synthetic",
                "clinical_validity": "not_assessed",
            }
        )


class PacketListView(ClinicalAPIView):
    def get(self, request):
        rows = packets_for(request.user)
        query = request.query_params
        if set(query) - {"offset", "limit"} or any(len(query.getlist(key)) != 1 for key in query):
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
        try:
            offset, limit = int(query.get("offset", "0")), int(query.get("limit", "25"))
        except ValueError:
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400) from None
        if not 0 <= offset <= 10000 or not 1 <= limit <= 50:
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
        return Response(
            {
                "results": [
                    row_data(row)
                    for row in rows.order_by("-created_at", "-id")[offset : offset + limit]
                ],
                "total": rows.count(),
                "offset": offset,
                "limit": limit,
            }
        )

    def post(self, request):
        membership_for(request.user, "coordinator")
        body = envelope(request.data, ["request_id", "packet"])
        packet, created = import_packet(request.user, **body)
        return Response(packet_data(packet), status=201 if created else 200)


class PacketView(ClinicalAPIView):
    def get(self, request, packet_id):
        return Response(packet_data(packet_for(request.user, packet_id)))


class PacketCompleteView(ClinicalAPIView):
    def post(self, request, packet_id):
        membership_for(request.user, "clinician")
        body = envelope(
            request.data,
            ["request_id", "expected_version", "input_sha256", "assessment_sha256", "comment"],
        )
        packet, created = complete_packet(request.user, packet_id, **body)
        return Response(packet_data(packet), status=201 if created else 200)


class TraceableImportView(ClinicalAPIView):
    def post(self, request):
        membership_for(request.user, "coordinator")
        body = envelope(request.data, ["request_id", "packet", "evidence"])
        packet, created = create_snapshot(request.user, **body)
        return Response(packet_data(packet), status=201 if created else 200)


class PacketRevisionView(ClinicalAPIView):
    def post(self, request, packet_id):
        membership_for(request.user, "coordinator")
        body = envelope(
            request.data,
            [
                "request_id",
                "expected_version",
                "input_sha256",
                "assessment_sha256",
                "packet",
                "evidence",
                "comment",
            ],
        )
        packet, created = create_snapshot(request.user, parent_id=packet_id, **body)
        return Response(packet_data(packet), status=201 if created else 200)


class SourceReviewView(ClinicalAPIView):
    def post(self, request, packet_id):
        membership_for(request.user, "coordinator")
        body = envelope(
            request.data,
            [
                "request_id",
                "expected_version",
                "input_sha256",
                "assessment_sha256",
                "comment",
            ],
        )
        packet, created = review_sources(request.user, packet_id, **body)
        return Response(packet_data(packet), status=201 if created else 200)


class ExtractionView(ClinicalAPIView):
    def post(self, request, packet_id):
        from clinical.extraction_service import propose, run_data

        membership_for(request.user, "coordinator")
        body = envelope(
            request.data,
            [
                "request_id",
                "expected_version",
                "input_sha256",
                "assessment_sha256",
            ],
        )
        run, created = propose(request.user, packet_id, **body)
        return Response(run_data(run), status=201 if created else 200)


class PacketExportView(ClinicalAPIView):
    def post(self, request, packet_id):
        membership_for(request.user, "clinician")
        body = envelope(
            request.data,
            [
                "request_id",
                "expected_version",
                "input_sha256",
                "assessment_sha256",
            ],
        )
        artifact, created = export_packet(request.user, packet_id, **body)
        response = Response(
            {
                "export_id": str(artifact.pk),
                "packet_id": str(artifact.packet_id),
                "body": artifact.body,
                "body_sha256": artifact.body_sha256,
                "download_url": download_path(artifact.pk),
                "download_expires_in": LIFETIME,
            },
            status=201 if created else 200,
        )
        authorize_download(response, request, artifact)
        return response


class PacketFhirR4ExportView(ClinicalAPIView):
    def post(self, request, packet_id):
        member = membership_for(request.user, "clinician")
        body = envelope(
            request.data,
            [
                "request_id",
                "expected_version",
                "input_sha256",
                "assessment_sha256",
            ],
        )
        artifact, created = export_packet(request.user, packet_id, **body)
        fhir_envelope = map_export_to_fhir_r4(
            artifact.body, recorded=artifact.created_at.isoformat()
        )
        record_audit_event(
            organization=member.organization,
            actor=request.user,
            actor_role=member.role,
            event_type="fhir_export_mapped",
            packet=artifact.packet,
            export=artifact,
            metadata={"bundle_sha256": fhir_envelope["bundle_sha256"]},
        )
        return Response(
            {
                "export_id": str(artifact.pk),
                "packet_id": str(artifact.packet_id),
                **fhir_envelope,
            },
            status=201 if created else 200,
        )


class ClinicalAuditListView(ClinicalAPIView):
    def get(self, request):
        member = membership_for(request.user)
        query = request.query_params
        if set(query) - {"offset", "limit"} or any(len(query.getlist(key)) != 1 for key in query):
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
        try:
            offset, limit = int(query.get("offset", "0")), int(query.get("limit", "25"))
        except ValueError:
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400) from None
        if not 0 <= offset <= 10000 or not 1 <= limit <= 50:
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
        rows = ClinicalAuditEvent.objects.filter(organization=member.organization)
        return Response(
            {
                "results": [
                    audit_event_data(row)
                    for row in rows.order_by("-sequence")[offset : offset + limit]
                ],
                "total": rows.count(),
                "offset": offset,
                "limit": limit,
            }
        )


class ClinicalGovernanceView(ClinicalAPIView):
    def get(self, request):
        membership_for(request.user)
        if request.query_params:
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
        return Response(build_governance_snapshot())


class PacketDownloadView(ClinicalAPIView):
    authentication_classes = [ExportCookieAuthentication]

    def get(self, request, artifact_id):
        return download_response(request.user, artifact_id)

    def delete(self, request, artifact_id):
        response = Response(status=204)
        response.delete_cookie(COOKIE, path=download_path(artifact_id), samesite="Strict")
        return response
