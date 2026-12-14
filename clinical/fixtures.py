"""Authored, literal-source C2 examples. No inference or provider is involved."""

import json
from pathlib import Path

from clinical.contracts import input_digest
from clinical.evidence import field_values


def fixture_bundle():
    root = Path(__file__).with_name("fixtures")
    bundles = [
        json.loads((root / version / "packets.json").read_text("utf-8")) for version in ["v1", "v2"]
    ]
    return {
        "fixture_version": "clinical-administrative-multilingual-v2",
        "classification": "authored_synthetic_examples",
        "clinical_quality_evidence": False,
        "cases": [case for bundle in bundles for case in bundle["cases"]],
    }


def traceable_example(language="en", *, missing=False):
    cases = fixture_bundle()["cases"]
    packet = next(case["packet"] for case in cases if case["id"] == "complete-" + language)
    values = field_values(packet)
    # The source explicitly contains each exact administrative value, with no medical claims.
    packet["documents"][0]["text"] += "\n" + "\n".join(values.values())
    document = packet["documents"][0]
    evidence = {}
    for field, value in values.items():
        start = document["text"].index(value)
        evidence[field] = {
            "document_id": document["document_id"],
            "document_sha256": input_digest(document),
            "start": start,
            "end": start + len(value),
        }
    if missing:
        evidence["referrer"] = None
    return packet, evidence
