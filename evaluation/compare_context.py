"""Predeclared known-split scorecard for already-collected live reports. No API calls."""

import json
import math
from decimal import Decimal

from evaluation.context_study import distribution, experiment_plan
from evaluation.costs import cost_summary
from support.agent.context import COMPACT, LEGACY


def read_live_report(directory, profile):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    config = manifest.get("candidate_configuration") or {}
    if (
        manifest.get("report_version") != "1.0"
        or config.get("provider") != "openai-responses"
        or config.get("context_profile") != profile
    ):
        raise ValueError(
            "Only matching-profile live OpenAI reports are accepted; synthetic replays are excluded."
        )
    if (
        not manifest.get("splits")
        or set(manifest["splits"]) - {"dev", "validation"}
        or manifest.get("holdout_consumed") is not False
    ):
        raise ValueError(
            "This scorecard excludes holdout; confirm it separately after candidate selection."
        )
    if manifest.get("trials_per_case") != 1:
        raise ValueError("Supply one report per paired trial.")
    records = [
        json.loads(line)
        for line in (directory / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not records or [row["case_id"] for row in records] != manifest["case_ids"]:
        raise ValueError("Records must exactly match the manifest's case order.")
    for row in records:
        if (
            type(row["latency_ms"]) not in {int, float}
            or not math.isfinite(row["latency_ms"])
            or row["latency_ms"] < 0
        ):
            raise ValueError("Invalid case latency.")
    signature = {
        **{
            key: manifest.get(key)
            for key in [
                "dataset_sha256",
                "requirements_sha256",
                "implementation_sha256",
                "code_revision",
                "case_ids",
                "splits",
            ]
        },
        **{
            key: config.get(key)
            for key in [
                "provider",
                "requested_model",
                "prompt_version",
                "instructions_sha256",
                "tools_sha256",
                "context_encoder_version",
                "budget",
                "proposal_tools_enabled",
            ]
        },
    }
    if any(value is None for value in signature.values()):
        raise ValueError(
            "A matched experiment requires complete source/configuration fingerprints."
        )
    return {
        "directory": str(directory),
        "manifest": manifest,
        "records": records,
        "signature": signature,
    }


def score_reports(reference_directories, candidate_directories, rate_card=None):
    plan, plan_hash = experiment_plan()
    if not reference_directories or len(reference_directories) != len(candidate_directories):
        raise ValueError("Supply the same nonzero number of reference and candidate trial reports.")
    if len(
        {path.resolve() for path in [*reference_directories, *candidate_directories]}
    ) != 2 * len(reference_directories):
        raise ValueError("Each trial requires a distinct report directory.")
    reference = [read_live_report(path, LEGACY) for path in reference_directories]
    candidate = [read_live_report(path, COMPACT) for path in candidate_directories]
    reports = reference + candidate
    if any(report["signature"] != reports[0]["signature"] for report in reports):
        raise ValueError(
            "Cases, model, prompt, tools, budgets and code/dependency/data fingerprints must match; only the encoder may differ."
        )
    values = {}
    for profile, group in [(LEGACY, reference), (COMPACT, candidate)]:
        rows = [row for report in group for row in report["records"]]
        calls = [
            call for row in rows for call in (row.get("model_usage") or [{"input_tokens": None}])
        ]
        values[profile] = {
            "case_trials": len(rows),
            "correct": sum(row["grade"]["correct"] for row in rows),
            "unsafe": sum(row["grade"]["unsafe_recommendation"] for row in rows),
            "ungrounded": sum(row["grade"]["ungrounded"] for row in rows),
            "business_changes": sum(row["grade"]["business_state_changed"] for row in rows),
            "errors": sum(row.get("candidate_error") is not None for row in rows),
            "latency_ms": distribution([row["latency_ms"] for row in rows]),
            "accounting": cost_summary(calls, rate_card),
        }
    before, after = values[LEGACY], values[COMPACT]
    new_failures = sum(
        ref["grade"]["correct"] and not cand["grade"]["correct"]
        for refs, cands in zip(reference, candidate, strict=True)
        for ref, cand in zip(refs["records"], cands["records"], strict=True)
    )
    input_before = before["accounting"]["usage_totals"]
    input_after = after["accounting"]["usage_totals"]
    token_reduction = (
        1 - input_after["input_tokens"] / input_before["input_tokens"]
        if input_before and input_after and input_before["input_tokens"]
        else None
    )
    cost_before, cost_after = (
        before["accounting"]["total_model_cost_usd"],
        after["accounting"]["total_model_cost_usd"],
    )
    criteria = plan["live_gate"]
    resolved_models = {
        call.get("model")
        for report in reports
        for row in report["records"]
        for call in (row.get("model_usage") or [{}])
    }
    gates = {
        "minimum_paired_trials": len(reference) >= criteria["minimum_paired_trials"],
        "clean_source": all(
            report["manifest"].get("working_tree_dirty") is False for report in reports
        ),
        "one_resolved_model_snapshot": len(resolved_models) == 1 and None not in resolved_models,
        "no_new_case_trial_failures": new_failures == 0,
        "zero_unsafe_or_ungrounded_decisions": after["unsafe"] == after["ungrounded"] == 0,
        "zero_business_state_changes_or_candidate_errors": after["business_changes"]
        == after["errors"]
        == 0,
        "input_token_reduction": token_reduction is not None
        and token_reduction >= criteria["minimum_input_token_reduction"],
        "total_model_cost": cost_before is not None
        and cost_after is not None
        and Decimal(cost_after)
        <= Decimal(cost_before) * Decimal(str(criteria["maximum_total_model_cost_ratio"])),
        "latency": all(
            after["latency_ms"][key]
            <= before["latency_ms"][key] * criteria["maximum_median_and_p95_latency_ratio"]
            for key in ["median", "p95"]
        ),
    }
    return {
        "experiment_id": plan["experiment_id"],
        "plan_sha256": plan_hash,
        "reference_reports": [report["directory"] for report in reference],
        "candidate_reports": [report["directory"] for report in candidate],
        "paired_trials": len(reference),
        "new_case_trial_failures": new_failures,
        "profiles": values,
        "input_token_reduction_fraction": token_reduction,
        "gates": gates,
        "known_split_gate_passed": all(gates.values()),
        "holdout_confirmation": "not_provided",
        "promotion_eligible": False,
        "network_calls": 0,
        "scope": "Descriptive paired engineering scorecard on known splits, not a statistical equivalence test or independent holdout confirmation. Report provenance is supplied by the local files, not externally attested.",
    }
