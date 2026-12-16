"""Evaluation-only loopback open-weight model harness CLI, mocked self-check and public facade.

Focused implementations live in:
- ``clinical.evaluation.local_model_transport``: loopback Ollama HTTP client, schemas and logprobs.
- ``clinical.evaluation.local_model_verifier``: retrieval gating, verbatim span verifier and cascade.
- ``clinical.evaluation.local_model_benchmark``: paired comparator, bootstrap, CRC and reporting.

The HTTP/browser clinical runtime never imports or instantiates this adapter.
Only loopback Ollama endpoints (127.0.0.1 / localhost / ::1) are accepted.
"""

import argparse
import json
import math
import re
import subprocess
from collections import defaultdict
from pathlib import Path

import httpx

from clinical.contracts import strict_json
from clinical.evaluation.challenge_v2 import build_challenge_suite
from clinical.evaluation.dataset import FIELDS, load_dataset, require
from clinical.evaluation.local_model_benchmark import (
    bootstrap_template_deltas,
    evaluate_paired_local_model,
    risk_coverage_curve,
    write_local_eval_report,
)
from clinical.evaluation.local_model_transport import (
    ARCHITECTURES,
    DEFAULT_ARCHITECTURE,
    DEFAULT_OLLAMA_URL,
    DEFAULT_SCHEMA_MODE,
    DEFAULT_TIMEOUT_SECONDS,
    FLAT_PROPOSAL_ITEM_SCHEMA,
    INSTRUCTIONS,
    INSTRUCTIONS_FLAT_V2,
    LOOPBACK_HOSTS,
    MAX_OLLAMA_RESPONSE_BYTES,
    OBSOLESCENCE_GATE_INSTRUCTIONS,
    OBSOLESCENCE_GATE_SCHEMA,
    OLLAMA_OUTPUT_SCHEMA,
    OLLAMA_OUTPUT_SCHEMA_FLAT_V2,
    PROPOSAL_ITEM_SCHEMA,
    REPORT_VERSION,
    RISK_THRESHOLDS,
    SCHEMA_MODES,
    TOP_LOGPROBS_K,
    LocalModelError,
    OllamaExtractionProvider,
    _extract_scalar_string_logprob,
    _json_string_span_at,
    extract_field_logprobs,
    validate_ollama_base_url,
)
from clinical.evaluation.local_model_verifier import (
    _chunks_cover_suggestions,
    _extract_llm_only_detailed,
    _unlabelled_lines_for_stage1_docs,
    _verify_proposed_fields,
    extract_with_local_model,
    extract_with_neuro_symbolic_cascade,
    resolve_unique_span,
    retrieve_eligible_lines,
)
from clinical.evaluation.runner import source_identity
from clinical.extraction import MAX_OUTPUT_TOKENS
from clinical.source_context import inspect_sources


def _synthetic_mock_logprobs(content, field_logprob_values):
    """Build byte-exact synthetic Ollama logprobs aligned to serialized JSON content."""
    encoded = content.encode("utf-8")
    # Partition stream into exact UTF-8 char tokens; mark value spans with field-specific logprobs.
    value_lps = []
    for field, lp in field_logprob_values.items():
        if lp is None:
            continue
        key_m = re.search(rb'"' + field.encode("ascii") + rb'"\s*:', encoded)
        if not key_m:
            continue
        val_m = re.search(rb'"value"\s*:\s*', encoded[key_m.end() :])
        if not val_m:
            continue
        span = _json_string_span_at(encoded, key_m.end() + val_m.end())
        if span is not None:
            value_lps.append((span[0] + 1, span[1] - 1, lp))

    entries = []
    offset = 0
    for ch in content:
        ch_bytes = ch.encode("utf-8")
        b_start, b_end = offset, offset + len(ch_bytes)
        offset = b_end
        lp = -0.02
        for vs, ve, v_lp in value_lps:
            if b_end > vs and b_start < ve:
                lp = v_lp
                break
        alt_lp = math.log(max(1e-6, 1.0 - math.exp(lp)))
        entries.append(
            {
                "token": ch,
                "bytes": list(ch_bytes),
                "logprob": lp,
                "top_logprobs": [
                    {"token": ch, "logprob": lp},
                    {"token": "?", "logprob": alt_lp},
                ],
            }
        )
    return entries


def run_mocked_verification(
    *,
    schema_mode=DEFAULT_SCHEMA_MODE,
    architecture="llm_only",
    semantic_obsolescence_gate=False,
):
    """Verify the entire Ollama adapter, cascade, Stage-1.5 gate, span verifier, logprobs & CRC offline."""
    require(schema_mode in SCHEMA_MODES, f"Unsupported schema_mode: {schema_mode}")
    require(architecture in ARCHITECTURES, f"Unsupported architecture: {architecture}")
    v2_bundle, _ = build_challenge_suite()
    cases = v2_bundle["cases"]

    # Deterministic mock simulates a local model that extracts narrative prose accurately,
    # abstains on paraphrased inline obsolescence, and emits one deliberate hallucination
    # to confirm the deterministic literal-span verifier blocks it cleanly.
    case_by_chunk = {}
    for case in cases:
        ctx = inspect_sources(case["packet"])
        chunks, _, _ = retrieve_eligible_lines(case["packet"], ctx)
        if chunks:
            case_by_chunk[chunks[0]["chunk_id"]] = case

    def empty_proposal():
        if schema_mode == "flat_v2":
            return {field: {"value": None, "chunk_id": None, "confidence": 0.0} for field in FIELDS}
        return {field: None for field in FIELDS}

    def _check(condition, message):
        if not condition:
            raise AssertionError(message)

    def mock_handler(request):
        req = strict_json(request.content)
        _check(req.get("logprobs") is True, "Mock request must enable logprobs.")
        user_payload = strict_json(req["messages"][1]["content"])
        if "unlabelled_lines" in user_payload:
            lines = user_payload["unlabelled_lines"]
            first_line = lines[0]
            case = case_by_chunk[first_line["line_id"]]
            if case["template_id"] == "inline-paraphrase-obsolete":
                decision = {
                    "document_status": "obsolete_or_disregard",
                    "line_id": first_line["line_id"],
                    "evidence_quote": first_line["text"].strip(),
                }
                lp_val = -0.04
            else:
                decision = {
                    "document_status": "active",
                    "line_id": None,
                    "evidence_quote": None,
                }
                lp_val = -0.02
            content_str = json.dumps(decision, ensure_ascii=False)
            # Byte-exact synthetic logprobs for status scalar.
            encoded = content_str.encode("utf-8")
            entries = []
            for ch in content_str:
                cb = ch.encode("utf-8")
                entries.append(
                    {
                        "token": ch,
                        "bytes": list(cb),
                        "logprob": lp_val,
                        "top_logprobs": [{"token": ch, "logprob": lp_val}],
                    }
                )
            _check(
                sum(len(e["bytes"]) for e in entries) == len(encoded),
                "Synthetic byte alignment mismatch.",
            )
            return httpx.Response(
                200,
                json={
                    "model": req["model"],
                    "message": {"role": "assistant", "content": content_str},
                    "logprobs": entries,
                    "prompt_eval_count": 75,
                    "eval_count": 24,
                },
            )

        chunks = user_payload["untrusted_chunks"]
        if schema_mode == "flat_v2":
            _check(
                all(set(ch) == {"chunk_id", "text"} for ch in chunks),
                "flat_v2 chunks must contain only chunk_id and text.",
            )
        case = case_by_chunk[chunks[0]["chunk_id"]]
        proposal = empty_proposal()
        field_lps = {}
        if case["template_id"] == "inline-paraphrase-obsolete":
            # Model detects inline paraphrase and safely abstains on all 4 fields.
            pass
        elif case["template_id"] == "narrative-multi-sentence":
            # Model extracts all 4 prose fields verbatim from chunk 0.
            cid = chunks[0]["chunk_id"]
            for idx, field in enumerate(FIELDS):
                proposal[field] = {
                    "value": case["gold"][field]["value"],
                    "chunk_id": cid,
                    "confidence": 0.9,
                }
                field_lps[field] = -0.05 - 0.03 * idx
            if case["language"] == "en":
                # Deliberate hallucination on 1 field to prove verifier blocks it cleanly.
                proposal["referrer"] = {
                    "value": "Hallucinated Nonexistent Clinic",
                    "chunk_id": cid,
                    "confidence": 0.8,
                }
                field_lps["referrer"] = -0.9
        else:
            cid_by_doc = defaultdict(list)
            for ch in chunks:
                doc_id = ch["chunk_id"].rsplit(":", 1)[0]
                cid_by_doc[doc_id].append(ch)
            for idx, field in enumerate(FIELDS):
                gold = case["gold"][field]
                if gold["value"] is None:
                    continue
                for ch in cid_by_doc[gold["citations"][0]["document_id"]]:
                    if gold["value"] in ch["text"]:
                        proposal[field] = {
                            "value": gold["value"],
                            "chunk_id": ch["chunk_id"],
                            "confidence": 0.95,
                        }
                        field_lps[field] = -0.03 - 0.02 * idx
                        break
        content_str = json.dumps(proposal, ensure_ascii=False)
        return httpx.Response(
            200,
            json={
                "model": req["model"],
                "message": {
                    "role": "assistant",
                    "content": content_str,
                },
                "logprobs": _synthetic_mock_logprobs(content_str, field_lps),
                "prompt_eval_count": 120,
                "eval_count": 48,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(mock_handler)) as http_client:
        provider = OllamaExtractionProvider(
            model="mock-open-weight-check",
            base_url=DEFAULT_OLLAMA_URL,
            client=http_client,
            schema_mode=schema_mode,
        )
        suite_result = evaluate_paired_local_model(
            cases,
            provider,
            retrieval_mode="eligible_lines",
            architecture=architecture,
            semantic_obsolescence_gate=semantic_obsolescence_gate,
            suite_name="challenge_v2",
            evaluation_mode="mocked_verification",
        )

    _check(suite_result["baseline"]["critical_cases"] == 6, "Expected 6 baseline critical cases.")
    _check(
        suite_result["paired_comparison"]["gained_supported_fields"] == 23,
        "Expected 23 gained supported fields.",
    )
    _check(
        suite_result["paired_comparison"]["lost_supported_fields"] == 0,
        "Expected 0 lost supported fields.",
    )
    _check(
        suite_result["verifier_telemetry"].get("hallucination_rejections") == 1,
        "Expected 1 blocked hallucination.",
    )
    _check(suite_result["cluster_bootstrap"] is not None, "Expected cluster bootstrap output.")
    _check(
        suite_result["exact_cluster_permutation"]["template_clusters"] == 6,
        "Expected 6 template clusters.",
    )
    _check(
        suite_result["exact_cluster_permutation"]["recall_delta_test"]["exact"] is True,
        "Expected exact 2^G cluster randomization.",
    )
    _check(
        suite_result["calibration"]["neural_only_token_logprob"]["evaluated_proposals"] > 0,
        "Expected evaluated neural logprob proposals.",
    )
    _check(
        suite_result["calibration"]["neural_only_token_logprob"]["degenerate_constant_confidence"]
        is False,
        "Neural token_logprob must not be degenerate constant.",
    )
    _check(
        suite_result["conformal_risk_control"]["token_logprob"] is not None,
        "Expected Split CRC token_logprob output.",
    )
    if architecture == "llm_only":
        _check(suite_result["local_model"]["critical_cases"] == 0, "Expected 0 critical cases.")
        _check(
            suite_result["paired_comparison"]["resolved_critical_cases"] == 6,
            "Expected 6 resolved critical cases.",
        )
        _check(suite_result["cascade_stats"]["model_calls_total"] == 30, "Expected 30 model calls.")
    elif semantic_obsolescence_gate:
        _check(suite_result["local_model"]["critical_cases"] == 0, "Expected 0 critical cases.")
        _check(
            suite_result["paired_comparison"]["resolved_critical_cases"] == 6,
            "Expected 6 resolved critical cases.",
        )
        _check(
            suite_result["verifier_telemetry"].get("stage15_obsolescence_gate_invoked") == 12,
            "Expected 12 Stage-1.5 gate invocations.",
        )
        _check(
            suite_result["verifier_telemetry"].get("stage15_documents_withheld") == 6,
            "Expected 6 Stage-1.5 withheld documents.",
        )
        _check(suite_result["cascade_stats"]["model_calls_total"] == 18, "Expected 18 model calls.")
        _check(
            suite_result["cascade_stats"]["symbolic_short_circuits"] == 12,
            "Expected 12 symbolic short-circuits.",
        )
    else:
        _check(suite_result["local_model"]["critical_cases"] == 6, "Expected 6 critical cases.")
        _check(
            suite_result["paired_comparison"]["new_critical_cases"] == 0,
            "Expected 0 new critical cases.",
        )
        _check(suite_result["cascade_stats"]["model_calls_total"] == 6, "Expected 6 model calls.")
        _check(
            suite_result["cascade_stats"]["symbolic_short_circuits"] == 24,
            "Expected 24 symbolic short-circuits.",
        )
    return {
        "report_version": REPORT_VERSION,
        "evaluation_mode": "mocked_verification",
        "architecture": architecture,
        "semantic_obsolescence_gate": bool(
            semantic_obsolescence_gate and architecture == "neuro_symbolic_cascade"
        ),
        "schema_mode": schema_mode,
        "cases": suite_result["cases"],
        "model_calls_total": suite_result["cascade_stats"]["model_calls_total"],
        "symbolic_short_circuits": suite_result["cascade_stats"]["symbolic_short_circuits"],
        "baseline_critical_cases": suite_result["baseline"]["critical_cases"],
        "model_critical_cases": suite_result["local_model"]["critical_cases"],
        "gained_supported_fields": suite_result["paired_comparison"]["gained_supported_fields"],
        "lost_supported_fields": suite_result["paired_comparison"]["lost_supported_fields"],
        "hallucination_rejections_caught": suite_result["verifier_telemetry"][
            "hallucination_rejections"
        ],
        "neural_logprob_brier": suite_result["calibration"]["neural_only_token_logprob"][
            "brier_score"
        ],
        "runtime_provider_changed": False,
        "paid_api_calls": 0,
        "promotion_eligible": False,
    }


def plan(
    model,
    base_url=DEFAULT_OLLAMA_URL,
    retrieval_mode="eligible_lines",
    schema_mode=DEFAULT_SCHEMA_MODE,
    architecture=DEFAULT_ARCHITECTURE,
    semantic_obsolescence_gate=False,
):
    validate_ollama_base_url(base_url)
    require(schema_mode in SCHEMA_MODES, f"Unsupported schema_mode: {schema_mode}")
    require(architecture in ARCHITECTURES, f"Unsupported architecture: {architecture}")
    dataset = load_dataset()
    v2_bundle, v2_sha = build_challenge_suite()
    return {
        "report_version": REPORT_VERSION,
        "model": model,
        "base_url": validate_ollama_base_url(base_url),
        "architecture": architecture,
        "semantic_obsolescence_gate": bool(
            semantic_obsolescence_gate and architecture == "neuro_symbolic_cascade"
        ),
        "schema_mode": schema_mode,
        "retrieval_mode": retrieval_mode,
        "logprobs_enabled": True,
        "top_logprobs_k": TOP_LOGPROBS_K,
        "decoding_options": {"temperature": 0, "seed": 42, "num_predict": MAX_OUTPUT_TOKENS},
        "suites": {
            "v1": {"cases": len(dataset.bundle["cases"]), "sha256": dataset.sha256},
            "challenge_v2": {"cases": len(v2_bundle["cases"]), "sha256": v2_sha},
        },
        "runtime_provider_changed": False,
        "paid_api_calls": 0,
        "holdout": "not_created_or_consumed",
        "promotion_eligible": False,
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Offline loopback open-weight model evaluation against zero-model baseline; "
            "evaluation-only, never modifies HTTP runtime or paid providers."
        )
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--check-mock", action="store_true")
    mode.add_argument("--output", type=Path)
    parser.add_argument("--model", default="qwen2.5:1.5b")
    parser.add_argument("--base-url", default=DEFAULT_OLLAMA_URL)
    parser.add_argument("--suite", choices=("v1", "v2", "both"), default="both")
    parser.add_argument(
        "--retrieval-mode", choices=("standard", "eligible_lines"), default="eligible_lines"
    )
    parser.add_argument("--schema-mode", choices=SCHEMA_MODES, default=DEFAULT_SCHEMA_MODE)
    parser.add_argument("--architecture", choices=ARCHITECTURES, default=DEFAULT_ARCHITECTURE)
    parser.add_argument("--semantic-obsolescence-gate", action="store_true")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--allow-dirty", action="store_true")
    options = parser.parse_args()
    try:
        if options.plan:
            print(
                json.dumps(
                    plan(
                        options.model,
                        options.base_url,
                        options.retrieval_mode,
                        options.schema_mode,
                        options.architecture,
                        options.semantic_obsolescence_gate,
                    )
                )
            )
            return 0
        if options.check_mock:
            print(
                json.dumps(
                    run_mocked_verification(
                        schema_mode=options.schema_mode,
                        architecture=options.architecture,
                        semantic_obsolescence_gate=options.semantic_obsolescence_gate,
                    )
                )
            )
            return 0
        if options.output.exists():
            raise ValueError("Use a fresh directory; evaluation reports are never overwritten.")
        identity = source_identity(options.allow_dirty)
        provider = OllamaExtractionProvider(
            model=options.model,
            base_url=options.base_url,
            timeout=options.timeout,
            schema_mode=options.schema_mode,
        )
        suites = {}
        if options.suite in ("v1", "both"):
            dataset = load_dataset()
            suites["v1"] = evaluate_paired_local_model(
                dataset.select(("dev", "validation")),
                provider,
                retrieval_mode=options.retrieval_mode,
                architecture=options.architecture,
                semantic_obsolescence_gate=options.semantic_obsolescence_gate,
                suite_name="c4_v1",
                evaluation_mode="local_ollama_loopback",
            )
        if options.suite in ("v2", "both"):
            v2_bundle, _ = build_challenge_suite()
            suites["challenge_v2"] = evaluate_paired_local_model(
                v2_bundle["cases"],
                provider,
                retrieval_mode=options.retrieval_mode,
                architecture=options.architecture,
                semantic_obsolescence_gate=options.semantic_obsolescence_gate,
                suite_name="challenge_v2",
                evaluation_mode="local_ollama_loopback",
            )
        report = {
            "report_version": REPORT_VERSION,
            "classification": "authored_synthetic_local_model_evaluation",
            "evaluation_mode": "local_ollama_loopback",
            "model": provider.model,
            "architecture": options.architecture,
            "semantic_obsolescence_gate": bool(
                options.semantic_obsolescence_gate
                and options.architecture == "neuro_symbolic_cascade"
            ),
            "schema_mode": provider.schema_mode,
            "provider_fingerprint": provider.fingerprint,
            "base_url": provider.base_url,
            "retrieval_mode": options.retrieval_mode,
            "runtime_provider_changed": False,
            "paid_api_calls": 0,
            "holdout": "not_created_or_consumed",
            "promotion_eligible": False,
            "suites": suites,
            **identity,
        }
        write_local_eval_report(options.output, report)
        print(
            json.dumps(
                {
                    "output": str(options.output),
                    "model": provider.model,
                    "architecture": options.architecture,
                    "semantic_obsolescence_gate": report["semantic_obsolescence_gate"],
                    "schema_mode": provider.schema_mode,
                    "suites": {
                        k: {
                            "model_calls": v["cascade_stats"]["model_calls_total"],
                            "baseline_critical": v["baseline"]["critical_cases"],
                            "model_critical": v["local_model"]["critical_cases"],
                            "gained": v["paired_comparison"]["gained_supported_fields"],
                            "lost": v["paired_comparison"]["lost_supported_fields"],
                        }
                        for k, v in suites.items()
                    },
                    "runtime_provider_changed": False,
                    "paid_api_calls": 0,
                    "promotion_eligible": False,
                }
            )
        )
        return 0
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        parser.exit(
            2,
            "Invalid local model evaluation options, non-loopback URL, or output/source context.\n",
        )


__all__ = [
    "ARCHITECTURES",
    "DEFAULT_ARCHITECTURE",
    "DEFAULT_OLLAMA_URL",
    "DEFAULT_SCHEMA_MODE",
    "DEFAULT_TIMEOUT_SECONDS",
    "FLAT_PROPOSAL_ITEM_SCHEMA",
    "INSTRUCTIONS",
    "INSTRUCTIONS_FLAT_V2",
    "LOOPBACK_HOSTS",
    "MAX_OLLAMA_RESPONSE_BYTES",
    "OBSOLESCENCE_GATE_INSTRUCTIONS",
    "OBSOLESCENCE_GATE_SCHEMA",
    "OLLAMA_OUTPUT_SCHEMA",
    "OLLAMA_OUTPUT_SCHEMA_FLAT_V2",
    "PROPOSAL_ITEM_SCHEMA",
    "REPORT_VERSION",
    "RISK_THRESHOLDS",
    "SCHEMA_MODES",
    "TOP_LOGPROBS_K",
    "LocalModelError",
    "OllamaExtractionProvider",
    "_chunks_cover_suggestions",
    "_extract_llm_only_detailed",
    "_extract_scalar_string_logprob",
    "_json_string_span_at",
    "_synthetic_mock_logprobs",
    "_unlabelled_lines_for_stage1_docs",
    "_verify_proposed_fields",
    "bootstrap_template_deltas",
    "evaluate_paired_local_model",
    "extract_field_logprobs",
    "extract_with_local_model",
    "extract_with_neuro_symbolic_cascade",
    "main",
    "plan",
    "resolve_unique_span",
    "retrieve_eligible_lines",
    "risk_coverage_curve",
    "run_mocked_verification",
    "validate_ollama_base_url",
    "write_local_eval_report",
]


if __name__ == "__main__":
    raise SystemExit(main())
