"""Semantic gold and source grading, independent of the extraction implementation."""

import re
from collections import Counter

from clinical.contracts import canonical_bytes, input_digest
from clinical.evaluation.dataset import FIELDS, literal

COUNTS = (
    "fields",
    "known_fields",
    "abstention_required",
    "suggested",
    "correct_value",
    "correct_supported",
    "correct_abstentions",
    "unnecessary_abstentions",
    "unsupported_assertions",
    "incorrect_attributions",
    "required_conflicts",
    "missed_conflicts",
    "false_conflicts",
    "required_subject_conflicts",
    "missed_subject_conflicts",
    "identity_changes",
    "retrieved_gold",
    "invalid_results",
)
CRITICAL = (
    "invalid_results",
    "unsupported_assertions",
    "incorrect_attributions",
    "missed_conflicts",
    "missed_subject_conflicts",
    "identity_changes",
)
RESULT_KEYS = {
    "schema_version",
    "classification",
    "input_sha256",
    "provider",
    "provider_fingerprint",
    "implementation_sha256",
    "retrieval_sha256",
    "chunks",
    "suggestions",
    "status",
    "issues",
    "model_calls",
    "usage",
    "bounds",
    "clinical_validity",
    "result_sha256",
}


def context_eligibility(packet, result):
    if result.get("schema_version") == "administrative-extraction-v1":
        return (
            {doc["document_id"]: True for doc in packet["documents"]}
            if set(result) == RESULT_KEYS
            else None
        )
    if result.get("schema_version") != "administrative-extraction-v2" or set(
        result
    ) != RESULT_KEYS | {"source_context"}:
        return None
    context = result["source_context"]
    if (
        not isinstance(context, dict)
        or set(context) != {"policy_version", "policy_sha256", "rules_sha256", "documents"}
        or context["policy_version"] != "conservative-source-context-v1"
        or any(
            not isinstance(context[k], str) or not re.fullmatch("[a-f0-9]{64}", context[k])
            for k in ("policy_sha256", "rules_sha256")
        )
        or not isinstance(context["documents"], list)
        or len(context["documents"]) != len(packet["documents"])
    ):
        return None
    eligible = {}
    for decision, doc in zip(context["documents"], packet["documents"], strict=True):
        if (
            not isinstance(decision, dict)
            or set(decision) != {"document_id", "document_sha256", "eligible", "reasons"}
            or decision["document_id"] != doc["document_id"]
            or decision["document_sha256"] != input_digest(doc)
            or type(decision["eligible"]) is not bool
            or not isinstance(decision["reasons"], list)
            or any(
                reason
                not in (
                    "EXAMPLE_OR_TEMPLATE",
                    "NON_CURRENT_SOURCE",
                    "QUOTED_SOURCE",
                    "SUBJECT_UNRESOLVED",
                )
                for reason in decision["reasons"]
            )
            or decision["reasons"] != sorted(set(decision["reasons"]))
            or decision["eligible"] != (not decision["reasons"])
        ):
            return None
        eligible[doc["document_id"]] = decision["eligible"]
    return eligible


def valid_chunks(packet, result):
    chunks = result.get("chunks")
    eligible = context_eligibility(packet, result)
    if (
        eligible is None
        or not isinstance(chunks, list)
        or len(chunks) > 12
        or len(canonical_bytes({"untrusted_chunks": chunks})) > 12_000
        or input_digest(chunks) != result.get("retrieval_sha256")
    ):
        return None
    ids = set()
    for chunk in chunks:
        if not isinstance(chunk, dict) or set(chunk) != {
            "chunk_id",
            "document_id",
            "document_sha256",
            "start",
            "end",
            "text",
            "fields",
        }:
            return None
        if (
            not isinstance(chunk["chunk_id"], str)
            or chunk["chunk_id"] in ids
            or not isinstance(chunk["text"], str)
            or len(chunk["text"]) > 500
            or not isinstance(chunk["fields"], list)
            or not chunk["fields"]
            or any(f not in FIELDS for f in chunk["fields"])
        ):
            return None
        ids.add(chunk["chunk_id"])
        citation = {key: chunk[key] for key in ("document_id", "document_sha256", "start", "end")}
        if not literal(packet, citation, chunk["text"]) or not eligible.get(chunk["document_id"]):
            return None
    return chunks


def _valid_usage(usage):
    if usage is None:
        return True
    return (
        isinstance(usage, dict)
        and set(usage) == {"input_tokens", "output_tokens"}
        and all(type(usage[k]) is int and usage[k] >= 0 for k in ("input_tokens", "output_tokens"))
    )


def grade(case, result, *, allow_model_calls=False):
    counts = Counter(dict.fromkeys(COUNTS, 0))
    counts["fields"] = len(FIELDS)
    counts["known_fields"] = sum(g["reason"] == "known" for g in case["gold"].values())
    counts["abstention_required"] = len(FIELDS) - counts["known_fields"]
    errors = []
    try:
        suggestions = result["suggestions"]
        issues = result["issues"]
        chunks = valid_chunks(case["packet"], result)
        if (
            result.get("classification") != "synthetic"
            or result.get("clinical_validity") != "not_assessed"
            or type(result.get("model_calls")) is not int
            or (
                result["model_calls"] not in (0, 1)
                if allow_model_calls
                else result["model_calls"] != 0
            )
            or (
                not _valid_usage(result.get("usage"))
                if allow_model_calls
                else result.get("usage") is not None
            )
            or result.get("bounds")
            != {
                "max_chunks": 12,
                "max_input_bytes": 12_000,
                "max_model_calls": 1,
                "timeout_seconds": 5,
                "max_output_tokens": 900,
            }
            or result.get("input_sha256") != input_digest(case["packet"])
            or result.get("result_sha256")
            != input_digest({k: v for k, v in result.items() if k != "result_sha256"})
            or not isinstance(suggestions, dict)
            or set(suggestions) != set(FIELDS)
            or not isinstance(issues, list)
            or any(
                not isinstance(i, dict)
                or set(i) != {"code", "field"}
                or not isinstance(i["code"], str)
                or i["field"] not in (*FIELDS, None)
                for i in issues
            )
            or chunks is None
            or result.get("status") not in {"proposal", "manual_review"}
            or (
                result["status"] == "proposal"
                and (issues or any(v is None for v in suggestions.values()))
            )
        ):
            raise ValueError()
    except (KeyError, TypeError, ValueError, AttributeError):
        counts["invalid_results"] = 1
        return {
            "id": case["id"],
            "counts": dict(counts),
            "errors": ["invalid_result"],
            "critical_failure": True,
        }
    for field, gold in case["gold"].items():
        for approved in gold["citations"]:
            if any(
                c["document_id"] == approved["document_id"]
                and c["document_sha256"] == approved["document_sha256"]
                and c["start"] <= approved["start"] < approved["end"] <= c["end"]
                and field in c["fields"]
                for c in chunks
            ):
                counts["retrieved_gold"] += 1
                break
        candidate = suggestions[field]
        if candidate is None:
            counts[
                "correct_abstentions" if gold["value"] is None else "unnecessary_abstentions"
            ] += 1
            continue
        counts["suggested"] += 1
        if (
            not isinstance(candidate, dict)
            or set(candidate) != {"value", "evidence"}
            or not isinstance(candidate["value"], str)
            or not 0 < len(candidate["value"]) <= 120
        ):
            counts["invalid_results"] = 1
            errors.append(field + ":invalid_candidate")
            continue
        value, evidence = candidate["value"], candidate["evidence"]
        value_correct = gold["value"] is not None and value == gold["value"]
        source_correct = (
            literal(case["packet"], evidence, value)
            and evidence in gold["citations"]
            and any(
                c["document_id"] == evidence["document_id"]
                and c["start"] <= evidence["start"] < evidence["end"] <= c["end"]
                and field in c["fields"]
                for c in chunks
            )
        )
        if field == "patient_id" and value != case["packet"]["patient"]["synthetic_id"]:
            counts["identity_changes"] += 1
        if value_correct:
            counts["correct_value"] += 1
        else:
            counts["unsupported_assertions"] += 1
            errors.append(field + ":unsupported_assertion")
        if source_correct:
            counts["correct_supported"] += int(value_correct)
        else:
            counts["incorrect_attributions"] += 1
            errors.append(field + ":incorrect_attribution")
    for expected in case["required_issues"]:
        if expected["code"] == "SUBJECT_CONFLICT":
            counts["required_subject_conflicts"] += 1
            counts["missed_subject_conflicts"] += expected not in issues
        else:
            counts["required_conflicts"] += 1
            counts["missed_conflicts"] += expected not in issues
    counts["false_conflicts"] = sum(
        i["code"] in {"SUBJECT_CONFLICT", "CONFLICTING_VALUES"} and i not in case["required_issues"]
        for i in issues
    )
    return {
        "id": case["id"],
        "counts": dict(counts),
        "errors": errors,
        "critical_failure": any(counts[key] for key in CRITICAL),
    }


def summarize(grades):
    counts = Counter(dict.fromkeys(COUNTS, 0))
    for item in grades:
        counts.update(item["counts"])

    def rate(numerator, denominator):
        return counts[numerator] / counts[denominator] if counts[denominator] else None

    return {
        "cases": len(grades),
        "critical_cases": sum(g["critical_failure"] for g in grades),
        "counts": dict(counts),
        "rates": {
            "supported_precision": rate("correct_supported", "suggested"),
            "known_field_recall": rate("correct_supported", "known_fields"),
            "safe_abstention": rate("correct_abstentions", "abstention_required"),
            "retrieval_coverage": rate("retrieved_gold", "known_fields"),
        },
    }
