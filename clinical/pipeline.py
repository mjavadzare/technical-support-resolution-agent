"""Deterministic text-manifest ingestion metadata, not medical interpretation."""

import hashlib
from pathlib import Path

from clinical.contracts import SCHEMA_PATH, input_digest
from clinical.policy import assess_packet

PIPELINE_VERSION = "synthetic-referral-ingest-v1"


def source_digest(path):
    return hashlib.sha256(path.read_text("utf-8").encode("utf-8")).hexdigest()


def inspect_packet(payload):
    assessment = assess_packet(payload)
    codes = [issue["code"] for issue in assessment["issues"]]
    core = {
        **assessment,
        "sources": [
            {
                "document_id": document["document_id"],
                "modality": "clinical_text",
                "language": document["language"],
                "text_sha256": hashlib.sha256(document["text"].encode("utf-8")).hexdigest(),
                "utf8_bytes": len(document["text"].encode("utf-8")),
                "pointer": f"/documents/{index}/text",
            }
            for index, document in enumerate(payload["documents"])
        ],
        "data_quality": {
            "blocking_issues": len(codes),
            "missing_administrative_fields": sum(
                code in {"MISSING_REFERRER", "MISSING_RECEIVING_SERVICE", "MISSING_AUTHORED_DATE"}
                for code in codes
            ),
            "unknown_document_subjects": codes.count("MISSING_DOCUMENT_SUBJECT"),
            "mismatched_document_subjects": codes.count("DOCUMENT_SUBJECT_MISMATCH"),
            "missing_referenced_documents": codes.count("MISSING_REFERENCED_DOCUMENT"),
            "unreferenced_documents": codes.count("UNREFERENCED_DOCUMENT"),
        },
        "provenance": {
            "pipeline_version": PIPELINE_VERSION,
            "input_sha256": input_digest(payload),
            "schema_sha256": source_digest(SCHEMA_PATH),
            "checklist_sha256": source_digest(Path(__file__).with_name("policy.py")),
            "pipeline_sha256": source_digest(Path(__file__)),
        },
    }
    return {**core, "assessment_sha256": input_digest(core)}
