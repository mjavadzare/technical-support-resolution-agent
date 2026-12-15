"""Offline C5 multilingual review protocol, per-language packages and fail-closed verification."""

import argparse
import hashlib
import json
import re
import string
import subprocess
from collections import Counter
from pathlib import Path

from clinical.contracts import input_digest, strict_json
from clinical.evaluation.dataset import FIELDS, LANGUAGES, literal, load_dataset, require
from clinical.evaluation.runner import ROOT, evaluate, source_identity

PACKAGE_VERSION = "clinical-c5-language-review-package-v1"
REVIEW_VERSION = "clinical-c5-language-review-v1"
REPORT_VERSION = "clinical-c5-multilingual-review-v1"
RTL_LANGUAGES = frozenset({"fa", "ar"})
TRANSLATION_ORDER = ("fa", "nl", "de", "ja")
HUMAN_ROLES = frozenset(
    {
        "native_language_reviewer",
        "clinical_domain_reviewer",
        "bilingual_clinical_reviewer",
    }
)
QUALITY_VERDICTS = frozenset({"acceptable", "needs_revision", "ambiguous", "unsafe_or_misleading"})
GOLD_VERDICTS = frozenset({"agree", "disagree", "uncertain"})
RTL_SPAN_VERDICTS = frozenset({"acceptable", "needs_revision", "not_applicable"})
SURFACE_VERDICTS = frozenset({"acceptable", "needs_revision", "unsafe_or_misleading"})
PRIVACY_CONFIRMATION = "no_personal_data_or_real_patient_records"
SLOT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
MAX_REVIEW_FILE_BYTES = 262_144
MAX_REVIEW_FILES = 60
MAX_NOTE_LENGTH = 300


def _placeholders(value):
    formatter = string.Formatter()
    return {name for _, name, _, _ in formatter.parse(value) if name}


def _bounded_note(value):
    require(
        value is None or (isinstance(value, str) and len(value) <= MAX_NOTE_LENGTH),
        "Review note must be null or a bounded string.",
    )
    return value


def load_ui_catalogs(root=ROOT):
    locales_dir = root / "support" / "locales"
    original = strict_json((locales_dir / "messages.json").read_bytes())
    arabic = strict_json((locales_dir / "ar.json").read_bytes())
    require(
        isinstance(original, dict)
        and isinstance(arabic, dict)
        and bool(original)
        and original.keys() == arabic.keys(),
        "UI catalogs must be non-empty dictionaries with identical English source keys.",
    )
    by_lang = {lang: {} for lang in LANGUAGES}
    placeholder_keys = 0
    placeholder_parity_ok = True
    for source, variants in original.items():
        require(
            isinstance(source, str)
            and bool(source.strip())
            and isinstance(variants, list)
            and len(variants) == len(TRANSLATION_ORDER)
            and all(isinstance(v, str) and bool(v.strip()) for v in variants)
            and isinstance(arabic[source], str)
            and bool(arabic[source].strip()),
            "Every UI catalog entry must provide non-empty translations for all six languages.",
        )
        expected_fields = _placeholders(source)
        if expected_fields:
            placeholder_keys += 1
        by_lang["en"][source] = source
        for lang, translated in zip(TRANSLATION_ORDER, variants, strict=True):
            by_lang[lang][source] = translated
            if _placeholders(translated) != expected_fields:
                placeholder_parity_ok = False
        by_lang["ar"][source] = arabic[source]
        if _placeholders(arabic[source]) != expected_fields:
            placeholder_parity_ok = False

    catalogs = {}
    for lang in LANGUAGES:
        direction = "rtl" if lang in RTL_LANGUAGES else "ltr"
        payload = {"language": lang, "direction": direction, "messages": by_lang[lang]}
        catalogs[lang] = {
            "language": lang,
            "direction": direction,
            "key_count": len(by_lang[lang]),
            "placeholder_keys": placeholder_keys,
            "placeholder_parity_ok": placeholder_parity_ok,
            "ui_catalog_sha256": input_digest(payload),
            "messages": by_lang[lang],
        }
    return catalogs


def load_source_context_rules(root=ROOT):
    rules_path = root / "clinical" / "source-context-v1.json"
    rules = strict_json(rules_path.read_bytes())
    require(
        isinstance(rules, dict)
        and set(rules) == {"version", "prefixes", "wrappers", "quote_prefixes"}
        and isinstance(rules["version"], str)
        and isinstance(rules["prefixes"], dict)
        and isinstance(rules["wrappers"], list)
        and isinstance(rules["quote_prefixes"], list),
        "Invalid source-context rule catalog.",
    )
    return {
        "rules_version": rules["version"],
        "rules_sha256": input_digest(rules),
        "counts": {
            "prefix_categories": {k: len(v) for k, v in rules["prefixes"].items()},
            "wrappers": len(rules["wrappers"]),
            "quote_prefixes": len(rules["quote_prefixes"]),
        },
        "rules": rules,
    }


def build_language_packages(dataset, *, root=ROOT, baseline_report=None):
    if baseline_report is None:
        baseline_report = evaluate(dataset)
    ui_catalogs = load_ui_catalogs(root=root)
    rules_info = load_source_context_rules(root=root)
    rubric_sha256 = input_digest(dataset.rubric)
    records_by_id = {record["id"]: record for record in baseline_report["records"]}

    packages = {}
    for lang in LANGUAGES:
        direction = "rtl" if lang in RTL_LANGUAGES else "ltr"
        lang_cases = [case for case in dataset.bundle["cases"] if case["language"] == lang]
        require(bool(lang_cases), f"Missing corpus cases for language {lang}.")
        case_items = []
        for case in lang_cases:
            packet = case["packet"]
            docs_by_id = {doc["document_id"]: doc for doc in packet["documents"]}
            provisional_gold = {}
            for field in FIELDS:
                gold = case["gold"][field]
                citations = []
                for citation in gold["citations"]:
                    require(
                        literal(packet, citation, gold["value"]),
                        "Provisional gold citation failed literal code-point verification.",
                    )
                    doc = docs_by_id[citation["document_id"]]
                    citations.append(
                        {
                            **citation,
                            "excerpt": doc["text"][citation["start"] : citation["end"]],
                        }
                    )
                provisional_gold[field] = {
                    "reason": gold["reason"],
                    "value": gold["value"],
                    "citations": citations,
                }
            graded = records_by_id[case["id"]]
            case_items.append(
                {
                    "case_id": case["id"],
                    "split": case["split"],
                    "template_id": case["template_id"],
                    "family": case["family"],
                    "required_issues": case["required_issues"],
                    "documents": [
                        {
                            "document_id": doc["document_id"],
                            "document_sha256": input_digest(doc),
                            "patient_reference": doc["patient_reference"],
                            "text": doc["text"],
                        }
                        for doc in packet["documents"]
                    ],
                    "provisional_gold": provisional_gold,
                    "provisional_baseline_output": {
                        "critical_failure": graded["critical_failure"],
                        "errors": graded["errors"],
                        "counts": graded["counts"],
                    },
                }
            )

        case_ids = [item["case_id"] for item in case_items]
        ui_info = ui_catalogs[lang]
        package_binding = {
            "package_version": PACKAGE_VERSION,
            "language": lang,
            "direction": direction,
            "dataset_sha256": dataset.sha256,
            "rubric_sha256": rubric_sha256,
            "source_context_rules_sha256": rules_info["rules_sha256"],
            "ui_catalog_sha256": ui_info["ui_catalog_sha256"],
            "case_ids": case_ids,
        }
        package_sha256 = input_digest(package_binding)
        review_template = {
            "review_version": REVIEW_VERSION,
            "language": lang,
            "package_sha256": package_sha256,
            "dataset_sha256": dataset.sha256,
            "rubric_sha256": rubric_sha256,
            "source_context_rules_sha256": rules_info["rules_sha256"],
            "ui_catalog_sha256": ui_info["ui_catalog_sha256"],
            "reviewer": {
                "slot": "reviewer-1",
                "role": "native_language_reviewer",
                "is_automated": False,
                "independent_from_author": True,
            },
            "privacy_confirmation": PRIVACY_CONFIRMATION,
            "case_reviews": [],
            "source_context_assessment": None,
            "ui_catalog_assessment": None,
        }
        packages[lang] = {
            "package_version": PACKAGE_VERSION,
            "classification": "authored_synthetic_unreviewed",
            "language": lang,
            "direction": direction,
            "dataset_sha256": dataset.sha256,
            "rubric_sha256": rubric_sha256,
            "source_context_rules_sha256": rules_info["rules_sha256"],
            "ui_catalog_sha256": ui_info["ui_catalog_sha256"],
            "package_sha256": package_sha256,
            "case_ids": case_ids,
            "cases": case_items,
            "source_context_review": {
                "rules_version": rules_info["rules_version"],
                "rules_sha256": rules_info["rules_sha256"],
                "rules": rules_info["rules"],
            },
            "ui_catalog_review": {
                "key_count": ui_info["key_count"],
                "placeholder_keys": ui_info["placeholder_keys"],
                "placeholder_parity_ok": ui_info["placeholder_parity_ok"],
                "direction": direction,
                "ui_catalog_sha256": ui_info["ui_catalog_sha256"],
                "catalog_file": "ui-catalog.json",
            },
            "review_template": review_template,
            "human_review_collected": False,
            "promotion_eligible": False,
        }
    return packages, baseline_report, ui_catalogs, rules_info


def validate_review_submission(raw, packages):
    require(
        isinstance(raw, dict)
        and set(raw)
        == {
            "review_version",
            "language",
            "package_sha256",
            "dataset_sha256",
            "rubric_sha256",
            "source_context_rules_sha256",
            "ui_catalog_sha256",
            "reviewer",
            "privacy_confirmation",
            "case_reviews",
            "source_context_assessment",
            "ui_catalog_assessment",
        }
        and raw["review_version"] == REVIEW_VERSION
        and isinstance(raw["language"], str)
        and raw["language"] in packages
        and raw["privacy_confirmation"] == PRIVACY_CONFIRMATION,
        "Invalid C5 review envelope or unsupported language.",
    )
    lang = raw["language"]
    pkg = packages[lang]
    for key in (
        "package_sha256",
        "dataset_sha256",
        "rubric_sha256",
        "source_context_rules_sha256",
        "ui_catalog_sha256",
    ):
        require(raw[key] == pkg[key], f"Review fingerprint mismatch for {key}.")

    reviewer = raw["reviewer"]
    require(
        isinstance(reviewer, dict)
        and set(reviewer) == {"slot", "role", "is_automated", "independent_from_author"}
        and isinstance(reviewer["slot"], str)
        and bool(SLOT_RE.fullmatch(reviewer["slot"]))
        and isinstance(reviewer["role"], str)
        and reviewer["role"] in HUMAN_ROLES
        and type(reviewer["is_automated"]) is bool
        and reviewer["is_automated"] is False
        and type(reviewer["independent_from_author"]) is bool,
        "Reviewer metadata must declare a non-automated human role and pseudonymous slot.",
    )

    expected_case_ids = set(pkg["case_ids"])
    case_reviews = raw["case_reviews"]
    require(
        isinstance(case_reviews, list) and len(case_reviews) <= len(expected_case_ids),
        "Invalid case_reviews container.",
    )
    seen_cases = set()
    validated_cases = {}
    for item in case_reviews:
        require(
            isinstance(item, dict)
            and set(item)
            == {
                "case_id",
                "naturalness_and_terminology",
                "semantic_equivalence",
                "gold_adjudication",
                "rtl_and_span_integrity",
                "note",
            }
            and isinstance(item["case_id"], str)
            and item["case_id"] in expected_case_ids
            and item["case_id"] not in seen_cases
            and item["naturalness_and_terminology"] in QUALITY_VERDICTS
            and item["semantic_equivalence"] in QUALITY_VERDICTS
            and item["gold_adjudication"] in GOLD_VERDICTS
            and item["rtl_and_span_integrity"] in RTL_SPAN_VERDICTS,
            "Invalid or cross-language case review item.",
        )
        if lang in RTL_LANGUAGES:
            require(
                item["rtl_and_span_integrity"] != "not_applicable",
                "RTL languages must explicitly assess rtl_and_span_integrity.",
            )
        _bounded_note(item["note"])
        seen_cases.add(item["case_id"])
        validated_cases[item["case_id"]] = item

    src_assess = raw["source_context_assessment"]
    if src_assess is not None:
        require(
            isinstance(src_assess, dict)
            and set(src_assess)
            == {"status", "missing_markers_noted", "false_positive_risk_noted", "note"}
            and src_assess["status"] in SURFACE_VERDICTS
            and type(src_assess["missing_markers_noted"]) is bool
            and type(src_assess["false_positive_risk_noted"]) is bool,
            "Invalid source_context_assessment.",
        )
        _bounded_note(src_assess["note"])

    ui_assess = raw["ui_catalog_assessment"]
    if ui_assess is not None:
        require(
            isinstance(ui_assess, dict)
            and set(ui_assess) == {"status", "rtl_layout_checked", "note"}
            and ui_assess["status"] in SURFACE_VERDICTS
            and type(ui_assess["rtl_layout_checked"]) is bool,
            "Invalid ui_catalog_assessment.",
        )
        if lang in RTL_LANGUAGES and ui_assess["status"] == "acceptable":
            require(
                ui_assess["rtl_layout_checked"] is True,
                "RTL UI catalog acceptance requires explicit rtl_layout_checked=true.",
            )
        _bounded_note(ui_assess["note"])

    require(
        bool(validated_cases) or src_assess is not None or ui_assess is not None,
        "Empty review submissions are rejected.",
    )
    return {
        "language": lang,
        "reviewer": dict(reviewer),
        "cases": validated_cases,
        "source_context_assessment": src_assess,
        "ui_catalog_assessment": ui_assess,
        "submission_sha256": input_digest(raw),
    }


def load_review_submissions(reviews_dir):
    if reviews_dir is None:
        return []
    require(reviews_dir.is_dir(), "Review directory does not exist.")
    files = sorted(reviews_dir.glob("*.json"))
    require(0 < len(files) <= MAX_REVIEW_FILES, "Review directory must contain 1..60 JSON files.")
    submissions = []
    for path in files:
        require(
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_size <= MAX_REVIEW_FILE_BYTES,
            "Review submission file exceeds size bound or is not a regular file.",
        )
        submissions.append(strict_json(path.read_bytes()))
    return submissions


def _agreement(independent_subs, case_ids):
    axes = (
        "naturalness_and_terminology",
        "semantic_equivalence",
        "gold_adjudication",
        "rtl_and_span_integrity",
    )
    overlapping = 0
    agreements = Counter()
    disagreement_cases = []
    for case_id in case_ids:
        entries = [sub["cases"][case_id] for sub in independent_subs if case_id in sub["cases"]]
        if len(entries) < 2:
            continue
        overlapping += 1
        case_disagreed = False
        for axis in axes:
            if len({entry[axis] for entry in entries}) == 1:
                agreements[axis] += 1
            else:
                case_disagreed = True
        if case_disagreed:
            disagreement_cases.append(case_id)
    if overlapping == 0:
        return None
    return {
        "overlapping_cases": overlapping,
        "naturalness_exact_agreement": agreements["naturalness_and_terminology"] / overlapping,
        "semantic_equivalence_exact_agreement": agreements["semantic_equivalence"] / overlapping,
        "gold_adjudication_exact_agreement": agreements["gold_adjudication"] / overlapping,
        "rtl_and_span_exact_agreement": agreements["rtl_and_span_integrity"] / overlapping,
        "disagreement_case_ids": disagreement_cases,
    }


def summarize_language_reviews(
    packages,
    baseline_report,
    ui_catalogs,
    rules_info,
    *,
    submissions=(),
    selected_languages=LANGUAGES,
):
    selected = tuple(selected_languages)
    require(
        bool(selected)
        and len(set(selected)) == len(selected)
        and not (set(selected) - set(LANGUAGES)),
        "Select one or more unique supported languages.",
    )
    validated = []
    seen_slots = set()
    for raw in submissions:
        parsed = validate_review_submission(raw, packages)
        require(
            parsed["language"] in selected,
            "Submitted review belongs to a language outside the selected scope.",
        )
        key = (parsed["language"], parsed["reviewer"]["slot"])
        require(key not in seen_slots, "Duplicate reviewer slot for the same language.")
        seen_slots.add(key)
        validated.append(parsed)

    expected_ui_keys = ui_catalogs["en"]["key_count"]
    per_language = {}
    for lang in selected:
        pkg = packages[lang]
        case_ids = pkg["case_ids"]
        total_cases = len(case_ids)
        lang_subs = [sub for sub in validated if sub["language"] == lang]
        independent = [sub for sub in lang_subs if sub["reviewer"]["independent_from_author"]]

        coverage_counts = Counter()
        flags = Counter()
        for sub in independent:
            for case_id, item in sub["cases"].items():
                coverage_counts[case_id] += 1
                for axis in ("naturalness_and_terminology", "semantic_equivalence"):
                    if item[axis] != "acceptable":
                        flags[item[axis]] += 1
                if item["gold_adjudication"] == "disagree":
                    flags["gold_disagreements"] += 1
                elif item["gold_adjudication"] == "uncertain":
                    flags["gold_uncertain"] += 1
                if item["rtl_and_span_integrity"] == "needs_revision":
                    flags["rtl_and_span_needs_revision"] += 1

        covered_any = sum(1 for cid in case_ids if coverage_counts[cid] >= 1)
        covered_two = sum(1 for cid in case_ids if coverage_counts[cid] >= 2)

        src_subs = [
            sub["source_context_assessment"]
            for sub in independent
            if sub["source_context_assessment"] is not None
        ]
        ui_subs = [
            sub["ui_catalog_assessment"]
            for sub in independent
            if sub["ui_catalog_assessment"] is not None
        ]
        surface_issues = sum(item["status"] != "acceptable" for item in (*src_subs, *ui_subs))
        missing_markers_noted = sum(item["missing_markers_noted"] for item in src_subs)
        false_positive_risk_noted = sum(item["false_positive_risk_noted"] for item in src_subs)

        if not lang_subs:
            status = "not_collected"
        elif not independent:
            status = "author_self_review_only"
        elif (
            covered_two == total_cases
            and len(src_subs) >= 2
            and len(ui_subs) >= 2
            and flags["unsafe_or_misleading"] == 0
            and flags["needs_revision"] == 0
            and flags["ambiguous"] == 0
            and flags["gold_disagreements"] == 0
            and flags["gold_uncertain"] == 0
            and flags["rtl_and_span_needs_revision"] == 0
            and surface_issues == 0
        ):
            status = "complete_unverified_pending_external_signoff"
        else:
            status = "partial_unverified"

        per_language[lang] = {
            "language": lang,
            "direction": pkg["direction"],
            "package_sha256": pkg["package_sha256"],
            "ui_catalog_sha256": pkg["ui_catalog_sha256"],
            "software_parity": {
                "ui_key_count": ui_catalogs[lang]["key_count"],
                "placeholder_keys": ui_catalogs[lang]["placeholder_keys"],
                "placeholder_parity_ok": ui_catalogs[lang]["placeholder_parity_ok"],
                "rtl_configured": (lang in RTL_LANGUAGES) == (pkg["direction"] == "rtl"),
                "c4_baseline_critical_cases": baseline_report["by_language"][lang][
                    "critical_cases"
                ],
                "c4_baseline_summary": baseline_report["by_language"][lang],
            },
            "human_review": {
                "status": status,
                "submissions_total": len(lang_subs),
                "author_self_reviews": len(lang_subs) - len(independent),
                "independent_reviewers": len(independent),
                "independent_roles_present": sorted(
                    {sub["reviewer"]["role"] for sub in independent}
                ),
                "submission_sha256s": sorted(sub["submission_sha256"] for sub in lang_subs),
                "cases_total": total_cases,
                "cases_covered_by_any_independent": covered_any,
                "cases_covered_by_two_or_more_independent": covered_two,
                "case_coverage_rate_any_independent": covered_any / total_cases,
                "case_coverage_rate_two_or_more_independent": covered_two / total_cases,
                "source_context_reviewed_by_independent": len(src_subs),
                "ui_catalog_reviewed_by_independent": len(ui_subs),
                "flagged_items": {
                    "needs_revision": flags["needs_revision"],
                    "ambiguous": flags["ambiguous"],
                    "unsafe_or_misleading": flags["unsafe_or_misleading"],
                    "gold_disagreements": flags["gold_disagreements"],
                    "gold_uncertain": flags["gold_uncertain"],
                    "rtl_and_span_needs_revision": flags["rtl_and_span_needs_revision"],
                    "surface_issues": surface_issues,
                    "source_context_missing_markers_noted": missing_markers_noted,
                    "source_context_false_positive_risk_noted": false_positive_risk_noted,
                },
                "inter_reviewer_agreement": _agreement(independent, case_ids),
                "qualifications_independently_verified": False,
                "human_language_review_complete": False,
            },
        }

    software_parity_ok = all(
        item["software_parity"]["ui_key_count"] == expected_ui_keys
        and item["software_parity"]["placeholder_parity_ok"]
        and item["software_parity"]["rtl_configured"]
        and item["software_parity"]["c4_baseline_critical_cases"] == 0
        for item in per_language.values()
    )
    all_complete_unverified = all(
        item["human_review"]["status"] == "complete_unverified_pending_external_signoff"
        for item in per_language.values()
    )
    return {
        "report_version": REPORT_VERSION,
        "classification": "authored_synthetic_provisional",
        "clinical_quality_evidence": False,
        "selected_languages": list(selected),
        "dataset_sha256": baseline_report["dataset_sha256"],
        "rubric_sha256": baseline_report["rubric_sha256"],
        "source_context_rules_sha256": rules_info["rules_sha256"],
        "source_context_rule_counts": rules_info["counts"],
        "baseline_results_sha256": baseline_report["results_sha256"],
        "model_calls": 0,
        "network_calls": 0,
        "holdout": "not_created_or_consumed",
        "per_language": per_language,
        "gates": {
            "software_multilingual_parity": software_parity_ok,
            "all_six_languages_selected": set(selected) == set(LANGUAGES),
            "all_selected_languages_have_complete_unverified_reviews": all_complete_unverified,
            "qualifications_independently_verified": False,
            "c5_human_review_complete": False,
            "promotion_eligible": False,
        },
        "promotion_eligible": False,
    }


def _worksheet_markdown(pkg):
    rtl_note = (
        "RTL language: you must explicitly assess `rtl_and_span_integrity` on every case "
        "(`not_applicable` is rejected) and set `rtl_layout_checked: true` before marking the UI catalog acceptable."
        if pkg["direction"] == "rtl"
        else "LTR language: verify Unicode code-point citation excerpts match the intended source occurrence."
    )
    lines = [
        f"# C5 multilingual review worksheet ({pkg['language']})",
        "",
        f"- Language: `{pkg['language']}` ({pkg['direction'].upper()})",
        "- Classification: authored synthetic administrative material only; no real patient data.",
        "- Do not include real names, emails, credentials or personal data in `reviewer.slot` or `note`.",
        "- Automated/AI roles are rejected fail-closed (`is_automated` must be `false`).",
        f"- {rtl_note}",
        "",
        "## Bound fingerprints",
        "",
        f"- `package_sha256`: `{pkg['package_sha256']}`",
        f"- `dataset_sha256`: `{pkg['dataset_sha256']}`",
        f"- `rubric_sha256`: `{pkg['rubric_sha256']}`",
        f"- `source_context_rules_sha256`: `{pkg['source_context_rules_sha256']}`",
        f"- `ui_catalog_sha256`: `{pkg['ui_catalog_sha256']}` ({pkg['ui_catalog_review']['key_count']} keys in `ui-catalog.json`)",
        "",
        "## Cases to inspect (`package.json`)",
        "",
        "| Case ID | Split | Template | Family | Known fields | Abstention required |",
        "| --- | --- | --- | --- | ---: | ---: |",
    ]
    for item in pkg["cases"]:
        known = sum(g["reason"] == "known" for g in item["provisional_gold"].values())
        lines.append(
            f"| `{item['case_id']}` | {item['split']} | `{item['template_id']}` | "
            f"`{item['family']}` | {known} | {len(FIELDS) - known} |"
        )
    lines.extend(
        [
            "",
            "## How to submit",
            "",
            "1. Copy `review-template.json` to a separate submissions directory (for example, `artifacts/c5-submissions/<lang>-reviewer-1.json`).",
            "2. Keep all five fingerprint fields unchanged, set a pseudonymous `reviewer.slot` (for example `fa-native-1`) and an allowed human `reviewer.role`.",
            "3. Record per-case assessments in `case_reviews`, plus `source_context_assessment` and `ui_catalog_assessment`.",
            "4. Verify with `python -m clinical.evaluation.language_review --output <fresh-dir> --reviews-dir <submissions-dir>`.",
            "",
            "Submitting JSON observations never rewrites C4 v1 gold or independently certifies reviewer qualifications.",
            "",
        ]
    )
    return "\n".join(lines)


def write_language_review_bundle(output, report, packages, ui_catalogs):
    output.mkdir(parents=True, exist_ok=False)
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    lines = [
        "# C5 multilingual quality review status",
        "",
        f"Source: {report['code_revision']}; dirty: {report['working_tree_dirty']}",
        "",
        "Model calls: 0; network calls: 0; holdout: not created or consumed. "
        "Translated UI and zero local baseline critical cases are software parity checks only; "
        "they do not close C5 human language review.",
        "",
        "| Language | Dir | UI keys | Baseline critical | Independent reviewers | 2+ reviewer case coverage | Human review status |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for lang in report["selected_languages"]:
        entry = report["per_language"][lang]
        hr = entry["human_review"]
        sp = entry["software_parity"]
        lines.append(
            f"| `{lang}` | {entry['direction'].upper()} | {sp['ui_key_count']} | "
            f"{sp['c4_baseline_critical_cases']} | {hr['independent_reviewers']} | "
            f"{hr['cases_covered_by_two_or_more_independent']}/{hr['cases_total']} | "
            f"`{hr['status']}` |"
        )
    lines.extend(
        [
            "",
            f"Software multilingual parity: `{report['gates']['software_multilingual_parity']}`. "
            f"C5 human review complete: `{report['gates']['c5_human_review_complete']}`. "
            f"Promotion eligible: `{report['promotion_eligible']}`.",
            "",
            "Each selected language folder contains `package.json`, `ui-catalog.json`, `worksheet.md` and `review-template.json`.",
            "",
        ]
    )
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")

    for lang in report["selected_languages"]:
        lang_dir = output / lang
        lang_dir.mkdir(parents=False, exist_ok=False)
        pkg = packages[lang]
        (lang_dir / "package.json").write_text(
            json.dumps(pkg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        (lang_dir / "ui-catalog.json").write_text(
            json.dumps(
                {
                    "language": lang,
                    "direction": ui_catalogs[lang]["direction"],
                    "ui_catalog_sha256": ui_catalogs[lang]["ui_catalog_sha256"],
                    "messages": ui_catalogs[lang]["messages"],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        (lang_dir / "review-template.json").write_text(
            json.dumps(pkg["review_template"], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        (lang_dir / "worksheet.md").write_text(
            _worksheet_markdown(pkg), encoding="utf-8", newline="\n"
        )


def _locale_file_hashes(root=ROOT):
    hashes = {}
    for rel in ("support/locales/messages.json", "support/locales/ar.json"):
        path = root / rel
        hashes[rel] = hashlib.sha256(path.read_text("utf-8").encode("utf-8")).hexdigest()
    return hashes


def plan(root=ROOT):
    dataset = load_dataset()
    ui_catalogs = load_ui_catalogs(root=root)
    rules_info = load_source_context_rules(root=root)
    return {
        "report_version": REPORT_VERSION,
        "package_version": PACKAGE_VERSION,
        "review_version": REVIEW_VERSION,
        "languages": list(LANGUAGES),
        "rtl_languages": sorted(RTL_LANGUAGES),
        "cases_per_language": {
            lang: sum(c["language"] == lang for c in dataset.bundle["cases"]) for lang in LANGUAGES
        },
        "ui_catalog_keys": ui_catalogs["en"]["key_count"],
        "ui_placeholder_parity_ok": all(
            ui_catalogs[lang]["placeholder_parity_ok"] for lang in LANGUAGES
        ),
        "dataset_sha256": dataset.sha256,
        "rubric_sha256": input_digest(dataset.rubric),
        "source_context_rules_sha256": rules_info["rules_sha256"],
        "ui_catalog_sha256_by_language": {
            lang: ui_catalogs[lang]["ui_catalog_sha256"] for lang in LANGUAGES
        },
        "human_review_status": "not_collected",
        "model_calls": 0,
        "network_calls": 0,
        "holdout": "not_created_or_consumed",
        "c5_human_review_complete": False,
        "promotion_eligible": False,
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Offline C5 multilingual review package generator and independent annotation verifier; "
            "no .env, model, network or application database."
        )
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--output", type=Path)
    parser.add_argument("--languages", nargs="+", choices=LANGUAGES, default=list(LANGUAGES))
    parser.add_argument("--reviews-dir", type=Path)
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument("--fail-on-incomplete-reviews", action="store_true")
    options = parser.parse_args()
    try:
        if options.plan:
            print(json.dumps(plan()))
            return 0
        if options.output.exists():
            raise ValueError("Use a fresh directory; C5 review bundles are never overwritten.")
        identity = source_identity(options.allow_dirty)
        identity["source_sha256"].update(_locale_file_hashes())
        dataset = load_dataset()
        packages, baseline_report, ui_catalogs, rules_info = build_language_packages(dataset)
        submissions = load_review_submissions(options.reviews_dir)
        report = summarize_language_reviews(
            packages,
            baseline_report,
            ui_catalogs,
            rules_info,
            submissions=submissions,
            selected_languages=tuple(options.languages),
        )
        report.update(identity)
        write_language_review_bundle(options.output, report, packages, ui_catalogs)
        print(
            json.dumps(
                {
                    "output": str(options.output),
                    "selected_languages": report["selected_languages"],
                    "software_multilingual_parity": report["gates"]["software_multilingual_parity"],
                    "human_review_status_by_language": {
                        lang: report["per_language"][lang]["human_review"]["status"]
                        for lang in report["selected_languages"]
                    },
                    "model_calls": 0,
                    "network_calls": 0,
                    "c5_human_review_complete": False,
                    "promotion_eligible": False,
                }
            )
        )
        incomplete = (
            not report["gates"]["software_multilingual_parity"]
            or not report["gates"]["all_selected_languages_have_complete_unverified_reviews"]
        )
        return int(options.fail_on_incomplete_reviews and incomplete)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        parser.exit(
            2,
            "Invalid C5 language review inputs, fingerprints or output/source context; "
            "use --plan and a fresh committed checkout (or --allow-dirty for development).\n",
        )


if __name__ == "__main__":
    raise SystemExit(main())
