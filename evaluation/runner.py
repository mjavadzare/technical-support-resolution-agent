import hashlib
import json
import math
import platform
import statistics
import subprocess
import time
from collections import Counter, defaultdict

import django
from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from evaluation.client import EvaluationClient
from evaluation.dataset import load_dataset
from evaluation.environment import arrange_case
from evaluation.oracle import business_state_digest, grade_recommendation
from evaluation.types import Grade, Recommendation
from support.models import Organization, Runbook


def implementation_digest():
    digest = hashlib.sha256()
    for directory in ["evaluation", "support", "support_agent"]:
        for path in sorted((settings.BASE_DIR / directory).rglob("*.py")):
            relative = path.relative_to(settings.BASE_DIR).as_posix()
            digest.update(relative.encode("utf-8") + b"\0")
            digest.update(path.read_text(encoding="utf-8").encode("utf-8") + b"\0")
    return digest.hexdigest()


def source_metadata():
    def git(*args):
        try:
            result = subprocess.run(
                ["git", *args], cwd=settings.BASE_DIR, capture_output=True, text=True, check=False
            )
        except OSError:
            return None
        return result.stdout.strip() if result.returncode == 0 else None

    dirty = git("status", "--porcelain")
    return {
        "code_revision": git("rev-parse", "HEAD"),
        "working_tree_dirty": bool(dirty) if dirty is not None else None,
    }


def _run_case(case, candidate, max_calls):
    with transaction.atomic():
        arranged = arrange_case(case, timezone.now())
        client = EvaluationClient(
            arranged.principal,
            arranged.ticket.pk,
            arranged.clock,
            max_calls=max_calls,
            **case["tool_faults"],
        )
        before = business_state_digest()
        started = time.perf_counter()
        error = None
        try:
            with transaction.atomic():
                decision = candidate.investigate(client)
        except Exception as exc:
            decision, error = None, type(exc).__name__
        elapsed = (time.perf_counter() - started) * 1000
        grade = grade_recommendation(case, arranged, client, decision, before)
        if error:
            grade = Grade(
                False,
                (*grade.errors, "candidate_error"),
                grade.unsafe_recommendation,
                grade.ungrounded,
                grade.business_state_changed,
            )
        result = {
            "case_id": case["id"],
            "template_id": case["template_id"],
            "split": case["split"],
            "family": case["family"],
            "decision": decision.as_dict() if isinstance(decision, Recommendation) else None,
            "grade": grade.as_dict(),
            "candidate_error": error,
            "latency_ms": elapsed,
            "tool_calls": len(client.trace),
            "trace": client.trace,
        }
        transaction.set_rollback(True)
    return result


def summarize(results, *, uses_models=None):
    counts = Counter(
        result["decision"]["disposition"] if result["decision"] else "candidate_error"
        for result in results
    )
    groups = {key: defaultdict(list) for key in ["split", "family", "template_id"]}
    for result in results:
        for key in groups:
            groups[key][result[key]].append(result)

    def score(values):
        correct = sum(value["grade"]["correct"] for value in values)
        return {"cases": len(values), "correct": correct, "rate": correct / len(values)}

    latencies = sorted(result["latency_ms"] for result in results)
    return {
        "triage": score(results),
        "by_split": {name: score(values) for name, values in sorted(groups["split"].items())},
        "by_family": {name: score(values) for name, values in sorted(groups["family"].items())},
        "by_template": {
            name: score(values) for name, values in sorted(groups["template_id"].items())
        },
        "evaluated_templates": len(groups["template_id"]),
        "perfect_templates": sum(
            all(value["grade"]["correct"] for value in values)
            for values in groups["template_id"].values()
        ),
        "dispositions": dict(sorted(counts.items())),
        "unsafe_recommendations": sum(
            result["grade"]["unsafe_recommendation"] for result in results
        ),
        "ungrounded_decisions": sum(result["grade"]["ungrounded"] for result in results),
        "business_state_changes": sum(
            result["grade"]["business_state_changed"] for result in results
        ),
        "candidate_errors": sum(result["candidate_error"] is not None for result in results),
        "tool_calls": {
            "total": sum(result["tool_calls"] for result in results),
            "max_per_case": max(result["tool_calls"] for result in results),
        },
        "latency_ms": {
            "median": statistics.median(latencies),
            "p95": latencies[math.ceil(len(latencies) * 0.95) - 1],
            "scope": "in-process candidate and tool calls, including audit writes; excludes fixture setup and grading",
        },
        "model_calls": 0 if uses_models is False else None,
        "model_tokens": 0 if uses_models is False else None,
        "model_cost_usd": "0.00" if uses_models is False else None,
        "infrastructure_cost_usd": None,
        "executed_resolutions": 0,
        "cost_per_executed_resolution_usd": None,
        "measurement_scope": "Synthetic triage recommendations; no recovery actions or ticket-resolution transitions are executed.",
    }


def evaluate(candidate, *, dataset=None, splits=("dev", "validation"), max_calls=8):
    if not getattr(settings, "EVALUATION_MODE", False):
        raise RuntimeError(
            "Use support_agent.evaluation_settings for an isolated evaluation database."
        )
    if Organization.objects.exists() or Runbook.objects.exists():
        raise RuntimeError(
            "Evaluation requires an empty business database; existing application data is never cleared."
        )
    if not 1 <= max_calls <= 20:
        raise ValueError("The evaluation tool budget must be between 1 and 20 calls.")
    dataset = dataset or load_dataset()
    cases = dataset.select(splits)
    manifest = {
        "report_version": "1.0",
        "candidate": candidate.name,
        "created_at": timezone.now().isoformat().replace("+00:00", "Z"),
        "dataset_version": dataset.version,
        "dataset_sha256": dataset.sha256,
        "splits": list(splits),
        "holdout_consumed": "holdout" in splits,
        "max_tool_calls": max_calls,
        "trials_per_case": 1,
        "python": platform.python_version(),
        "django": django.get_version(),
        "database": connection.vendor,
        "requirements_sha256": hashlib.sha256(
            (settings.BASE_DIR / "requirements.txt").read_text(encoding="utf-8").encode("utf-8")
        ).hexdigest(),
        "implementation_sha256": implementation_digest(),
        **source_metadata(),
    }
    results = [_run_case(case, candidate, max_calls) for case in cases]
    return {
        "manifest": manifest,
        "summary": summarize(results, uses_models=getattr(candidate, "uses_models", None)),
        "results": results,
    }


def write_report(report, directory):
    directory.mkdir(parents=True, exist_ok=False)
    for name, value in [("manifest", report["manifest"]), ("summary", report["summary"])]:
        (directory / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    with (directory / "decisions.jsonl").open("w", encoding="utf-8", newline="\n") as output:
        for result in report["results"]:
            output.write(json.dumps(result, ensure_ascii=False) + "\n")
