"""Paired local-model benchmark aggregation, risk-coverage, cluster bootstrap and reporting."""

import copy
import json
import random
import statistics
from collections import Counter, defaultdict

from clinical.evaluation.comparison import supported_fields
from clinical.evaluation.dataset import FIELDS, require
from clinical.evaluation.grader import grade, summarize
from clinical.evaluation.local_model_transport import (
    ARCHITECTURES,
    DEFAULT_ARCHITECTURE,
    DEFAULT_SCHEMA_MODE,
    RISK_THRESHOLDS,
)
from clinical.evaluation.local_model_verifier import (
    _extract_llm_only_detailed,
    extract_with_neuro_symbolic_cascade,
)
from clinical.evaluation.statistical_rigor import (
    calibration_metrics,
    conformal_risk_control,
    exact_cluster_permutation_test,
)
from clinical.extraction import extract as extract_baseline


def risk_coverage_curve(field_observations, thresholds=RISK_THRESHOLDS, *, score_key="confidence"):
    total_fields = len(field_observations)
    known_fields = sum(obs["is_known"] for obs in field_observations)
    curve = []
    for threshold in thresholds:
        accepted = [
            obs
            for obs in field_observations
            if obs["suggested"] and obs.get(score_key) is not None and obs[score_key] >= threshold
        ]
        supported = sum(obs["correct_supported"] for obs in accepted)
        coverage = len(accepted) / total_fields if total_fields else None
        precision = supported / len(accepted) if accepted else None
        risk = (1.0 - precision) if precision is not None else None
        recall = supported / known_fields if known_fields else None
        curve.append(
            {
                "confidence_threshold": threshold,
                "score_key": score_key,
                "accepted_proposals": len(accepted),
                "supported_proposals": supported,
                "coverage": coverage,
                "selective_precision": precision,
                "selective_risk": risk,
                "supported_recall": recall,
            }
        )
    return curve


def bootstrap_template_deltas(baseline_records, model_records, *, iterations=1000, seed=20261215):
    by_template = defaultdict(list)
    for base, cand in zip(baseline_records, model_records, strict=True):
        by_template[base["template_id"]].append((base, cand))
    templates = sorted(by_template)
    if len(templates) < 2:
        return None
    rng = random.Random(seed)  # noqa: S311  # deterministic statistical bootstrap PRNG
    recall_deltas = []
    critical_deltas = []
    for _ in range(iterations):
        sampled = [rng.choice(templates) for _ in range(len(templates))]
        b_sup = c_sup = known = b_crit = c_crit = cases = 0
        for tid in sampled:
            for b, c in by_template[tid]:
                cases += 1
                known += b["counts"]["known_fields"]
                b_sup += b["counts"]["correct_supported"]
                c_sup += c["counts"]["correct_supported"]
                b_crit += int(b["critical_failure"])
                c_crit += int(c["critical_failure"])
        if known:
            recall_deltas.append((c_sup - b_sup) / known)
        critical_deltas.append((c_crit - b_crit) / cases)
    recall_deltas.sort()
    critical_deltas.sort()

    def pct(values, q):
        if not values:
            return None
        idx = int(round((len(values) - 1) * q))
        return values[idx]

    return {
        "resampling_unit": "template_cluster",
        "template_clusters": len(templates),
        "iterations": iterations,
        "seed": seed,
        "interpretation": (
            "Descriptive cluster-bootstrap interval on authored synthetic templates only; "
            "not clinical population significance."
        ),
        "known_field_recall_delta_95": {
            "p2_5": pct(recall_deltas, 0.025),
            "median": pct(recall_deltas, 0.5),
            "p97_5": pct(recall_deltas, 0.975),
        },
        "critical_case_rate_delta_95": {
            "p2_5": pct(critical_deltas, 0.025),
            "median": pct(critical_deltas, 0.5),
            "p97_5": pct(critical_deltas, 0.975),
        },
    }


def evaluate_paired_local_model(
    cases,
    provider,
    *,
    retrieval_mode="standard",
    architecture=DEFAULT_ARCHITECTURE,
    semantic_obsolescence_gate=False,
    suite_name,
    evaluation_mode,
):
    require(architecture in ARCHITECTURES, f"Unsupported architecture: {architecture}")
    baseline_records, model_records = [], []
    verifier_telemetry = Counter()
    field_observations = []
    case_observations = []
    latencies = []
    total_in_tokens = 0
    total_out_tokens = 0
    token_samples = 0
    gained_fields = 0
    lost_fields = 0
    resolved_critical = 0
    new_critical = 0
    per_case_deltas = []

    for case in cases:
        base_result = extract_baseline(copy.deepcopy(case["packet"]))
        base_grade = {
            **grade(case, base_result),
            "language": case["language"],
            "template_id": case["template_id"],
            "family": case["family"],
        }
        if architecture == "neuro_symbolic_cascade":
            model_result, tel, meta = extract_with_neuro_symbolic_cascade(
                copy.deepcopy(case["packet"]),
                provider,
                retrieval_mode=retrieval_mode,
                semantic_obsolescence_gate=semantic_obsolescence_gate,
            )
        else:
            model_result, tel, meta = _extract_llm_only_detailed(
                copy.deepcopy(case["packet"]), provider, retrieval_mode=retrieval_mode
            )
        confs = meta["confidences"]
        lp_scores = meta["logprob_scores"]
        stages = meta["stages"]
        latency_ms = meta["latency_ms"]

        model_grade = {
            **grade(case, model_result, allow_model_calls=True),
            "language": case["language"],
            "template_id": case["template_id"],
            "family": case["family"],
        }
        baseline_records.append(base_grade)
        model_records.append(model_grade)
        verifier_telemetry.update(tel)
        if model_result["model_calls"] == 1:
            latencies.append(latency_ms)
        if model_result["usage"]:
            total_in_tokens += model_result["usage"]["input_tokens"]
            total_out_tokens += model_result["usage"]["output_tokens"]
            token_samples += 1

        base_sup = supported_fields(case, base_result, base_grade)
        model_sup = supported_fields(case, model_result, model_grade)
        gained = sorted(model_sup - base_sup)
        lost = sorted(base_sup - model_sup)
        gained_fields += len(gained)
        lost_fields += len(lost)
        if base_grade["critical_failure"] and not model_grade["critical_failure"]:
            resolved_critical += 1
        if model_grade["critical_failure"] and not base_grade["critical_failure"]:
            new_critical += 1

        this_case_obs = []
        for field in FIELDS:
            obs = {
                "case_id": case["id"],
                "field": field,
                "is_known": case["gold"][field]["reason"] == "known",
                "suggested": model_result["suggestions"][field] is not None,
                "correct_supported": field in model_sup,
                "confidence": confs[field],
                "logprob_score": lp_scores[field],
                "stage": stages[field],
            }
            field_observations.append(obs)
            this_case_obs.append(obs)
        case_observations.append((case["id"], case["template_id"], this_case_obs))
        per_case_deltas.append(
            {
                "id": case["id"],
                "template_id": case["template_id"],
                "language": case["language"],
                "model_calls": model_result["model_calls"],
                "baseline_critical": base_grade["critical_failure"],
                "model_critical": model_grade["critical_failure"],
                "gained_supported_fields": gained,
                "lost_supported_fields": lost,
                "stage15_decision": meta.get("stage15_decision"),
                "field_scores": {
                    field: {
                        "stage": stages[field],
                        "confidence": confs[field],
                        "logprob_score": lp_scores[field],
                    }
                    for field in FIELDS
                    if model_result["suggestions"][field] is not None
                },
            }
        )

    base_summary = summarize(baseline_records)
    model_summary = summarize(model_records)
    sorted_lat = sorted(latencies)
    p95_lat = sorted_lat[int(round((len(sorted_lat) - 1) * 0.95))] if sorted_lat else None
    neural_obs = [obs for obs in field_observations if obs.get("stage") == "neural"]

    return {
        "suite": suite_name,
        "architecture": architecture,
        "semantic_obsolescence_gate": bool(
            semantic_obsolescence_gate and architecture == "neuro_symbolic_cascade"
        ),
        "evaluation_mode": evaluation_mode,
        "retrieval_mode": retrieval_mode,
        "cases": len(cases),
        "template_clusters": len({c["template_id"] for c in cases}),
        "baseline": base_summary,
        "local_model": model_summary,
        "paired_comparison": {
            "resolved_critical_cases": resolved_critical,
            "new_critical_cases": new_critical,
            "gained_supported_fields": gained_fields,
            "lost_supported_fields": lost_fields,
            "net_supported_fields_delta": gained_fields - lost_fields,
        },
        "cascade_stats": {
            "total_cases": len(cases),
            "model_calls_total": len(latencies),
            "symbolic_short_circuits": verifier_telemetry.get("cascade_symbolic_short_circuit", 0),
            "stage2_skipped_no_chunks": verifier_telemetry.get(
                "cascade_stage2_skipped_no_chunks", 0
            ),
            "stage2_fields_filled": verifier_telemetry.get("cascade_stage2_fields_filled", 0),
        },
        "cluster_bootstrap": bootstrap_template_deltas(baseline_records, model_records),
        "exact_cluster_permutation": exact_cluster_permutation_test(
            baseline_records, model_records
        ),
        "calibration": {
            "verbalized": calibration_metrics(field_observations, score_key="confidence"),
            "token_logprob": calibration_metrics(field_observations, score_key="logprob_score"),
            "neural_only_verbalized": calibration_metrics(neural_obs, score_key="confidence"),
            "neural_only_token_logprob": calibration_metrics(neural_obs, score_key="logprob_score"),
        },
        "risk_coverage_curve": risk_coverage_curve(field_observations, score_key="confidence"),
        "risk_coverage_by_logprob": risk_coverage_curve(
            field_observations, score_key="logprob_score"
        ),
        "conformal_risk_control": {
            "verbalized": conformal_risk_control(case_observations, score_key="confidence"),
            "token_logprob": conformal_risk_control(case_observations, score_key="logprob_score"),
        },
        "verifier_telemetry": dict(sorted(verifier_telemetry.items())),
        "latency_ms": {
            "model_calls_measured": len(latencies),
            "median": statistics.median(latencies) if latencies else None,
            "p95": p95_lat,
            "max": max(latencies) if latencies else None,
        },
        "token_usage": {
            "measured_calls": token_samples,
            "input_tokens_total": total_in_tokens if token_samples else None,
            "output_tokens_total": total_out_tokens if token_samples else None,
        },
        "per_case_deltas": per_case_deltas,
    }


def write_local_eval_report(output, report):
    output.mkdir(parents=True, exist_ok=False)
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    lines = [
        "# Offline local open-weight model evaluation",
        "",
        f"Source: {report['code_revision']}; dirty: {report['working_tree_dirty']}",
        (
            f"Model: `{report['model']}` | Architecture: `{report.get('architecture', DEFAULT_ARCHITECTURE)}` "
            f"| Stage-1.5 gate: `{report.get('semantic_obsolescence_gate', False)}` "
            f"| Schema: `{report.get('schema_mode', DEFAULT_SCHEMA_MODE)}` "
            f"| Mode: `{report['evaluation_mode']}` | Retrieval: `{report['retrieval_mode']}`"
        ),
        "Runtime provider changed: `False` | Paid API spend: `$0` | Promotion eligible: `False`.",
        "",
        "| Suite | Cases | Model calls | Baseline critical | Model critical | Baseline recall | Model recall | Gained | Lost | Median ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for suite_key, entry in report["suites"].items():
        b_rec = entry["baseline"]["rates"]["known_field_recall"]
        m_rec = entry["local_model"]["rates"]["known_field_recall"]
        b_str = f"{b_rec * 100:.2f}%" if b_rec is not None else "n/a"
        m_str = f"{m_rec * 100:.2f}%" if m_rec is not None else "n/a"
        p = entry["paired_comparison"]
        med_ms = entry["latency_ms"].get("median")
        med_str = f"{med_ms:.0f}" if isinstance(med_ms, (int, float)) else "n/a"
        calls = entry.get("cascade_stats", {}).get(
            "model_calls_total", entry["latency_ms"]["model_calls_measured"]
        )
        lines.append(
            f"| `{suite_key}` | {entry['cases']} | {calls} | {entry['baseline']['critical_cases']} | "
            f"{entry['local_model']['critical_cases']} | {b_str} | {m_str} | "
            f"+{p['gained_supported_fields']} | -{p['lost_supported_fields']} | {med_str} |"
        )
    lines.append("")
    for suite_key, entry in report["suites"].items():
        tok = entry["token_usage"]
        tel = entry["verifier_telemetry"]
        perm = entry.get("exact_cluster_permutation") or {}
        cal = entry.get("calibration") or {}
        rec_p = (perm.get("recall_delta_test") or {}).get("two_sided_p_value")
        crit_p = (perm.get("critical_case_rate_delta_test") or {}).get("two_sided_p_value")
        v_cal = cal.get("neural_only_verbalized") or cal.get("verbalized") or {}
        lp_cal = cal.get("neural_only_token_logprob") or cal.get("token_logprob") or {}
        lines.append(
            f"- `{suite_key}` telemetry: `{json.dumps(tel, sort_keys=True)}` | "
            f"tokens in/out: `{tok['input_tokens_total']}`/`{tok['output_tokens_total']}` "
            f"across `{tok['measured_calls']}` calls."
        )
        lines.append(
            f"- `{suite_key}` exact 2^G permutation p-values: recall=`{rec_p}`, critical=`{crit_p}` "
            f"| neural Brier verbalized=`{v_cal.get('brier_score')}` vs token_logprob=`{lp_cal.get('brier_score')}`."
        )
    lines.append("")
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
