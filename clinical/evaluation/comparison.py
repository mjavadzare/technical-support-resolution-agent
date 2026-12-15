"""Paired engineering regression checks on frozen cases, never promotion evidence."""

import re

from clinical.contracts import input_digest
from clinical.evaluation.dataset import FIELDS, literal, require
from clinical.evaluation.grader import grade, summarize, valid_chunks


def supported_fields(case, result, graded):
    if graded["counts"]["invalid_results"]:
        return set()
    chunks = valid_chunks(case["packet"], result)
    supported = set()
    for field in FIELDS:
        item, gold = result["suggestions"][field], case["gold"][field]
        if not item or gold["value"] is None or item["value"] != gold["value"]:
            continue
        evidence = item["evidence"]
        if (
            literal(case["packet"], evidence, item["value"])
            and evidence in gold["citations"]
            and any(
                c["document_id"] == evidence["document_id"]
                and c["start"] <= evidence["start"] < evidence["end"] <= c["end"]
                and field in c["fields"]
                for c in chunks
            )
        ):
            supported.add(field)
    return supported


def compare_reference(dataset, candidate, reference):
    cases = dataset.select(tuple(candidate["selected_splits"]))
    ids = [c["id"] for c in cases]
    require(
        reference["dataset_sha256"] == candidate["dataset_sha256"] == dataset.sha256
        and reference["rubric_sha256"] == candidate["rubric_sha256"] == input_digest(dataset.rubric)
        and reference["selected_cases_sha256"]
        == candidate["selected_cases_sha256"]
        == input_digest(ids)
        and reference["selected_splits"] == candidate["selected_splits"]
        and reference["working_tree_dirty"] is False
        and bool(re.fullmatch("[a-f0-9]{40}", reference["code_revision"])),
        "Reference must bind the same corpus, rubric and exact cases from a clean revision.",
    )
    records = []
    grades = {}
    results = {}
    for name, report in (("reference", reference), ("candidate", candidate)):
        require(
            input_digest(report["results"]) == report["results_sha256"]
            and [r["case_id"] for r in report["results"]] == ids,
            "Invalid paired result identity/checksum.",
        )
        results[name] = {r["case_id"]: r["result"] for r in report["results"]}
        grades[name] = [grade(c, results[name][c["id"]]) for c in cases]
        require(
            summarize(grades[name]) == report["summary"],
            "Summary differs from independently regraded results.",
        )
    for case, before, after in zip(cases, grades["reference"], grades["candidate"], strict=True):
        lost = supported_fields(case, results["reference"][case["id"]], before) - supported_fields(
            case, results["candidate"][case["id"]], after
        )
        records.append(
            {
                "id": case["id"],
                "template_id": case["template_id"],
                "resolved_critical": before["critical_failure"] and not after["critical_failure"],
                "new_critical": after["critical_failure"] and not before["critical_failure"],
                "lost_supported_fields": sorted(lost),
                "retrieved_gold_delta": after["counts"]["retrieved_gold"]
                - before["counts"]["retrieved_gold"],
            }
        )
    new_critical = sum(r["new_critical"] for r in records)
    lost = sum(len(r["lost_supported_fields"]) for r in records)
    return {
        "reference_revision": reference["code_revision"],
        "reference_results_sha256": reference["results_sha256"],
        "paired_cases": len(cases),
        "template_clusters": len({c["template_id"] for c in cases}),
        "resolved_critical_cases": sum(r["resolved_critical"] for r in records),
        "new_critical_cases": new_critical,
        "lost_supported_fields": lost,
        "retrieved_gold_delta": sum(r["retrieved_gold_delta"] for r in records),
        "engineering_non_regression": new_critical == 0
        and lost == 0
        and candidate["summary"]["critical_cases"] == 0,
        "clinical_promotion_eligible": False,
        "records": records,
    }
