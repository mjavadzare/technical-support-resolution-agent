"""Literal source attribution, not semantic extraction or clinical verification."""

from pathlib import Path

from clinical.contracts import ClinicalContractError, input_digest
from clinical.pipeline import source_digest

FIELDS = ("patient_id", "referrer", "receiving_service", "authored_on")
WORKFLOW_VERSION = "literal-referral-review-v1"


def field_values(payload):
    return {
        "patient_id": payload["patient"]["synthetic_id"],
        **{key: payload["referral"][key] for key in FIELDS[1:]},
    }


def validate_evidence(payload, evidence):
    if not isinstance(evidence, dict) or set(evidence) != set(FIELDS):
        raise ClinicalContractError("Invalid source map.")
    documents = {doc["document_id"]: doc for doc in payload["documents"]}
    values = field_values(payload)
    for field, citation in evidence.items():
        if citation is None:
            continue
        if not isinstance(citation, dict) or set(citation) != {
            "document_id",
            "document_sha256",
            "start",
            "end",
        }:
            raise ClinicalContractError("Invalid source citation.")
        document_id = citation["document_id"]
        if not isinstance(document_id, str) or document_id not in documents:
            raise ClinicalContractError("Unknown source.")
        document = documents[document_id]
        start, end = citation["start"], citation["end"]
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(document["text"])
            or citation["document_sha256"] != input_digest(document)
            or values[field] is None
            or document["text"][start:end] != values[field]
            or document["patient_reference"] != payload["patient"]["synthetic_id"]
        ):
            raise ClinicalContractError("Source does not resolve to this literal value.")
    return evidence


def trace_assessment(packet, base):
    validate_evidence(packet.payload, packet.evidence)
    missing = [field for field, citation in packet.evidence.items() if citation is None]
    core = {
        **{key: value for key, value in base.items() if key != "assessment_sha256"},
        "traceability": {
            "workflow_version": WORKFLOW_VERSION,
            "implementation_sha256": source_digest(Path(__file__)),
            "revision": packet.revision,
            "evidence": packet.evidence,
            "missing_sources": missing,
            "source_ready": not missing,
            "attribution": "literal_match_only",
        },
    }
    return {**core, "assessment_sha256": input_digest(core)}


def source_versions(packet):
    return [
        {
            "document_id": doc["document_id"],
            "version_id": str(packet.pk) + ":" + doc["document_id"],
            "packet_revision": packet.revision,
            "document_sha256": input_digest(doc),
            "pointer": "/documents/" + str(index),
            "metadata_origin": "submitted_synthetic_document",
        }
        for index, doc in enumerate(packet.payload["documents"])
    ]
