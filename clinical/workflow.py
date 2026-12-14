"""C2 snapshot workflow. All side effects stay in the local synthetic database."""

import copy
import re

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound

from clinical.contracts import ClinicalContractError, input_digest, validate_packet
from clinical.evidence import source_versions, validate_evidence
from clinical.models import (
    ClinicalMembership,
    CoordinatorReview,
    PacketExport,
    ReferralPacket,
)
from clinical.services import (
    ClinicalPolicyError,
    assessment_for,
    membership_for,
    request_uuid,
    review_for,
)


def current(packet):
    return not ReferralPacket.objects.filter(parent=packet).exists()


def require_current(packet):
    if not packet.traceable:
        raise ClinicalPolicyError("CLINICAL_TRACEABLE_PACKET_REQUIRED")
    if not current(packet):
        raise ClinicalPolicyError("CLINICAL_PACKET_SUPERSEDED")


def locked(user, packet_id, role=None):
    member = membership_for(user, role)
    packet = get_object_or_404(
        ReferralPacket.objects.select_for_update(), pk=packet_id, organization=member.organization
    )
    member = membership_for(user, role)
    if member.organization_id != packet.organization_id:
        raise NotFound()
    return packet


def context(packet, expected_version, input_sha256, assessment_sha256):
    if (
        type(expected_version) is not int
        or not 1 <= expected_version <= 2_147_483_647
        or not isinstance(input_sha256, str)
        or re.fullmatch("[a-f0-9]{64}", input_sha256) is None
        or not isinstance(assessment_sha256, str)
        or re.fullmatch("[a-f0-9]{64}", assessment_sha256) is None
    ):
        raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
    assessment = assessment_for(packet)
    if (
        packet.version != expected_version
        or packet.input_sha256 != input_sha256
        or assessment["assessment_sha256"] != assessment_sha256
    ):
        raise ClinicalPolicyError("CLINICAL_STALE_REVIEW")
    return assessment


def note(comment):
    if (
        not isinstance(comment, str)
        or not 10 <= len(comment.strip()) <= 2000
        or len(comment) > 2000
    ):
        raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)


def coordinator_review(packet, assessment):
    review = CoordinatorReview.objects.filter(packet=packet).first()
    if review and (
        review.assessment_sha256 != assessment["assessment_sha256"]
        or packet.version
        != review.expected_version + (2 if packet.state == ReferralPacket.State.COMPLETE else 1)
    ):
        raise ClinicalPolicyError("CLINICAL_REVIEW_CONTEXT_CHANGED")
    return review


@transaction.atomic
def create_snapshot(
    user,
    *,
    request_id,
    packet,
    evidence,
    parent_id=None,
    expected_version=None,
    input_sha256=None,
    assessment_sha256=None,
    comment="",
):
    member = membership_for(user, ClinicalMembership.Role.COORDINATOR)
    request_id = request_uuid(request_id)
    try:
        validate_packet(packet)
        validate_evidence(packet, evidence)
    except ClinicalContractError:
        raise ClinicalPolicyError("CLINICAL_INVALID_PACKET", 400) from None
    parent = locked(user, parent_id, "coordinator") if parent_id is not None else None
    if parent is not None:
        note(comment)
        # A correction cannot reassign a packet to another patient/referral or contract.
        if any(
            packet[key] != parent.payload[key]
            for key in ("schema_version", "classification", "patient")
        ) or (packet["referral"]["synthetic_id"] != parent.payload["referral"]["synthetic_id"]):
            raise ClinicalPolicyError("CLINICAL_IDENTITY_CHANGE", 400)
    fingerprint = input_digest(
        {
            "packet": packet,
            "evidence": evidence,
            "parent_id": str(parent_id) if parent else None,
            "expected_version": expected_version,
            "input_sha256": input_sha256,
            "assessment_sha256": assessment_sha256,
            "comment": comment,
        }
    )
    existing = ReferralPacket.objects.filter(
        organization=member.organization, submitted_by=user, import_request_id=request_id
    ).first()
    if existing:
        if not existing.traceable or existing.revision_request_sha256 != fingerprint:
            raise ClinicalPolicyError("CLINICAL_IDEMPOTENCY_CONFLICT")
        return existing, False
    if parent:
        require_current(parent)
        context(parent, expected_version, input_sha256, assessment_sha256)
        if packet == parent.payload and evidence == parent.evidence:
            raise ClinicalPolicyError("CLINICAL_UNCHANGED_REVISION", 400)
    # Initial import races resolve through the same database uniqueness as C1.
    row, created = ReferralPacket.objects.get_or_create(
        organization=member.organization,
        submitted_by=user,
        import_request_id=request_id,
        defaults={
            "payload": copy.deepcopy(packet),
            "input_sha256": input_digest(packet),
            "state": "needs_clarification",
            "traceable": True,
            "parent": parent,
            "revision": parent.revision + 1 if parent else 1,
            "evidence": copy.deepcopy(evidence),
            "revision_request_sha256": fingerprint,
            "correction_comment": comment,
        },
    )
    if not created:
        if not row.traceable or row.revision_request_sha256 != fingerprint:
            raise ClinicalPolicyError("CLINICAL_IDEMPOTENCY_CONFLICT")
        return row, False
    assessment = assessment_for(row)
    row.state = assessment["status"]
    row.save(update_fields=["state"])
    return row, True


@transaction.atomic
def review_sources(
    user, packet_id, *, request_id, expected_version, input_sha256, assessment_sha256, comment
):
    packet = locked(user, packet_id, "coordinator")
    require_current(packet)
    request_id = request_uuid(request_id)
    note(comment)
    fingerprint = input_digest(
        {
            "user": user.pk,
            "expected_version": expected_version,
            "input_sha256": input_sha256,
            "assessment_sha256": assessment_sha256,
            "comment": comment,
        }
    )
    assessment = assessment_for(packet)
    previous = coordinator_review(packet, assessment)
    if previous:
        if previous.request_id == request_id and previous.request_sha256 == fingerprint:
            return packet, False
        raise ClinicalPolicyError(
            "CLINICAL_IDEMPOTENCY_CONFLICT"
            if previous.request_id == request_id
            else "CLINICAL_ALREADY_REVIEWED"
        )
    assessment = context(packet, expected_version, input_sha256, assessment_sha256)
    if not assessment["administrative_ready"] or not assessment["traceability"]["source_ready"]:
        raise ClinicalPolicyError("CLINICAL_SOURCES_INCOMPLETE")
    if packet.state != ReferralPacket.State.READY:
        raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE")
    CoordinatorReview.objects.create(
        packet=packet,
        reviewer=user,
        request_id=request_id,
        request_sha256=fingerprint,
        assessment_sha256=assessment_sha256,
        expected_version=expected_version,
        comment=comment,
    )
    packet.version += 1
    packet.save(update_fields=["version"])
    return packet, True


@transaction.atomic
def export_packet(
    user, packet_id, *, request_id, expected_version, input_sha256, assessment_sha256
):
    packet = locked(user, packet_id, "clinician")
    require_current(packet)
    request_id = request_uuid(request_id)
    assessment = context(packet, expected_version, input_sha256, assessment_sha256)
    coordinator = coordinator_review(packet, assessment)
    clinician = review_for(packet, assessment)
    if coordinator is None or clinician is None:
        raise ClinicalPolicyError("CLINICAL_REVIEW_REQUIRED")
    body = {
        "schema_version": "synthetic-reviewed-referral-export-v1",
        "classification": "synthetic",
        "clinical_validity": "not_assessed",
        "authorization_scope": "snapshot_at_export_only",
        "packet_id": str(packet.pk),
        "revision": packet.revision,
        "version": packet.version,
        "input_sha256": packet.input_sha256,
        "packet": packet.payload,
        "sources": source_versions(packet),
        "assessment": assessment,
        "coordinator_review": {
            "review_id": str(coordinator.pk),
            "role": "coordinator",
            "comment": coordinator.comment,
            "assessment_sha256": coordinator.assessment_sha256,
        },
        "clinician_review": {
            "review_id": str(clinician.pk),
            "role": "clinician",
            "comment": clinician.comment,
            "input_sha256": clinician.input_sha256,
        },
    }
    fingerprint = input_digest(
        {
            "expected_version": expected_version,
            "input_sha256": input_sha256,
            "assessment_sha256": assessment_sha256,
        }
    )
    artifact, created = PacketExport.objects.get_or_create(
        packet=packet,
        requested_by=user,
        request_id=request_id,
        defaults={"request_sha256": fingerprint, "body": body, "body_sha256": input_digest(body)},
    )
    if artifact.request_sha256 != fingerprint:
        raise ClinicalPolicyError("CLINICAL_IDEMPOTENCY_CONFLICT")
    if artifact.body_sha256 != input_digest(artifact.body) or artifact.body != body:
        raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE")
    return artifact, created
