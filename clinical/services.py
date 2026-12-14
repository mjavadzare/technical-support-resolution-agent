import copy
import re
import uuid

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException, NotFound

from clinical.contracts import ClinicalContractError, input_digest, validate_packet
from clinical.ingestion import inspect_packet
from clinical.models import AdministrativeReview, ClinicalMembership, ReferralPacket


class ClinicalPolicyError(APIException):
    def __init__(self, code, status=409):
        self.policy_code = code
        self.status_code = status
        super().__init__(code)


def membership_for(user, role=None):
    if not getattr(settings, "CLINICAL_SANDBOX_ENABLED", False) or not user.is_authenticated:
        raise NotFound()
    member = (
        ClinicalMembership.objects.select_related("organization")
        .filter(user_id=user.pk, user__is_active=True)
        .first()
    )
    if member is None or (role is not None and member.role != role):
        raise NotFound()
    return member


def packets_for(user):
    return ReferralPacket.objects.filter(organization=membership_for(user).organization)


def packet_for(user, packet_id):
    return get_object_or_404(packets_for(user), pk=packet_id)


def request_uuid(value):
    if not isinstance(value, str):
        raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400) from None
    if str(parsed) != value:
        raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
    return parsed


def envelope(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
    return value


@transaction.atomic
def import_packet(user, *, request_id, packet):
    member = membership_for(user, ClinicalMembership.Role.COORDINATOR)
    request_id = request_uuid(request_id)
    try:
        validate_packet(packet)
        assessment = inspect_packet(packet)
    except ClinicalContractError:
        raise ClinicalPolicyError("CLINICAL_INVALID_PACKET", 400) from None
    digest = input_digest(packet)
    row, created = ReferralPacket.objects.get_or_create(
        organization=member.organization,
        submitted_by=user,
        import_request_id=request_id,
        defaults={
            "payload": copy.deepcopy(packet),
            "input_sha256": digest,
            "state": assessment["status"],
        },
    )
    if row.input_sha256 != digest:
        raise ClinicalPolicyError("CLINICAL_IDEMPOTENCY_CONFLICT")
    return row, created


def assessment_for(packet):
    try:
        if not packet.synthetic_only or packet.input_sha256 != input_digest(packet.payload):
            raise ClinicalContractError("Packet integrity failure.")
        base = inspect_packet(packet.payload)
        if packet.traceable:
            from clinical.evidence import trace_assessment

            return trace_assessment(packet, base)
        return base
    except ClinicalContractError:
        raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE") from None


def review_for(packet, assessment):
    review = AdministrativeReview.objects.filter(packet=packet).first()
    if review is not None and (
        packet.state != ReferralPacket.State.COMPLETE
        or packet.version != review.expected_version + 1
        or review.input_sha256 != packet.input_sha256
        or review.assessment != assessment
    ):
        raise ClinicalPolicyError("CLINICAL_REVIEW_CONTEXT_CHANGED")
    if review is None and packet.state == ReferralPacket.State.COMPLETE:
        raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE")
    return review


@transaction.atomic
def complete_packet(
    user, packet_id, *, request_id, expected_version, input_sha256, assessment_sha256, comment
):
    member = membership_for(user, ClinicalMembership.Role.CLINICIAN)
    packet = get_object_or_404(
        ReferralPacket.objects.select_for_update(), pk=packet_id, organization=member.organization
    )
    # Recheck active role and organization after waiting for a concurrent completion.
    member = membership_for(user, ClinicalMembership.Role.CLINICIAN)
    if packet.organization_id != member.organization_id:
        raise NotFound()
    request_id = request_uuid(request_id)
    if packet.traceable:
        from clinical.workflow import coordinator_review, require_current

        require_current(packet)
        if coordinator_review(packet, assessment_for(packet)) is None:
            raise ClinicalPolicyError("CLINICAL_REVIEW_REQUIRED")
    if (
        type(expected_version) is not int
        or not 1 <= expected_version <= 2_147_483_647
        or not isinstance(input_sha256, str)
        or re.fullmatch(r"[a-f0-9]{64}", input_sha256) is None
        or not isinstance(assessment_sha256, str)
        or re.fullmatch(r"[a-f0-9]{64}", assessment_sha256) is None
        or not isinstance(comment, str)
        or not 10 <= len(comment.strip()) <= 2000
        or len(comment) > 2000
    ):
        raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
    request_hash = input_digest(
        {
            "reviewer_id": user.pk,
            "expected_version": expected_version,
            "input_sha256": input_sha256,
            "assessment_sha256": assessment_sha256,
            "comment": comment,
        }
    )
    assessment = assessment_for(packet)
    review = review_for(packet, assessment)
    if review is not None:
        if review.request_id == request_id and review.request_sha256 == request_hash:
            return packet, False
        raise ClinicalPolicyError(
            "CLINICAL_IDEMPOTENCY_CONFLICT"
            if review.request_id == request_id
            else "CLINICAL_ALREADY_REVIEWED"
        )
    if (
        packet.version != expected_version
        or packet.input_sha256 != input_sha256
        or assessment["assessment_sha256"] != assessment_sha256
    ):
        raise ClinicalPolicyError("CLINICAL_STALE_REVIEW")
    if not assessment["administrative_ready"]:
        raise ClinicalPolicyError("CLINICAL_PACKET_INCOMPLETE")
    if packet.state != ReferralPacket.State.READY:
        raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE")
    AdministrativeReview.objects.create(
        packet=packet,
        reviewer=user,
        request_id=request_id,
        request_sha256=request_hash,
        input_sha256=input_sha256,
        expected_version=expected_version,
        assessment=assessment,
        comment=comment,
    )
    packet.state = ReferralPacket.State.COMPLETE
    packet.version += 1
    packet.save(update_fields=["state", "version"])
    return packet, True
