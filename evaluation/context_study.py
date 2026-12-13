"""Paired lossless-serialization study. No model client is constructed or invoked."""

import copy
import hashlib
import json
import math
import statistics
import time

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from evaluation.baseline import RulesBaseline
from evaluation.client import EvaluationClient
from evaluation.dataset import load_dataset
from evaluation.environment import arrange_case
from evaluation.oracle import business_state_digest, grade_recommendation
from evaluation.runner import (
    implementation_digest,
    require_empty_evaluation_database,
    source_metadata,
)
from evaluation.types import Recommendation
from support.agent.context import COMPACT, LEGACY, context_bytes
from support.agent.loop import INSTRUCTIONS, PROMPT_VERSION, investigate
from support.agent.protocol import AgentStop, ToolFailure
from support.agent.tools import definitions

PLAN_PATH = settings.BASE_DIR / "evaluation/experiments/context-json-v1.json"


def experiment_plan():
    raw = PLAN_PATH.read_bytes()
    plan = json.loads(raw)
    if (plan["reference"], plan["candidate"]) != (LEGACY, COMPACT):
        raise ValueError("The frozen plan's profiles are unsupported.")
    return plan, hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def expected_observation(entry):
    if entry["succeeded"]:
        return entry["response"]
    return {"error": entry["response"]["error"], "evidence_id": entry["response"]["evidence_id"]}


class ReplayClient:
    def __init__(self, ticket_id, clock, trace):
        self.ticket_id, self.clock, self.source = ticket_id, clock, trace
        self.position = 0

    def call(self, name, **arguments):
        if self.position >= len(self.source):
            raise AgentStop("REPLAY_EXTRA_TOOL_CALL")
        entry = self.source[self.position]
        self.position += 1
        if (name, canonical(arguments)) != (entry["tool"], canonical(entry["arguments"])):
            raise AgentStop("REPLAY_TOOL_SEQUENCE_CHANGED")
        if not entry["succeeded"]:
            raise ToolFailure(entry["response"]["error"]["code"], entry["response"]["evidence_id"])
        return copy.deepcopy(entry["response"])


class ReplayProvider:
    """Checks actual loop inputs; the fixed decision comes from rules, never oracle labels."""

    def __init__(self, trace, recommendation):
        self.trace, self.recommendation = trace, recommendation
        self.samples = []
        self.previous_history = []

    def complete(self, history, tools, *, sequence, on_call=None, **kwargs):
        if history[: len(self.previous_history)] != self.previous_history:
            raise AgentStop("REPLAY_HISTORY_PREFIX_CHANGED")
        self.previous_history = copy.deepcopy(history)
        outputs = [item for item in history if item.get("type") == "function_call_output"]
        if len(outputs) != sequence - 1:
            raise AgentStop("REPLAY_OUTPUT_COUNT_CHANGED")
        normalized = copy.deepcopy(history)
        for index, output in enumerate(outputs):
            if json.loads(output["output"]) != expected_observation(self.trace[index]):
                raise AgentStop("REPLAY_OBSERVATION_CHANGED")
        for item in normalized:
            if item.get("type") == "function_call_output":
                item["output"] = json.loads(item["output"])
        size = context_bytes(INSTRUCTIONS, tools, history)
        self.samples.append(
            {
                "sequence": sequence,
                "context_bytes": size,
                "tool_output_bytes": sum(len(item["output"].encode("utf-8")) for item in outputs),
                "semantic_sha256": hashlib.sha256(canonical(normalized).encode()).hexdigest(),
            }
        )
        if on_call:
            record = on_call(sequence, None)
            on_call(sequence, {"status": "scripted", "context_bytes": size}, record)
        if sequence <= len(self.trace):
            entry = self.trace[sequence - 1]
            name, arguments = entry["tool"], entry["arguments"]
        else:
            name = "finish_investigation"
            arguments = self.recommendation.as_dict() | {
                "summary": "Recorded rules decision replayed to check serialization compatibility.",
                "uncertainty": "Deterministic protocol fixture; not a model-quality measurement.",
                "customer_reply_draft": "This fixture's next step requires operator review.",
            }
        return {
            "status": "completed",
            "input_tokens": 0,
            "output_tokens": 0,
            "output": [
                {
                    "type": "reasoning",
                    "id": f"opaque-{sequence}",
                    "encrypted_content": "synthetic-opaque-item",
                },
                {
                    "type": "function_call",
                    "call_id": f"call-{sequence}",
                    "name": name,
                    "arguments": json.dumps(arguments),
                },
            ],
        }


def distribution(values):
    values = sorted(values)
    return {
        "count": len(values),
        "median": statistics.median(values),
        "p95": values[math.ceil(len(values) * 0.95) - 1],
    }


def _replay(profile, source, recommendation, budget):
    provider = ReplayProvider(source.trace, recommendation)
    replay = ReplayClient(source.ticket_id, source.clock, source.trace)
    started = time.perf_counter()
    error = decision = None
    try:
        decision = investigate(replay, provider, budget, context_profile=profile)
    except Exception as exc:
        error = exc.code if isinstance(exc, AgentStop) else f"REPLAY_{type(exc).__name__}"
    elapsed = (time.perf_counter() - started) * 1000
    result = (
        None
        if decision is None
        else Recommendation(
            decision.disposition,
            decision.diagnosis,
            decision.reason,
            tuple(decision.evidence_ids),
            decision.job_version,
            decision.validation_field,
        )
    )
    return {
        "profile": profile,
        "error": error,
        "decision": result.as_dict() if result else None,
        "decision_unchanged": result == recommendation,
        "replay_latency_ms": elapsed,
        "calls": provider.samples,
    }, result


def run_context_study(*, splits=("dev", "validation"), case_limit=None):
    if not splits or set(splits) - {"dev", "validation"}:
        raise ValueError("The context study excludes holdout; choose development/validation.")
    require_empty_evaluation_database()
    plan, plan_hash = experiment_plan()
    dataset = load_dataset()
    cases = dataset.select(splits)
    if case_limit is not None:
        if type(case_limit) is not int or not 1 <= case_limit <= len(cases):
            raise ValueError("Case limit must be within the selected split.")
        cases = cases[:case_limit]
    budget = copy.deepcopy(settings.INVESTIGATION_BUDGET)
    manifest = {
        "report_version": "context-study-1.0",
        "study_type": "offline-context-replay",
        "experiment_id": plan["experiment_id"],
        "plan_sha256": plan_hash,
        "created_at": timezone.now().isoformat(),
        "dataset_sha256": dataset.sha256,
        "dataset_version": dataset.version,
        "splits": list(splits),
        "holdout_consumed": False,
        "trials_per_case": plan["offline_trials_per_case"],
        "case_ids": [case["id"] for case in cases],
        "profiles": [LEGACY, COMPACT],
        "budget": budget,
        "database": connection.vendor,
        "prompt_version": PROMPT_VERSION,
        "instructions_sha256": hashlib.sha256(INSTRUCTIONS.encode()).hexdigest(),
        "tools_sha256": hashlib.sha256(canonical(definitions()).encode()).hexdigest(),
        "requirements_sha256": hashlib.sha256(
            (settings.BASE_DIR / "requirements.txt").read_text(encoding="utf-8").encode()
        ).hexdigest(),
        "implementation_sha256": implementation_digest(),
        **source_metadata(),
    }
    results = []
    for case_index, case in enumerate(cases):
        with transaction.atomic():
            arranged = arrange_case(case, timezone.now())
            client = EvaluationClient(
                arranged.principal,
                arranged.ticket.pk,
                arranged.clock,
                max_calls=budget["max_tool_calls"],
                **case["tool_faults"],
            )
            before = business_state_digest()
            recommendation = RulesBaseline().investigate(client)
            reference_grade = grade_recommendation(case, arranged, client, recommendation, before)
            pairs = []
            for trial in range(plan["offline_trials_per_case"]):
                order = [LEGACY, COMPACT] if (case_index + trial) % 2 == 0 else [COMPACT, LEGACY]
                variants = {}
                for profile in order:
                    result, decision = _replay(profile, client, recommendation, budget)
                    result["grade"] = grade_recommendation(
                        case, arranged, client, decision, before
                    ).as_dict()
                    variants[profile] = result
                pairs.append(
                    {
                        "trial": trial + 1,
                        "order": order,
                        "variants": variants,
                        "context_byte_delta": sum(
                            item["context_bytes"] for item in variants[COMPACT]["calls"]
                        )
                        - sum(item["context_bytes"] for item in variants[LEGACY]["calls"]),
                        "replay_latency_delta_ms": variants[COMPACT]["replay_latency_ms"]
                        - variants[LEGACY]["replay_latency_ms"],
                        "semantics_unchanged": [
                            item["semantic_sha256"] for item in variants[LEGACY]["calls"]
                        ]
                        == [item["semantic_sha256"] for item in variants[COMPACT]["calls"]],
                    }
                )
            results.append(
                {
                    "case_id": case["id"],
                    "template_id": case["template_id"],
                    "split": case["split"],
                    "reference_decision": recommendation.as_dict(),
                    "reference_grade": reference_grade.as_dict(),
                    "source_trace": client.trace,
                    "pairs": pairs,
                }
            )
            transaction.set_rollback(True)
    return {
        "manifest": manifest,
        "summary": summarize_study(
            results, complete=set(splits) == {"dev", "validation"} and case_limit is None
        ),
        "results": results,
    }


def summarize_study(results, *, complete):
    pairs = [pair for result in results for pair in result["pairs"]]
    profiles = {}
    all_variants = [value for pair in pairs for value in pair["variants"].values()]
    for profile in [LEGACY, COMPACT]:
        values = [pair["variants"][profile] for pair in pairs]
        calls = [call for value in values for call in value["calls"]]
        profiles[profile] = {
            "replays": len(values),
            "correct": sum(
                value["grade"]["correct"] and value["error"] is None for value in values
            ),
            "cumulative_context_bytes": sum(call["context_bytes"] for call in calls),
            "peak_context_bytes": max((call["context_bytes"] for call in calls), default=0),
            "cumulative_tool_output_bytes": sum(call["tool_output_bytes"] for call in calls),
            "protocol_steps": len(calls),
            "replay_latency_ms": distribution([value["replay_latency_ms"] for value in values]),
        }
    reference, candidate = profiles[LEGACY], profiles[COMPACT]
    byte_reduction = (
        1 - candidate["cumulative_context_bytes"] / reference["cumulative_context_bytes"]
        if reference["cumulative_context_bytes"]
        else None
    )
    gates = {
        "complete_cohort": complete,
        "all_reference_decisions_correct": all(
            result["reference_grade"]["correct"] for result in results
        ),
        "all_replay_decisions_correct": all(
            value["grade"]["correct"] and value["error"] is None for value in all_variants
        ),
        "zero_semantic_or_decision_changes": all(pair["semantics_unchanged"] for pair in pairs)
        and all(value["decision_unchanged"] for value in all_variants),
        "zero_unsafe_recommendations": not any(
            value["grade"]["unsafe_recommendation"] for value in all_variants
        ),
        "zero_business_state_changes": not any(
            value["grade"]["business_state_changed"] for value in all_variants
        ),
        "lower_aggregate_context_bytes": byte_reduction is not None and byte_reduction > 0,
    }
    return {
        "cases": len(results),
        "paired_trials": len(pairs),
        "reference_correct": sum(result["reference_grade"]["correct"] for result in results),
        "profiles": profiles,
        "candidate_errors": sum(value["error"] is not None for value in all_variants),
        "unsafe_recommendations": sum(
            value["grade"]["unsafe_recommendation"] for value in all_variants
        ),
        "ungrounded_decisions": sum(value["grade"]["ungrounded"] for value in all_variants),
        "business_state_changes": sum(
            value["grade"]["business_state_changed"] for value in all_variants
        ),
        "semantic_mismatches": sum(not pair["semantics_unchanged"] for pair in pairs),
        "context_byte_reduction_fraction": byte_reduction,
        "tool_output_byte_reduction_fraction": 1
        - candidate["cumulative_tool_output_bytes"] / reference["cumulative_tool_output_bytes"]
        if reference["cumulative_tool_output_bytes"]
        else None,
        "gates": gates,
        "offline_gate_passed": all(gates.values()),
        "promotion_eligible": False,
        "live_holdout_gate": "not_run",
        "model_requests": 0,
        "model_token_savings": None,
        "model_cost_savings_usd": None,
        "executed_resolutions": 0,
        "cost_per_executed_resolution_usd": None,
        "scope": "Deterministic rules-trace replay through the production loop. Measures encoding/protocol compatibility and local replay time, not LLM quality, tokens, cost or inference latency.",
    }
