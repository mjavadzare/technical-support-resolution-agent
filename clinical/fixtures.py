"""Authored, literal-source C2 examples. No inference or provider is involved."""

import json
from pathlib import Path

from clinical.contracts import input_digest
from clinical.evidence import field_values


def traceable_example(language="en", *, missing=False):
    cases = json.loads(
        Path(__file__).with_name("fixtures").joinpath("v1/packets.json").read_text("utf-8")
    )["cases"]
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
