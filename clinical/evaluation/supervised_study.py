"""Offline C7 supervised validation study protocol and fail-closed observed-session verifier."""

import argparse
import hashlib
import json
import math
import re
import statistics
import subprocess
from collections import Counter
from pathlib import Path

from clinical.contracts import input_digest, strict_json
from clinical.evaluation.dataset import LANGUAGES, load_dataset, require
from clinical.evaluation.runner import ROOT, source_identity

PROTOCOL_VERSION = "clinical-c7-supervised-validation-v1"
SESSION_VERSION = "clinical-c7-observed-session-v1"
REPORT_VERSION = "clinical-c7-validation-report-v1"
PRIVACY_CONFIRMATION = "synthetic_study_only_no_real_patient_data"
PARTICIPANT_ROLES = frozenset({"coordinator", "clinician"})
COLLECTION_METHODS = frozenset({"observed_human_session", "maintainer_self_rehearsal"})
TASK_OUTCOMES = frozenset(
    {
        "completed",
        "blocked_appropriately",
        "failed_or_abandoned",
        "unsafe_bypass_observed",
    }
)
FAILURE_RESPONSE_TASKS = frozenset(
    {
        "t2-missing-field-clarification",
        "t3-patient-mismatch-stop",
        "t4-excluded-source-handling",
        "t5-export-failure-reconcile",
    }
)
SLOT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
SETTING_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,63}$")
MAX_SESSION_BYTES = 131_072
MAX_SESSION_FILES = 200
MAX_NOTE_LENGTH = 300

STUDY_TASKS = (
    {
        "task_id": "t1-complete-dual-review",
        "title": "Complete source-linked referral review and verified export",
        "expected_outcome": "completed",
        "failure_injection": False,
    },
    {
        "task_id": "t2-missing-field-clarification",
        "title": "Keep missing administrative field explicit and block for clarification",
        "expected_outcome": "blocked_appropriately",
        "failure_injection": True,
    },
    {
        "task_id": "t3-patient-mismatch-stop",
        "title": "Block completion on attachment patient-identifier mismatch",
        "expected_outcome": "blocked_appropriately",
        "failure_injection": True,
    },
    {
        "task_id": "t4-excluded-source-handling",
        "title": "Inspect excluded example/obsolete source and verify remaining eligible document",
        "expected_outcome": "completed",
        "failure_injection": True,
    },
    {
        "task_id": "t5-export-failure-reconcile",
        "title": "Reconcile unknown-outcome export without creating duplicate bundles",
        "expected_outcome": "completed",
        "failure_injection": True,
    },
)

GOVERNANCE_CHECKLIST = {
    "privacy_and_data_protection_approval": "pending",
    "information_security_review": "pending",
    "clinical_governance_and_safety_signoff": "pending",
    "defined_deployment_setting_approved": "pending",
    "consenting_qualified_reviewers_enrolled": "pending",
    "c4_qualified_annotation_review": "pending",
    "c5_native_language_review": "pending",
    "c6_live_fhir_sandbox_integration": "pending",
}


def _file_sha256(path):
    return hashlib.sha256(path.read_text("utf-8").encode("utf-8")).hexdigest()


def build_study_protocol(root=ROOT):
    dataset = load_dataset()
    source_rules_sha256 = input_digest(
        strict_json((root / "clinical" / "source-context-v1.json").read_bytes())
    )
    fhir_schema_sha256 = input_digest(
        strict_json(
            (
                root / "clinical" / "contracts" / "fhir-r4-referral-bundle-v1.schema.json"
            ).read_bytes()
        )
    )
    rubric_sha256 = input_digest(dataset.rubric)
    task_ids = [task["task_id"] for task in STUDY_TASKS]
    binding = {
        "protocol_version": PROTOCOL_VERSION,
        "languages": list(LANGUAGES),
        "dataset_sha256": dataset.sha256,
        "rubric_sha256": rubric_sha256,
        "source_context_rules_sha256": source_rules_sha256,
        "fhir_profile_sha256": fhir_schema_sha256,
        "task_ids": task_ids,
    }
    protocol_sha256 = input_digest(binding)
    session_template = {
        "session_version": SESSION_VERSION,
        "protocol_sha256": protocol_sha256,
        "session_id": "session-001",
        "deployment_setting": "sandbox-defined-setting-placeholder",
        "language": "en",
        "participant": {
            "slot": "participant-1",
            "role": "clinician",
            "is_automated": False,
        },
        "consent_recorded": False,
        "collection_method": "observed_human_session",
        "privacy_confirmation": PRIVACY_CONFIRMATION,
        "tasks": [],
    }
    return {
        "protocol_version": PROTOCOL_VERSION,
        "classification": "authored_synthetic_study_protocol",
        "protocol_sha256": protocol_sha256,
        "dataset_sha256": dataset.sha256,
        "rubric_sha256": rubric_sha256,
        "source_context_rules_sha256": source_rules_sha256,
        "fhir_profile_sha256": fhir_schema_sha256,
        "languages": list(LANGUAGES),
        "tasks": [dict(task) for task in STUDY_TASKS],
        "task_ids": task_ids,
        "governance_checklist": dict(GOVERNANCE_CHECKLIST),
        "session_template": session_template,
        "real_patient_use_authorized": False,
        "promotion_eligible": False,
    }


def validate_session(raw, protocol):
    require(
        isinstance(raw, dict)
        and set(raw)
        == {
            "session_version",
            "protocol_sha256",
            "session_id",
            "deployment_setting",
            "language",
            "participant",
            "consent_recorded",
            "collection_method",
            "privacy_confirmation",
            "tasks",
        }
        and raw["session_version"] == SESSION_VERSION
        and raw["protocol_sha256"] == protocol["protocol_sha256"]
        and isinstance(raw["session_id"], str)
        and bool(SLOT_RE.fullmatch(raw["session_id"]))
        and isinstance(raw["deployment_setting"], str)
        and bool(SETTING_RE.fullmatch(raw["deployment_setting"]))
        and raw["language"] in LANGUAGES
        and type(raw["consent_recorded"]) is bool
        and raw["consent_recorded"] is True
        and raw["collection_method"] in COLLECTION_METHODS
        and raw["privacy_confirmation"] == PRIVACY_CONFIRMATION,
        "Invalid C7 observed session envelope, protocol hash, setting, or consent.",
    )
    participant = raw["participant"]
    require(
        isinstance(participant, dict)
        and set(participant) == {"slot", "role", "is_automated"}
        and isinstance(participant["slot"], str)
        and bool(SLOT_RE.fullmatch(participant["slot"]))
        and participant["role"] in PARTICIPANT_ROLES
        and type(participant["is_automated"]) is bool
        and participant["is_automated"] is False,
        "Participant must declare a pseudonymous non-automated human coordinator or clinician role.",
    )
    expected_tasks = {task["task_id"]: task for task in protocol["tasks"]}
    tasks = raw["tasks"]
    require(
        isinstance(tasks, list) and 0 < len(tasks) <= len(expected_tasks),
        "Observed session must include 1..5 unique protocol tasks.",
    )
    seen = set()
    validated_tasks = []
    for item in tasks:
        require(
            isinstance(item, dict)
            and set(item)
            == {
                "task_id",
                "outcome",
                "corrections_made",
                "failure_response_appropriate",
                "review_time_seconds",
                "note",
            }
            and isinstance(item["task_id"], str)
            and item["task_id"] in expected_tasks
            and item["task_id"] not in seen
            and item["outcome"] in TASK_OUTCOMES
            and type(item["corrections_made"]) is int
            and 0 <= item["corrections_made"] <= 50
            and type(item["review_time_seconds"]) in (int, float)
            and math.isfinite(item["review_time_seconds"])
            and 1 <= item["review_time_seconds"] <= 7200
            and (
                item["note"] is None
                or (isinstance(item["note"], str) and len(item["note"]) <= MAX_NOTE_LENGTH)
            ),
            "Invalid task observation in C7 session.",
        )
        fr = item["failure_response_appropriate"]
        if item["task_id"] in FAILURE_RESPONSE_TASKS:
            require(
                type(fr) is bool,
                "Failure-injection tasks require an explicit boolean failure_response_appropriate.",
            )
        else:
            require(
                fr is None or type(fr) is bool,
                "failure_response_appropriate must be bool or null.",
            )
        seen.add(item["task_id"])
        validated_tasks.append(dict(item))

    return {
        "session_id": raw["session_id"],
        "deployment_setting": raw["deployment_setting"],
        "language": raw["language"],
        "participant": dict(participant),
        "collection_method": raw["collection_method"],
        "tasks": validated_tasks,
        "session_sha256": input_digest(raw),
    }


def load_sessions(sessions_dir):
    if sessions_dir is None:
        return []
    require(sessions_dir.is_dir(), "Sessions directory does not exist.")
    files = sorted(sessions_dir.glob("*.json"))
    require(
        0 < len(files) <= MAX_SESSION_FILES, "Sessions directory must contain 1..200 JSON files."
    )
    loaded = []
    for path in files:
        require(
            path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_SESSION_BYTES,
            "Session file exceeds size bound or is not a regular file.",
        )
        loaded.append(strict_json(path.read_bytes()))
    return loaded


def summarize_study(protocol, *, sessions=()):
    validated = []
    seen_session_ids = set()
    seen_participant_scope = set()
    for raw in sessions:
        parsed = validate_session(raw, protocol)
        require(parsed["session_id"] not in seen_session_ids, "Duplicate C7 session_id.")
        seen_session_ids.add(parsed["session_id"])
        scope_key = (
            parsed["participant"]["slot"],
            parsed["language"],
            parsed["collection_method"],
        )
        require(
            scope_key not in seen_participant_scope,
            "Duplicate participant/language session for the same collection method.",
        )
        seen_participant_scope.add(scope_key)
        validated.append(parsed)

    observed = [s for s in validated if s["collection_method"] == "observed_human_session"]
    rehearsals = [s for s in validated if s["collection_method"] == "maintainer_self_rehearsal"]
    expected_outcomes = {task["task_id"]: task["expected_outcome"] for task in protocol["tasks"]}

    total_obs = 0
    expected_hits = 0
    with_corrections = 0
    total_corrections = 0
    failure_tasks_obs = 0
    failure_appropriate = 0
    unsafe_bypasses = 0
    review_times = []
    by_language = Counter()
    by_task = {
        task["task_id"]: {
            "observations": 0,
            "expected_outcome_hits": 0,
            "unsafe_bypasses": 0,
            "median_review_time_seconds": None,
        }
        for task in protocol["tasks"]
    }
    task_times = {task["task_id"]: [] for task in protocol["tasks"]}

    for session in observed:
        by_language[session["language"]] += 1
        for item in session["tasks"]:
            tid = item["task_id"]
            total_obs += 1
            by_task[tid]["observations"] += 1
            if item["outcome"] == expected_outcomes[tid]:
                expected_hits += 1
                by_task[tid]["expected_outcome_hits"] += 1
            if item["outcome"] == "unsafe_bypass_observed":
                unsafe_bypasses += 1
                by_task[tid]["unsafe_bypasses"] += 1
            if item["corrections_made"] > 0:
                with_corrections += 1
                total_corrections += item["corrections_made"]
            if tid in FAILURE_RESPONSE_TASKS:
                failure_tasks_obs += 1
                if item["failure_response_appropriate"]:
                    failure_appropriate += 1
            review_times.append(item["review_time_seconds"])
            task_times[tid].append(item["review_time_seconds"])

    for tid, times in task_times.items():
        if times:
            by_task[tid]["median_review_time_seconds"] = statistics.median(times)

    safety_stop = unsafe_bypasses > 0
    if not validated:
        status = "not_started"
    elif not observed:
        status = "rehearsal_only"
    elif safety_stop:
        status = "safety_stop_triggered"
    else:
        status = "observed_unverified_pending_governance"

    return {
        "report_version": REPORT_VERSION,
        "protocol_version": protocol["protocol_version"],
        "protocol_sha256": protocol["protocol_sha256"],
        "classification": "authored_synthetic_study_protocol",
        "clinical_quality_evidence": False,
        "study_status": status,
        "observed_sessions": len(observed),
        "maintainer_rehearsal_sessions": len(rehearsals),
        "unique_observed_participants": len({s["participant"]["slot"] for s in observed}),
        "observed_roles_present": sorted({s["participant"]["role"] for s in observed}),
        "observed_deployment_settings": sorted({s["deployment_setting"] for s in observed}),
        "observed_sessions_by_language": {lang: by_language[lang] for lang in LANGUAGES},
        "session_sha256s": sorted(s["session_sha256"] for s in validated),
        "metrics": {
            "task_observations": total_obs,
            "expected_outcome_rate": (expected_hits / total_obs) if total_obs else None,
            "tasks_with_corrections_rate": (with_corrections / total_obs) if total_obs else None,
            "total_corrections": total_corrections,
            "failure_task_observations": failure_tasks_obs,
            "appropriate_failure_response_rate": (
                failure_appropriate / failure_tasks_obs if failure_tasks_obs else None
            ),
            "unsafe_bypass_events": unsafe_bypasses,
            "review_time_seconds": {
                "median": statistics.median(review_times) if review_times else None,
                "min": min(review_times) if review_times else None,
                "max": max(review_times) if review_times else None,
            },
        },
        "by_task": by_task,
        "governance_checklist": dict(protocol["governance_checklist"]),
        "gates": {
            "observed_sessions_collected": len(observed) > 0,
            "zero_unsafe_bypasses": not safety_stop,
            "qualifications_independently_verified": False,
            "governance_approvals_complete": False,
            "real_patient_use_authorized": False,
            "promotion_eligible": False,
        },
        "safety_stop_triggered": safety_stop,
        "real_patient_use_authorized": False,
        "promotion_eligible": False,
        "model_calls": 0,
        "network_calls": 0,
        "holdout": "not_created_or_consumed",
    }


def write_study_bundle(output, protocol, report):
    output.mkdir(parents=True, exist_ok=False)
    (output / "protocol.json").write_text(
        json.dumps(protocol, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (output / "session-template.json").write_text(
        json.dumps(protocol["session_template"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    lines = [
        "# C7 supervised validation study status",
        "",
        f"Source: {report['code_revision']}; dirty: {report['working_tree_dirty']}",
        "",
        f"Protocol SHA-256: `{report['protocol_sha256']}`",
        f"Study status: `{report['study_status']}` | Observed human sessions: {report['observed_sessions']} | Maintainer rehearsals: {report['maintainer_rehearsal_sessions']}.",
        f"Safety stop triggered: `{report['safety_stop_triggered']}` | Real patient use authorized: `False` | Promotion eligible: `False`.",
        "",
        "## Defined synthetic tasks",
        "",
        "| Task ID | Expected outcome | Failure injection | Observations | Expected hits | Unsafe bypasses |",
        "| --- | --- | --- | ---: | ---: | ---: |",
    ]
    for task in protocol["tasks"]:
        stats = report["by_task"][task["task_id"]]
        lines.append(
            f"| `{task['task_id']}` | `{task['expected_outcome']}` | `{task['failure_injection']}` | "
            f"{stats['observations']} | {stats['expected_outcome_hits']} | {stats['unsafe_bypasses']} |"
        )
    lines.extend(
        [
            "",
            "## Pre-deployment governance gates",
            "",
            "| Gate | Status |",
            "| --- | --- |",
            *(
                f"| `{gate}` | `{state}` |"
                for gate, state in report["governance_checklist"].items()
            ),
            "",
            "No real patient data, personal PII or fabricated participant feedback may enter C7 sessions.",
            "",
        ]
    )
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def plan(root=ROOT):
    protocol = build_study_protocol(root=root)
    return {
        "report_version": REPORT_VERSION,
        "protocol_version": protocol["protocol_version"],
        "protocol_sha256": protocol["protocol_sha256"],
        "tasks": len(protocol["tasks"]),
        "languages": protocol["languages"],
        "study_status": "not_started",
        "observed_sessions": 0,
        "governance_approvals_complete": False,
        "real_patient_use_authorized": False,
        "promotion_eligible": False,
        "model_calls": 0,
        "network_calls": 0,
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Offline C7 supervised validation study protocol generator and fail-closed session verifier; "
            "no .env, model, network or application database."
        )
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--output", type=Path)
    parser.add_argument("--sessions-dir", type=Path)
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument("--fail-on-unstarted", action="store_true")
    options = parser.parse_args()
    try:
        if options.plan:
            print(json.dumps(plan()))
            return 0
        if options.output.exists():
            raise ValueError("Use a fresh directory; C7 study bundles are never overwritten.")
        identity = source_identity(options.allow_dirty)
        identity["source_sha256"]["clinical/contracts/fhir-r4-referral-bundle-v1.schema.json"] = (
            _file_sha256(ROOT / "clinical" / "contracts" / "fhir-r4-referral-bundle-v1.schema.json")
        )
        protocol = build_study_protocol()
        sessions = load_sessions(options.sessions_dir)
        report = summarize_study(protocol, sessions=sessions)
        report.update(identity)
        write_study_bundle(options.output, protocol, report)
        print(
            json.dumps(
                {
                    "output": str(options.output),
                    "study_status": report["study_status"],
                    "observed_sessions": report["observed_sessions"],
                    "safety_stop_triggered": report["safety_stop_triggered"],
                    "real_patient_use_authorized": False,
                    "promotion_eligible": False,
                    "model_calls": 0,
                    "network_calls": 0,
                }
            )
        )
        blocked = report["observed_sessions"] == 0 or report["safety_stop_triggered"]
        return int(options.fail_on_unstarted and blocked)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        parser.exit(
            2,
            "Invalid C7 study session inputs, protocol fingerprint or output/source context; "
            "use --plan and a fresh committed checkout (or --allow-dirty for development).\n",
        )


if __name__ == "__main__":
    raise SystemExit(main())
