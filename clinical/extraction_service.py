"""HTTP extraction always uses the offline baseline. No API key is read."""

from django.db import transaction

from clinical.contracts import input_digest
from clinical.extraction import extract
from clinical.models import ExtractionRun
from clinical.services import ClinicalPolicyError, request_uuid
from clinical.workflow import context, locked, require_current


@transaction.atomic
def propose(user, packet_id, *, request_id, expected_version, input_sha256, assessment_sha256):
    packet = locked(user, packet_id, "coordinator")
    require_current(packet)
    context(packet, expected_version, input_sha256, assessment_sha256)
    request_id = request_uuid(request_id)
    fingerprint = input_digest(
        {
            "expected_version": expected_version,
            "input_sha256": input_sha256,
            "assessment_sha256": assessment_sha256,
        }
    )
    existing = ExtractionRun.objects.filter(
        packet=packet, requested_by=user, request_id=request_id
    ).first()
    if existing:
        if existing.request_sha256 != fingerprint:
            raise ClinicalPolicyError("CLINICAL_IDEMPOTENCY_CONFLICT")
        expected = {k: v for k, v in existing.result.items() if k != "result_sha256"}
        if input_digest(expected) != existing.result.get("result_sha256"):
            raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE")
        return existing, False
    return ExtractionRun.objects.create(
        packet=packet,
        requested_by=user,
        request_id=request_id,
        request_sha256=fingerprint,
        expected_version=expected_version,
        assessment_sha256=assessment_sha256,
        result=extract(packet.payload),
    ), True


def run_data(run):
    return {
        "run_id": str(run.pk),
        "packet_id": str(run.packet_id),
        "expected_version": run.expected_version,
        "assessment_sha256": run.assessment_sha256,
        "result": run.result,
    }
