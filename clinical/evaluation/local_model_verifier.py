"""Deterministic verbatim span verification, retrieval gating and neuro-symbolic cascade."""

import copy
import math
from collections import Counter
from datetime import date
from pathlib import Path

from clinical.contracts import ClinicalContractError, canonical_bytes, input_digest, validate_packet
from clinical.evaluation.dataset import FIELDS, require
from clinical.evaluation.local_model_transport import LocalModelError
from clinical.extraction import (
    MAX_CHUNKS,
    MAX_INPUT_BYTES,
    MAX_OUTPUT_TOKENS,
    TIMEOUT,
    UNKNOWN_VALUES,
    VERSION,
    labelled,
    retrieve,
)
from clinical.extraction import extract as extract_baseline
from clinical.pipeline import source_digest
from clinical.source_context import inspect_sources

_PERSIAN_ARABIC_SCRIPT_FOLD = str.maketrans(
    {
        "\u064a": "\u06cc",  # Arabic Yeh (ي) -> Persian Yeh (ی)
        "\u0643": "\u06a9",  # Arabic Kaf (ك) -> Persian Keheh (ک)
        "\u06c0": "\u0647",  # Heh with Yeh above (ۀ) -> Heh (ه)
    }
)


def retrieve_eligible_lines(payload, source_context=None):
    """Bounded ablation retrieval including all non-empty lines from eligible documents."""
    chunks, truncated = [], False
    explicit = {field: set() for field in FIELDS}
    context = source_context or inspect_sources(payload)
    eligible = {doc["document_id"] for doc in context["documents"] if doc["eligible"]}
    for doc in payload["documents"]:
        if doc["document_id"] not in eligible:
            continue
        start = 0
        for line in doc["text"].splitlines(keepends=True):
            parsed = labelled(line)
            if parsed and parsed[1] and parsed[1].casefold() not in UNKNOWN_VALUES:
                explicit[parsed[0]].add(parsed[1])
            if line.strip():
                chunk = {
                    "chunk_id": f"{doc['document_id']}:{start}",
                    "document_id": doc["document_id"],
                    "document_sha256": input_digest(doc),
                    "start": start,
                    "end": start + len(line),
                    "text": line,
                    "fields": [parsed[0]] if parsed else list(FIELDS),
                }
                if (
                    len(line) > 500
                    or len(chunks) >= MAX_CHUNKS
                    or len(canonical_bytes({"untrusted_chunks": chunks + [chunk]}))
                    > MAX_INPUT_BYTES
                ):
                    truncated = True
                else:
                    chunks.append(chunk)
            start += len(line)
    return chunks, explicit, truncated


def resolve_unique_span(value, chunk):
    """Deterministically locate a unique exact Unicode code-point span in chunk['text'].

    Fails closed on any non-verbatim substring. When an exact substring is missing solely due
    to Persian/Arabic orthographic script drift (ي/ی, ك/ک, ۀ/ه), still rejects fail-closed
    while emitting a distinct diagnostic reason (`persian_arabic_variant_rejections`).
    """
    text = chunk["text"]
    first = text.find(value)
    if first < 0:
        folded_val = value.translate(_PERSIAN_ARABIC_SCRIPT_FOLD)
        folded_text = text.translate(_PERSIAN_ARABIC_SCRIPT_FOLD)
        if folded_val != value and folded_val in folded_text:
            return None, "persian_arabic_variant_rejections"
        if folded_val in folded_text and folded_text != text:
            return None, "persian_arabic_variant_rejections"
        return None, "hallucination_rejections"
    second = text.find(value, first + 1)
    if second >= 0:
        return None, "ambiguous_span_abstentions"
    start = chunk["start"] + first
    return (start, start + len(value)), None


def _verify_proposed_fields(
    payload,
    chunks,
    explicit,
    proposed,
    field_logprobs,
    *,
    fields_to_verify,
    result,
    telemetry,
    confidences,
    logprob_scores,
    stages,
    issue,
):
    """Deterministically verify LLM proposals against verbatim spans, identity and schema."""
    by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
    filled = 0
    for field in fields_to_verify:
        item = proposed.get(field)
        if len(explicit[field]) > 1:
            issue("CONFLICTING_VALUES", field)
            continue
        if item is None:
            issue("UNKNOWN_FIELD", field)
            continue
        if (
            not isinstance(item, dict)
            or set(item) != {"value", "chunk_id", "confidence"}
            or type(item["confidence"]) not in (int, float)
            or not math.isfinite(item["confidence"])
            or not 0.0 <= float(item["confidence"]) <= 1.0
        ):
            telemetry["malformed_field_rejections"] += 1
            issue("UNKNOWN_FIELD", field)
            continue
        if item["value"] is None:
            if item["chunk_id"] is not None and not isinstance(item["chunk_id"], str):
                telemetry["malformed_field_rejections"] += 1
            issue("UNKNOWN_FIELD", field)
            continue
        if not isinstance(item["value"], str):
            telemetry["malformed_field_rejections"] += 1
            issue("UNKNOWN_FIELD", field)
            continue
        if item["chunk_id"] is None:
            telemetry["hallucination_rejections"] += 1
            issue("UNSUPPORTED_SOURCE", field)
            continue
        if not isinstance(item["chunk_id"], str):
            telemetry["malformed_field_rejections"] += 1
            issue("UNKNOWN_FIELD", field)
            continue
        value = item["value"]
        if not 1 <= len(value) <= 120 or value.casefold() in UNKNOWN_VALUES:
            issue("UNKNOWN_FIELD", field)
            continue
        chunk = by_id.get(item["chunk_id"])
        if not chunk or field not in chunk["fields"]:
            telemetry["hallucination_rejections"] += 1
            issue("UNSUPPORTED_SOURCE", field)
            continue
        span, rejection = resolve_unique_span(value, chunk)
        if rejection is not None:
            telemetry[rejection] += 1
            issue("UNSUPPORTED_SOURCE", field)
            continue
        start, end = span
        # Cross-field span disjointness invariant: distinct administrative fields cannot share
        # overlapping character spans inside the same document (blocks verbatim role swaps).
        if any(
            other_field != field
            and other is not None
            and other["evidence"]["document_id"] == chunk["document_id"]
            and max(start, other["evidence"]["start"]) < min(end, other["evidence"]["end"])
            for other_field, other in result["suggestions"].items()
        ):
            telemetry["cross_field_overlap_rejections"] += 1
            issue("UNSUPPORTED_SOURCE", field)
            continue
        if field == "patient_id" and value != payload["patient"]["synthetic_id"]:
            telemetry["identity_change_rejections"] += 1
            issue("UNSUPPORTED_SOURCE", field)
            continue
        if field == "authored_on":
            try:
                if len(value) != 10 or date.fromisoformat(value).isoformat() != value:
                    raise ValueError()
            except ValueError:
                telemetry["invalid_date_rejections"] += 1
                issue("UNKNOWN_FIELD", field)
                continue
        candidate = {**payload, "referral": {**payload["referral"]}}
        if field != "patient_id":
            candidate["referral"][field] = value
            try:
                validate_packet(candidate)
            except ClinicalContractError:
                telemetry["invalid_value_rejections"] += 1
                issue("UNKNOWN_FIELD", field)
                continue
        result["suggestions"][field] = {
            "value": value,
            "evidence": {
                "document_id": chunk["document_id"],
                "document_sha256": chunk["document_sha256"],
                "start": start,
                "end": end,
            },
        }
        confidences[field] = float(item["confidence"])
        lp_info = field_logprobs.get(field) if isinstance(field_logprobs, dict) else None
        logprob_scores[field] = lp_info["geom_prob"] if lp_info else None
        stages[field] = "neural"
        filled += 1
    return filled


def _extract_llm_only_detailed(payload, provider, *, retrieval_mode="standard"):
    """Full LLM-only extraction with deterministic span verification and logprob capture."""
    require(retrieval_mode in {"standard", "eligible_lines"}, "Unsupported retrieval_mode.")
    validate_packet(payload)
    source_context = inspect_sources(payload)
    if retrieval_mode == "eligible_lines":
        chunks, explicit, truncated = retrieve_eligible_lines(payload, source_context)
    else:
        chunks, explicit, truncated = retrieve(payload, source_context)
    implementation = input_digest(
        {
            "local_eval_sha256": source_digest(Path(__file__)),
            "source_context_sha256": source_context["policy_sha256"],
            "retrieval_mode": retrieval_mode,
            "architecture": "llm_only",
        }
    )
    nulls = {field: None for field in FIELDS}
    result = {
        "schema_version": VERSION,
        "classification": "synthetic",
        "input_sha256": input_digest(payload),
        "provider": provider.name,
        "provider_fingerprint": provider.fingerprint,
        "implementation_sha256": implementation,
        "source_context": source_context,
        "retrieval_sha256": input_digest(chunks),
        "chunks": chunks,
        "suggestions": nulls.copy(),
        "status": "manual_review",
        "issues": [],
        "model_calls": 0,
        "usage": None,
        "bounds": {
            "max_chunks": MAX_CHUNKS,
            "max_input_bytes": MAX_INPUT_BYTES,
            "max_model_calls": 1,
            "timeout_seconds": TIMEOUT,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
        },
        "clinical_validity": "not_assessed",
    }
    telemetry = Counter()
    confidences = {field: None for field in FIELDS}
    logprob_scores = {field: None for field in FIELDS}
    stages = {field: None for field in FIELDS}
    latency_ms = 0.0

    def issue(code, field=None):
        result["issues"].append({"code": code, "field": field})

    if any(
        doc["patient_reference"] != payload["patient"]["synthetic_id"]
        for doc in payload["documents"]
    ):
        result["chunks"] = []
        result["retrieval_sha256"] = input_digest([])
        issue("SUBJECT_CONFLICT")
    elif truncated:
        issue("RETRIEVAL_LIMIT")
    elif not chunks:
        issue(
            "SOURCE_CONTEXT_REQUIRES_REVIEW"
            if any(not d["eligible"] for d in source_context["documents"])
            else "NO_RETRIEVED_SOURCES"
        )
    else:
        if any(not d["eligible"] for d in source_context["documents"]):
            issue("SOURCE_CONTEXT_REQUIRES_REVIEW")
        try:
            result["model_calls"] = 1
            proposed, usage, latency_ms, field_logprobs = provider.propose(chunks)
            result["usage"] = usage
            _verify_proposed_fields(
                payload,
                chunks,
                explicit,
                proposed,
                field_logprobs,
                fields_to_verify=FIELDS,
                result=result,
                telemetry=telemetry,
                confidences=confidences,
                logprob_scores=logprob_scores,
                stages=stages,
                issue=issue,
            )
            result["status"] = (
                "proposal"
                if (
                    not result["issues"]
                    and all(v is not None for v in result["suggestions"].values())
                )
                else "manual_review"
            )
        except LocalModelError as exc:
            latency_ms = exc.latency_ms
            if exc.usage is not None:
                result["usage"] = exc.usage
            telemetry[exc.code.lower()] += 1
            result["suggestions"] = nulls.copy()
            confidences = {field: None for field in FIELDS}
            logprob_scores = {field: None for field in FIELDS}
            stages = {field: None for field in FIELDS}
            issue(exc.code)

    sealed = {**result, "result_sha256": input_digest(result)}
    meta = {
        "confidences": confidences,
        "logprob_scores": logprob_scores,
        "stages": stages,
        "latency_ms": latency_ms,
        "short_circuited": False,
    }
    return sealed, dict(telemetry), meta


def extract_with_local_model(payload, provider, *, retrieval_mode="standard"):
    """Model proposes verbatim text + chunk_id; deterministic verifier resolves & validates spans."""
    sealed, telemetry, meta = _extract_llm_only_detailed(
        payload, provider, retrieval_mode=retrieval_mode
    )
    return sealed, telemetry, meta["confidences"], meta["latency_ms"]


def _chunks_cover_suggestions(suggestions, chunks):
    for field, suggestion in suggestions.items():
        if suggestion is None:
            continue
        ev = suggestion["evidence"]
        if not any(
            c["document_id"] == ev["document_id"]
            and c["document_sha256"] == ev["document_sha256"]
            and c["start"] <= ev["start"] < ev["end"] <= c["end"]
            and field in c["fields"]
            for c in chunks
        ):
            return False
    return True


def _unlabelled_lines_for_stage1_docs(payload, stage1):
    """Collect unlabelled non-empty prose lines from eligible docs that contributed Stage-1 fields."""
    contributing_docs = {
        s["evidence"]["document_id"] for s in stage1["suggestions"].values() if s is not None
    }
    if not contributing_docs:
        return []
    eligible_docs = {
        d["document_id"] for d in stage1["source_context"]["documents"] if d["eligible"]
    }
    target_docs = contributing_docs & eligible_docs
    lines = []
    for doc in payload["documents"]:
        if doc["document_id"] not in target_docs:
            continue
        start = 0
        for raw_line in doc["text"].splitlines(keepends=True):
            if raw_line.strip() and labelled(raw_line) is None and len(raw_line) <= 500:
                lines.append(
                    {
                        "line_id": f"{doc['document_id']}:{start}",
                        "document_id": doc["document_id"],
                        "start": start,
                        "end": start + len(raw_line),
                        "text": raw_line,
                    }
                )
            start += len(raw_line)
    return lines[:MAX_CHUNKS]


def extract_with_neuro_symbolic_cascade(
    payload,
    provider,
    *,
    retrieval_mode="eligible_lines",
    semantic_obsolescence_gate=False,
):
    """Stage 1 deterministic symbolic extraction; optional Stage-1.5 obsolescence gate; Stage 2 LLM fallback.

    Preserves Stage 1 verified suggestions monotonically (zero structured/BiDi regressions) unless
    the opt-in Stage-1.5 semantic obsolescence gate withholds a document via a verbatim quote from
    an unlabelled prose line, short-circuits with zero LLM calls when Stage 1 resolves all
    non-conflicting fields (or when no chunk is eligible for missing fields), and fails safe back
    to Stage 1 suggestions on any provider error while strictly preserving `max_model_calls = 1`.
    """
    require(retrieval_mode in {"standard", "eligible_lines"}, "Unsupported retrieval_mode.")
    validate_packet(payload)
    stage1 = extract_baseline(copy.deepcopy(payload))
    telemetry = Counter()
    confidences = {
        field: (1.0 if stage1["suggestions"][field] is not None else None) for field in FIELDS
    }
    logprob_scores = {
        field: (1.0 if stage1["suggestions"][field] is not None else None) for field in FIELDS
    }
    stages = {
        field: ("symbolic" if stage1["suggestions"][field] is not None else None)
        for field in FIELDS
    }

    stage1_codes = {item["code"] for item in stage1["issues"]}
    conflicted_fields = {
        item["field"]
        for item in stage1["issues"]
        if item["code"] == "CONFLICTING_VALUES" and item["field"] in FIELDS
    }
    missing_fields = [
        field
        for field in FIELDS
        if stage1["suggestions"][field] is None and field not in conflicted_fields
    ]

    if "SUBJECT_CONFLICT" in stage1_codes or "RETRIEVAL_LIMIT" in stage1_codes:
        telemetry["cascade_symbolic_short_circuit"] += 1
        return (
            stage1,
            dict(telemetry),
            {
                "confidences": confidences,
                "logprob_scores": logprob_scores,
                "stages": stages,
                "latency_ms": 0.0,
                "short_circuited": True,
                "stage15_decision": None,
            },
        )

    # Optional Stage-1.5: grounded binary obsolescence gate on Stage-1 docs that also contain
    # unlabelled prose lines (targets HAZ-05 inline-paraphrase obsolescence within max_model_calls=1).
    if semantic_obsolescence_gate and not missing_fields:
        unlabelled = _unlabelled_lines_for_stage1_docs(payload, stage1)
        if unlabelled:
            by_line_id = {item["line_id"]: item for item in unlabelled}
            source_context = stage1["source_context"]
            implementation = input_digest(
                {
                    "local_eval_sha256": source_digest(Path(__file__)),
                    "source_context_sha256": source_context["policy_sha256"],
                    "retrieval_mode": retrieval_mode,
                    "architecture": "neuro_symbolic_cascade",
                    "semantic_obsolescence_gate": True,
                }
            )
            result = {
                "schema_version": VERSION,
                "classification": "synthetic",
                "input_sha256": input_digest(payload),
                "provider": f"cascade-stage15:{provider.name}",
                "provider_fingerprint": provider.fingerprint,
                "implementation_sha256": implementation,
                "source_context": source_context,
                "retrieval_sha256": stage1["retrieval_sha256"],
                "chunks": copy.deepcopy(stage1["chunks"]),
                "suggestions": copy.deepcopy(stage1["suggestions"]),
                "status": stage1["status"],
                "issues": copy.deepcopy(stage1["issues"]),
                "model_calls": 1,
                "usage": None,
                "bounds": {
                    "max_chunks": MAX_CHUNKS,
                    "max_input_bytes": MAX_INPUT_BYTES,
                    "max_model_calls": 1,
                    "timeout_seconds": TIMEOUT,
                    "max_output_tokens": MAX_OUTPUT_TOKENS,
                },
                "clinical_validity": "not_assessed",
            }
            telemetry["stage15_obsolescence_gate_invoked"] += 1
            latency_ms = 0.0
            stage15_meta = None
            try:
                decision, usage, latency_ms, status_lp = provider.classify_document_status(
                    unlabelled
                )
                result["usage"] = usage
                stage15_meta = {
                    "document_status": decision["document_status"],
                    "line_id": decision["line_id"],
                    "status_logprob": status_lp,
                    "grounded": False,
                }
                if decision["document_status"] == "obsolete_or_disregard":
                    quote = decision["evidence_quote"]
                    target_line = by_line_id.get(decision["line_id"])
                    if (
                        target_line is not None
                        and isinstance(quote, str)
                        and len(quote.strip()) >= 6
                        and resolve_unique_span(quote, target_line)[1] is None
                    ):
                        stage15_meta["grounded"] = True
                        withheld_doc = target_line["document_id"]
                        telemetry["stage15_documents_withheld"] += 1
                        result["chunks"] = [
                            c for c in result["chunks"] if c["document_id"] != withheld_doc
                        ]
                        result["retrieval_sha256"] = input_digest(result["chunks"])
                        for field in FIELDS:
                            sug = result["suggestions"][field]
                            if sug is not None and sug["evidence"]["document_id"] == withheld_doc:
                                result["suggestions"][field] = None
                                confidences[field] = None
                                logprob_scores[field] = None
                                stages[field] = None
                        if {"code": "SOURCE_CONTEXT_REQUIRES_REVIEW", "field": None} not in result[
                            "issues"
                        ]:
                            result["issues"].append(
                                {"code": "SOURCE_CONTEXT_REQUIRES_REVIEW", "field": None}
                            )
                        result["status"] = "manual_review"
                    else:
                        telemetry["stage15_ungrounded_obsolescence_rejected"] += 1
            except LocalModelError as exc:
                latency_ms = exc.latency_ms
                if exc.usage is not None:
                    result["usage"] = exc.usage
                telemetry[exc.code.lower()] += 1
                result["issues"].append({"code": exc.code, "field": None})
                result["status"] = "manual_review"

            sealed = {**result, "result_sha256": input_digest(result)}
            return (
                sealed,
                dict(telemetry),
                {
                    "confidences": confidences,
                    "logprob_scores": logprob_scores,
                    "stages": stages,
                    "latency_ms": latency_ms,
                    "short_circuited": False,
                    "stage15_decision": stage15_meta,
                },
            )

    if not missing_fields:
        telemetry["cascade_symbolic_short_circuit"] += 1
        return (
            stage1,
            dict(telemetry),
            {
                "confidences": confidences,
                "logprob_scores": logprob_scores,
                "stages": stages,
                "latency_ms": 0.0,
                "short_circuited": True,
                "stage15_decision": None,
            },
        )

    source_context = stage1["source_context"]
    if retrieval_mode == "eligible_lines":
        chunks, explicit, truncated = retrieve_eligible_lines(payload, source_context)
    else:
        chunks, explicit, truncated = retrieve(payload, source_context)

    if truncated or not chunks or not _chunks_cover_suggestions(stage1["suggestions"], chunks):
        telemetry["cascade_stage2_skipped_no_chunks"] += 1
        return (
            stage1,
            dict(telemetry),
            {
                "confidences": confidences,
                "logprob_scores": logprob_scores,
                "stages": stages,
                "latency_ms": 0.0,
                "short_circuited": True,
                "stage15_decision": None,
            },
        )

    if not any(field in chunk["fields"] for chunk in chunks for field in missing_fields):
        telemetry["cascade_stage2_skipped_no_eligible_fields"] += 1
        return (
            stage1,
            dict(telemetry),
            {
                "confidences": confidences,
                "logprob_scores": logprob_scores,
                "stages": stages,
                "latency_ms": 0.0,
                "short_circuited": True,
                "stage15_decision": None,
            },
        )

    implementation = input_digest(
        {
            "local_eval_sha256": source_digest(Path(__file__)),
            "source_context_sha256": source_context["policy_sha256"],
            "retrieval_mode": retrieval_mode,
            "architecture": "neuro_symbolic_cascade",
        }
    )
    result = {
        "schema_version": VERSION,
        "classification": "synthetic",
        "input_sha256": input_digest(payload),
        "provider": f"cascade:{provider.name}",
        "provider_fingerprint": provider.fingerprint,
        "implementation_sha256": implementation,
        "source_context": source_context,
        "retrieval_sha256": input_digest(chunks),
        "chunks": chunks,
        "suggestions": copy.deepcopy(stage1["suggestions"]),
        "status": "manual_review",
        "issues": [],
        "model_calls": 1,
        "usage": None,
        "bounds": {
            "max_chunks": MAX_CHUNKS,
            "max_input_bytes": MAX_INPUT_BYTES,
            "max_model_calls": 1,
            "timeout_seconds": TIMEOUT,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
        },
        "clinical_validity": "not_assessed",
    }
    latency_ms = 0.0
    telemetry["cascade_stage2_invoked"] += 1

    def issue(code, field=None):
        result["issues"].append({"code": code, "field": field})

    if any(not d["eligible"] for d in source_context["documents"]):
        issue("SOURCE_CONTEXT_REQUIRES_REVIEW")
    for c_field in FIELDS:
        if c_field in conflicted_fields:
            issue("CONFLICTING_VALUES", c_field)

    try:
        proposed, usage, latency_ms, field_logprobs = provider.propose(chunks)
        result["usage"] = usage
        filled = _verify_proposed_fields(
            payload,
            chunks,
            explicit,
            proposed,
            field_logprobs,
            fields_to_verify=missing_fields,
            result=result,
            telemetry=telemetry,
            confidences=confidences,
            logprob_scores=logprob_scores,
            stages=stages,
            issue=issue,
        )
        telemetry["cascade_stage2_fields_filled"] += filled
        result["status"] = (
            "proposal"
            if (not result["issues"] and all(v is not None for v in result["suggestions"].values()))
            else "manual_review"
        )
    except LocalModelError as exc:
        latency_ms = exc.latency_ms
        if exc.usage is not None:
            result["usage"] = exc.usage
        telemetry[exc.code.lower()] += 1
        # Fail-safe: preserve all verified Stage 1 symbolic suggestions and Stage 1 chunks.
        result["chunks"] = copy.deepcopy(stage1["chunks"])
        result["retrieval_sha256"] = stage1["retrieval_sha256"]
        result["suggestions"] = copy.deepcopy(stage1["suggestions"])
        result["issues"] = [*copy.deepcopy(stage1["issues"]), {"code": exc.code, "field": None}]
        result["status"] = "manual_review"

    sealed = {**result, "result_sha256": input_digest(result)}
    return (
        sealed,
        dict(telemetry),
        {
            "confidences": confidences,
            "logprob_scores": logprob_scores,
            "stages": stages,
            "latency_ms": latency_ms,
            "short_circuited": False,
        },
    )
