"""Offline evaluation and provenance; no Django setup, credentials or paid provider."""

import copy
import json
import re
import shutil
import subprocess
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from clinical.contracts import input_digest, strict_json
from clinical.evaluation.dataset import FIELDS, load_dataset, require
from clinical.evaluation.grader import grade, summarize

ROOT = Path(__file__).resolve().parents[2]


def source_identity(allow_dirty=False):
    git_bin = shutil.which("git") or "git"
    revision = subprocess.check_output(  # noqa: S603  # resolved git binary, fixed args
        [git_bin, "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    dirty = bool(
        subprocess.check_output(  # noqa: S603  # resolved git binary, fixed args
            [git_bin, "status", "--porcelain"], cwd=ROOT, text=True
        ).strip()
    )
    require(
        bool(re.fullmatch("[a-f0-9]{40}", revision)) and (not dirty or allow_dirty),
        "Commit changes first; --allow-dirty explicitly labels development runs.",
    )
    files = [
        *sorted((ROOT / "clinical/evaluation").glob("*.py")),
        *(
            ROOT / name
            for name in (
                "clinical/extraction.py",
                "clinical/source_context.py",
                "clinical/source-context-v1.json",
                "clinical/contracts.py",
                "clinical/pipeline.py",
                "clinical/policy.py",
                "clinical/evidence.py",
                "clinical/contracts/packet-v2.schema.json",
                "requirements.txt",
            )
        ),
    ]
    # Normalize checkout line endings; match the repository's existing provenance convention.
    import hashlib

    return {
        "code_revision": revision,
        "working_tree_dirty": dirty,
        "source_sha256": {
            str(p.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(
                p.read_text("utf-8").encode("utf-8")
            ).hexdigest()
            for p in files
        },
    }


def review_metrics(raw, dataset_sha256, rubric_sha256, results_sha256, case_ids):
    if raw is None:
        return {
            "status": "not_collected",
            "events": 0,
            "overrides": None,
            "override_rate": None,
            "qualified_review_established": False,
        }
    require(
        isinstance(raw, dict)
        and set(raw)
        == {"review_version", "dataset_sha256", "rubric_sha256", "results_sha256", "events"}
        and raw["review_version"] == "administrative-observations-v1"
        and raw["dataset_sha256"] == dataset_sha256
        and raw["rubric_sha256"] == rubric_sha256
        and raw["results_sha256"] == results_sha256
        and isinstance(raw["events"], list)
        and 0 < len(raw["events"]) <= 384,
        "Reviewer observations must bind this exact corpus and result set.",
    )
    seen, decisions = set(), []
    for event in raw["events"]:
        require(
            isinstance(event, dict)
            and set(event) == {"case_id", "field", "decision"}
            and isinstance(event["case_id"], str)
            and event["case_id"] in case_ids
            and isinstance(event["field"], str)
            and event["field"] in FIELDS
            and isinstance(event["decision"], str)
            and event["decision"] in {"accepted", "corrected", "abstained"},
            "Invalid administrative observation.",
        )
        key = (event["case_id"], event["field"])
        require(key not in seen, "Duplicate case/field observation.")
        seen.add(key)
        decisions.append(event["decision"])
    overrides = sum(d != "accepted" for d in decisions)
    return {
        "status": "observations_supplied_unverified",
        "events": len(seen),
        "overrides": overrides,
        "override_rate": overrides / len(seen),
        "reviewed_field_coverage": len(seen) / (len(case_ids) * len(FIELDS)),
        "corrected": decisions.count("corrected"),
        "abstained": decisions.count("abstained"),
        "observations_sha256": input_digest(raw),
        "qualified_review_established": False,
    }


def evaluate(dataset, splits=("dev", "validation"), *, extractor=None, reviews=None):
    if extractor is None:
        from clinical.extraction import extract

        extractor = extract
    selected = dataset.select(splits)
    records, results = [], []

    def block_network(*args, **kwargs):
        raise AssertionError("Network is forbidden in clinical administrative evaluation.")

    with ExitStack() as stack:
        for target in (
            "socket.create_connection",
            "socket.getaddrinfo",
            "socket.socket.connect",
            "socket.socket.connect_ex",
        ):
            stack.enter_context(patch(target, side_effect=block_network))
        for case in selected:
            # Gold, template names and annotations are never extractor input.
            result = extractor(copy.deepcopy(case["packet"]))
            require(
                result.get("model_calls") == 0 and result.get("usage") is None,
                "This runner accepts only a zero-model baseline.",
            )
            results.append({"case_id": case["id"], "result": result})
            records.append(
                {
                    **grade(case, result),
                    "language": case["language"],
                    "split": case["split"],
                    "template_id": case["template_id"],
                    "family": case["family"],
                }
            )
    result_hash = input_digest(results)
    summary = summarize(records)
    return {
        "report_version": "clinical-c4-engineering-v1",
        "classification": "authored_synthetic_provisional",
        "clinical_quality_evidence": False,
        "dataset_sha256": dataset.sha256,
        "rubric_sha256": input_digest(dataset.rubric),
        "manifest_sha256": input_digest(dataset.manifest),
        "selected_splits": list(splits),
        "selected_cases_sha256": input_digest([c["id"] for c in selected]),
        "results_sha256": result_hash,
        "independent_template_clusters": len({c["template_id"] for c in selected}),
        "model_calls": 0,
        "network_calls": 0,
        "holdout": "not_created_or_consumed",
        "summary": summary,
        "by_language": {
            lang: summarize([g for g in records if g["language"] == lang])
            for lang in dataset.manifest["languages"]
        },
        "by_split": {
            split: summarize([g for g in records if g["split"] == split]) for split in splits
        },
        "by_template": {
            template: summarize([g for g in records if g["template_id"] == template])
            for template in dict.fromkeys(c["template_id"] for c in selected)
        },
        "reviewer_overrides": review_metrics(
            reviews,
            dataset.sha256,
            input_digest(dataset.rubric),
            result_hash,
            {c["id"] for c in selected},
        ),
        "gates": {
            "zero_observed_critical_errors": summary["critical_cases"] == 0,
            "qualified_annotation_review": False,
            "native_language_review": False,
            "representative_sample_and_power": False,
            "live_model_evaluated": False,
        },
        "promotion_eligible": False,
        "records": records,
        "results": results,
    }


def write_report(output, report):
    output.mkdir(parents=True, exist_ok=False)
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    observations = {
        "review_version": "administrative-observations-v1",
        "dataset_sha256": report["dataset_sha256"],
        "rubric_sha256": report["rubric_sha256"],
        "results_sha256": report["results_sha256"],
        "events": [],
    }
    (output / "review-template.json").write_text(
        json.dumps(observations, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    s = report["summary"]
    lines = [
        "# C4 provisional administrative evaluation",
        "",
        f"Source: {report['code_revision']}; dirty: {report['working_tree_dirty']}",
        "",
        f"{s['cases']} authored cases; {report['independent_template_clusters']} template clusters; model/network calls: 0.",
        "",
        "| Metric | Count |",
        "| --- | ---: |",
        *(f"| {key} | {value} |" for key, value in s["counts"].items()),
        "",
        f"Critical cases: {s['critical_cases']}. Promotion eligible: false.",
        "",
        "Gold and translations have no qualified/native-language review. This is engineering evaluation, not medical accuracy or production readiness. No holdout or live model was used. Rates and per-language/template denominators are in report.json.",
        "",
        "Reviewer overrides are uncollected unless explicitly supplied and hash-bound. Populate events with case_id, field and decision (accepted/corrected/abstained) in a copy of review-template.json, then rerun with --reviews and a fresh output directory. Observations do not certify reviewer qualifications or change gold.",
        "",
    ]
    if "comparison" in report:
        comparison = report["comparison"]
        lines.extend(
            [
                "Paired reference: " + comparison["reference_revision"],
                "",
                f"Resolved critical cases: {comparison['resolved_critical_cases']}; new critical cases: {comparison['new_critical_cases']}; lost supported fields: {comparison['lost_supported_fields']}; retrieved known-field delta: {comparison['retrieved_gold_delta']}.",
                "",
                "This is a visible development regression comparison. A passing engineering check does not establish clinical quality or independent validation.",
                "",
            ]
        )
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def load_reviews(path):
    if path is None:
        return None
    require(path.stat().st_size <= 131_072, "Reviewer observations exceed their size bound.")
    return strict_json(path.read_bytes())


def plan():
    dataset = load_dataset()
    return dataset, {
        "dataset_sha256": dataset.sha256,
        "rubric_sha256": input_digest(dataset.rubric),
        "cases": len(dataset.bundle["cases"]),
        "partitions": dataset.manifest["partitions"],
        "model_calls": 0,
        "holdout": "not_created_or_consumed",
        "promotion_eligible": False,
    }
