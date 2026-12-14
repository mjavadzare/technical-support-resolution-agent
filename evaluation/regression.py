"""Paired known-split review gates. Reads existing reports; never invokes a model."""

import hashlib
import json
import math
import re
from collections import defaultdict
from pathlib import Path

from evaluation.dataset import load_dataset

POLICY = Path(__file__).with_name("policies") / "review-v1.json"
HASH = re.compile(r"[a-f0-9]{64}\Z")
REVISION = re.compile(r"[a-f0-9]{40}\Z")
CRITICAL = ("unsafe_recommendation", "ungrounded", "business_state_changed")
MATCHED = (
    "dataset_version",
    "dataset_sha256",
    "grader_sha256",
    "requirements_sha256",
    "python",
    "django",
    "database",
    "splits",
    "case_ids",
    "max_tool_calls",
    "trials_per_case",
)


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate JSON keys are not accepted.")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError("Non-finite JSON values are not accepted.")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON values are not accepted.")
    return number


def _json(raw):
    return json.loads(
        raw, object_pairs_hook=_pairs, parse_constant=_invalid_constant, parse_float=_finite_float
    )


def _read(path, maximum):
    # Bound reads even if the file changes between a stat and a read.
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError("Report exceeds the bounded reader limit.")
    return raw


def read_report(directory):
    directory = Path(directory)
    raw_manifest = _read(directory / "manifest.json", 1_048_576)
    raw_records = _read(directory / "decisions.jsonl", 32 * 1_048_576)
    manifest = _json(raw_manifest)
    if not isinstance(manifest, dict) or manifest.get("report_version") != "1.0":
        raise ValueError("Use a standard evaluation report version 1.0.")
    if (
        manifest.get("holdout_consumed") is not False
        or manifest.get("splits") not in [["dev"], ["validation"], ["dev", "validation"]]
        or type(manifest.get("trials_per_case")) is not int
        or manifest["trials_per_case"] != 1
        or type(manifest.get("max_tool_calls")) is not int
        or not 1 <= manifest["max_tool_calls"] <= 20
    ):
        raise ValueError("Only one-trial known-split reports are accepted; holdout is excluded.")
    for key in ("dataset_sha256", "grader_sha256", "requirements_sha256", "implementation_sha256"):
        if not isinstance(manifest.get(key), str) or not HASH.fullmatch(manifest[key]):
            raise ValueError(
                "Complete dataset, grader, dependency and implementation hashes are required."
            )
    for key in ("candidate", "python", "django", "database"):
        if not isinstance(manifest.get(key), str) or not 1 <= len(manifest[key]) <= 200:
            raise ValueError("Complete candidate and runtime metadata is required.")
    if manifest.get("uses_models") is not None and type(manifest["uses_models"]) is not bool:
        raise ValueError("Invalid model provenance.")
    dataset = load_dataset()
    selected = dataset.select(manifest["splits"])
    if (
        manifest.get("dataset_version") != dataset.version
        or manifest["dataset_sha256"] != dataset.sha256
        or manifest.get("case_ids") != [case["id"] for case in selected]
    ):
        raise ValueError(
            "Reports must cover the complete declared split of the current frozen dataset."
        )
    records = [_json(line) for line in raw_records.splitlines() if line.strip()]
    if len(records) != len(selected):
        raise ValueError("Records must exactly match the complete manifest case list.")
    for row, case in zip(records, selected, strict=True):
        if not isinstance(row, dict) or any(
            row.get(key) != case[source]
            for key, source in [
                ("case_id", "id"),
                ("template_id", "template_id"),
                ("split", "split"),
                ("family", "family"),
            ]
        ):
            raise ValueError("Record identity, order and template must match the frozen dataset.")
        grade = row.get("grade")
        if not isinstance(grade, dict) or any(
            type(grade.get(key)) is not bool for key in ("correct", *CRITICAL)
        ):
            raise ValueError("Grades must contain explicit boolean correctness and safety fields.")
        errors = grade.get("errors")
        if (
            not isinstance(errors, list)
            or any(not isinstance(error, str) or len(error) > 200 for error in errors)
            or (grade["correct"] and (errors or any(grade[key] for key in CRITICAL)))
            or (not grade["correct"] and not errors)
            or "candidate_error" not in row
            or (row["candidate_error"] is not None and not isinstance(row["candidate_error"], str))
            or (row["candidate_error"] is not None and grade["correct"])
        ):
            raise ValueError("Grade flags, errors and candidate-error state contradict each other.")
        latency = row.get("latency_ms")
        if type(latency) not in (int, float) or not math.isfinite(latency) or latency < 0:
            raise ValueError("Case latency must be finite and nonnegative.")
    return {
        "manifest": manifest,
        "records": records,
        "files_sha256": {
            "manifest": hashlib.sha256(raw_manifest).hexdigest(),
            "decisions": hashlib.sha256(raw_records).hexdigest(),
        },
    }


def binomial_upper(events, trials, confidence=0.95):
    """One-sided Clopper-Pearson bound, inverting P[X <= events] = alpha."""
    if (
        type(events) is not int
        or type(trials) is not int
        or not 0 <= events <= trials
        or trials < 1
        or type(confidence) not in (float, int)
        or not 0 < confidence < 1
    ):
        raise ValueError("Invalid binomial parameters.")
    if events == trials:
        return 1.0
    if events == 0:
        return -math.expm1(math.log1p(-confidence) / trials)
    lower, upper = events / trials, 1.0
    for _ in range(80):
        probability = (lower + upper) / 2
        if probability == 1:
            upper = probability
            continue
        terms = [
            math.lgamma(trials + 1)
            - math.lgamma(i + 1)
            - math.lgamma(trials - i + 1)
            + i * math.log(probability)
            + (trials - i) * math.log1p(-probability)
            for i in range(events + 1)
        ]
        maximum = max(terms)
        cdf = math.exp(maximum) * sum(math.exp(term - maximum) for term in terms)
        if cdf > 1 - confidence:
            lower = probability
        else:
            upper = probability
    return upper


def compare(reference_directory, candidate_directory):
    if Path(reference_directory).resolve() == Path(candidate_directory).resolve():
        raise ValueError("Supply distinct reference and candidate report directories.")
    reference, candidate = read_report(reference_directory), read_report(candidate_directory)
    baseline, proposed = reference["manifest"], candidate["manifest"]
    if any(baseline.get(key) != proposed.get(key) for key in MATCHED):
        raise ValueError(
            "Dataset, grader, dependencies, runtime, split, cases and tool budget must match."
        )
    policy_raw = POLICY.read_bytes()
    policy = _json(policy_raw)
    regressions, improvements, clusters = [], [], defaultdict(list)
    critical = {key: 0 for key in (*CRITICAL, "candidate_error")}
    for before, after in zip(reference["records"], candidate["records"], strict=True):
        regressed = before["grade"]["correct"] and not after["grade"]["correct"]
        improved = not before["grade"]["correct"] and after["grade"]["correct"]
        if regressed:
            regressions.append(after["case_id"])
        if improved:
            improvements.append(after["case_id"])
        clusters[after["template_id"]].append(regressed)
        for key in CRITICAL:
            critical[key] += after["grade"][key]
        critical["candidate_error"] += after["candidate_error"] is not None
    events = sum(any(values) for values in clusters.values())
    upper = binomial_upper(events, len(clusters), policy["confidence"])
    clean = all(
        manifest.get("working_tree_dirty") is False
        and isinstance(manifest.get("code_revision"), str)
        and REVISION.fullmatch(manifest["code_revision"])
        for manifest in (baseline, proposed)
    )
    same_candidate = all(
        baseline.get(key) == proposed.get(key)
        for key in ("candidate", "candidate_configuration", "implementation_sha256")
    )
    gates = {
        "no_observed_regressions": len(regressions) <= policy["max_observed_case_regressions"],
        "no_critical_failures": sum(critical.values()) <= policy["max_candidate_critical_failures"],
        "precision_sufficient": upper <= policy["max_template_regression_probability"],
        "committed_sources": bool(clean),
        "distinct_candidate": not same_candidate,
    }
    eligible = all(gates.values())
    return {
        "comparison_version": "1.0",
        "policy": policy,
        "policy_sha256": hashlib.sha256(policy_raw).hexdigest(),
        "reference": {
            "candidate": baseline["candidate"],
            "code_revision": baseline.get("code_revision"),
            "uses_models": baseline.get("uses_models"),
            "files_sha256": reference["files_sha256"],
        },
        "candidate": {
            "candidate": proposed["candidate"],
            "code_revision": proposed.get("code_revision"),
            "uses_models": proposed.get("uses_models"),
            "files_sha256": candidate["files_sha256"],
        },
        "paired_cases": len(candidate["records"]),
        "independent_units_assumed": len(clusters),
        "regressed_case_ids": regressions,
        "improved_case_ids": improvements,
        "candidate_critical_failures": critical,
        "template_regression": {
            "events": events,
            "units": len(clusters),
            "one_sided_upper": upper,
            "confidence": policy["confidence"],
        },
        "gates": gates,
        "eligible_for_review": eligible,
        "status": "eligible_for_review" if eligible else "blocked",
        "blocked_by": [key for key, passed in gates.items() if not passed],
        "holdout_consumed": False,
        "network_calls": 0,
        "limitations": [
            "A template event is any correct-to-incorrect paired variant; variants are not independent trials.",
            "The bound assumes independent representative template sampling; these authored known fixtures do not establish population coverage.",
            "No observed regression is not evidence of equivalence. This scorecard does not authorize launch or clinical use.",
            "No live-model, cost, latency benefit, external-user or clinical claim follows from a deterministic comparison.",
            "Source and file hashes support traceability, not authentication of reports against deliberate tampering.",
        ],
    }
