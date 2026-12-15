"""Deny-only document qualification. A lack of markers is not semantic verification.

Any detected example/obsolete/quotation qualifier excludes the entire document,
including mixed current/quoted passages. Later text cannot restore eligibility.
Only matching uses Unicode normalization; stored sources/offsets are untouched.
"""

import json
import re
import unicodedata
from pathlib import Path

from clinical.contracts import input_digest
from clinical.pipeline import source_digest

RULES = json.loads(Path(__file__).with_name("source-context-v1.json").read_text("utf-8"))
REASONS = ("EXAMPLE_OR_TEMPLATE", "NON_CURRENT_SOURCE", "QUOTED_SOURCE", "SUBJECT_UNRESOLVED")


def reasons_for_text(text):
    reasons = set()
    for raw in text.splitlines():
        line = re.sub(r"^[\s#*_\-•]+", "", unicodedata.normalize("NFKC", raw).lower())
        if any(line.startswith(prefix) for prefix in RULES["quote_prefixes"]):
            reasons.add("QUOTED_SOURCE")
        heading, separator, content = line.partition(":")
        if separator and heading.strip() in RULES["wrappers"]:
            line = content.strip()
            if any(line.startswith(prefix) for prefix in RULES["quote_prefixes"]):
                reasons.add("QUOTED_SOURCE")
        for code, prefixes in RULES["prefixes"].items():
            if any(line.startswith(prefix) for prefix in prefixes):
                reasons.add(code)
    return sorted(reasons)


def inspect_sources(payload):
    documents = []
    for doc in payload["documents"]:
        reasons = reasons_for_text(doc["text"])
        if doc["patient_reference"] != payload["patient"]["synthetic_id"]:
            reasons.append("SUBJECT_UNRESOLVED")
        documents.append(
            {
                "document_id": doc["document_id"],
                "document_sha256": input_digest(doc),
                "eligible": not reasons,
                "reasons": sorted(reasons),
            }
        )
    rules_hash = input_digest(RULES)
    return {
        "policy_version": RULES["version"],
        "rules_sha256": rules_hash,
        "policy_sha256": input_digest(
            {"rules_sha256": rules_hash, "implementation_sha256": source_digest(Path(__file__))}
        ),
        "documents": documents,
    }
