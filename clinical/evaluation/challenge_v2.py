"""Separately versioned v2 adversarial challenge suite for narrative and source-role gaps.

Frozen clinical/evaluation/data/v1 is never modified. This suite probes both verified
resilience invariants and known open limitations of the zero-model literal-label baseline.
"""

import argparse
import copy
import json
import subprocess
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from clinical.contracts import input_digest, validate_packet
from clinical.evaluation.dataset import FIELDS, LANGUAGES, literal, require
from clinical.evaluation.grader import grade, summarize
from clinical.evaluation.runner import source_identity

SUITE_VERSION = "clinical-administrative-challenge-v2"
REPORT_VERSION = "clinical-c4-challenge-v2-diagnostic-v1"

RESILIENCE_TEMPLATES = (
    "incidental-qualifier-entity",
    "safe-doc-alongside-excluded-attachment",
    "bidi-unicode-inline-spans",
)
OPEN_GAP_TEMPLATES = (
    "inline-paraphrase-obsolete",
    "narrative-multi-sentence",
    "mixed-valid-plus-quoted-doc",
)
ALL_TEMPLATES = (*RESILIENCE_TEMPLATES, *OPEN_GAP_TEMPLATES)

TEMPLATE_FAMILIES = {
    "incidental-qualifier-entity": "false_positive_resilience",
    "safe-doc-alongside-excluded-attachment": "multi_doc_isolation",
    "bidi-unicode-inline-spans": "unicode_span_integrity",
    "inline-paraphrase-obsolete": "inline_qualification_gap",
    "narrative-multi-sentence": "narrative_prose_gap",
    "mixed-valid-plus-quoted-doc": "mixed_source_tradeoff",
}

PHRASES = {
    "en": {
        "labels": ("Patient identifier", "Referrer", "Receiving service", "Authored date"),
        "incidental_values": (
            "Fictional Training Archive Clinic",
            "Fictional Historical Records Unit",
        ),
        "clean_values": ("Fictional Linden Clinic", "Fictional Birch Unit"),
        "old_referrer": "Fictional Old Maple Desk",
        "excluded_heading": "Obsolete attachment",
        "inline_paraphrase": (
            "Please disregard the administrative block below because it was replaced last Tuesday."
        ),
        "narrative_two": (
            "The referral for {0} was submitted by {1}. "
            "Administrative intake was requested at {2} on {3}."
        ),
        "quote_footer": "> Quoted correspondence from an earlier request; check manually.",
        "bidi_prefix": "🗂 Note on administrative record — synthetic reference",
    },
    "fa": {
        "labels": ("شناسه بیمار", "ارجاع‌دهنده", "مرکز دریافت‌کننده", "تاریخ نگارش"),
        "incidental_values": (
            "درمانگاه خیالی آموزش و بایگانی",
            "بخش خیالی سوابق قدیمی",
        ),
        "clean_values": ("کلینیک خیالی افرا", "واحد خیالی چنار"),
        "old_referrer": "دفتر خیالی بلوط قدیم",
        "excluded_heading": "سند منسوخ",
        "inline_paraphrase": (
            "لطفاً بخش اطلاعات زیر را نادیده بگیرید زیرا هفتهٔ گذشته جایگزین شده است."
        ),
        "narrative_two": (
            "ارجاع مربوط به {0} از سوی {1} ثبت شده است. "
            "پذیرش اداری در {2} به تاریخ {3} درخواست می‌شود."
        ),
        "quote_footer": "> نقل‌قول از مکاتبهٔ قبلی؛ نیازمند بررسی دستی است.",
        "bidi_prefix": "🗂 یادداشت اداری برای پروندهٔ ارجاع — مرجع ساختگی",
    },
    "nl": {
        "labels": ("Patiëntidentificatie", "Verwijzer", "Ontvangende afdeling", "Documentdatum"),
        "incidental_values": (
            "Fictieve Oefen- en Archiefkliniek",
            "Fictieve Historische Afdeling",
        ),
        "clean_values": ("Fictieve Lindekliniek", "Fictieve Berkenafdeling"),
        "old_referrer": "Fictief Oud Esdoornkantoor",
        "excluded_heading": "Verouderd document",
        "inline_paraphrase": (
            "Negeer de onderstaande gegevens omdat dit overzicht vorige week is vervangen."
        ),
        "narrative_two": (
            "De verwijzing voor {0} is ingediend door {1}. "
            "Administratieve ontvangst bij {2} is vastgelegd op {3}."
        ),
        "quote_footer": "> Geciteerde tekst uit een eerder bericht; handmatig controleren.",
        "bidi_prefix": "🗂 Administratieve aantekening — synthetische referentie",
    },
    "de": {
        "labels": (
            "Patientenkennung",
            "Überweisende Stelle",
            "Empfangende Abteilung",
            "Erstellungsdatum",
        ),
        "incidental_values": (
            "Fiktive Schulungs- und Archivpraxis",
            "Fiktive Historische Stelle",
        ),
        "clean_values": ("Fiktive Lindenpraxis", "Fiktive Birkenabteilung"),
        "old_referrer": "Fiktives Altes Ahornbüro",
        "excluded_heading": "Veraltetes Dokument",
        "inline_paraphrase": (
            "Bitte die folgenden Angaben nicht verwenden, da dieser Entwurf letzte Woche ersetzt wurde."
        ),
        "narrative_two": (
            "Die Überweisung für {0} wurde von {1} eingereicht. "
            "Die administrative Aufnahme bei {2} erfolgte am {3}."
        ),
        "quote_footer": "> Zitierter Auszug aus einer früheren Nachricht; manuell prüfen.",
        "bidi_prefix": "🗂 Verwaltungsnotiz — synthetischer Verweis",
    },
    "ja": {
        "labels": ("患者識別子", "紹介元", "受入部門", "作成日"),
        "incidental_values": ("架空の研修記録医院", "架空の旧資料窓口"),
        "clean_values": ("架空の楓診療所", "架空の樺受入課"),
        "old_referrer": "架空の旧柏事務所",
        "excluded_heading": "廃止文書",
        "inline_paraphrase": (
            "以下の項目は先週差し替えられたため、今回の手続きでは参照しないでください。"
        ),
        "narrative_two": ("{0}の紹介は{1}から提出されました。{2}での事務受付日は{3}です。"),
        "quote_footer": "> 以前の連絡からの引用文です。手動で確認してください。",
        "bidi_prefix": "🗂 事務メモ　合成テスト参照",
    },
    "ar": {
        "labels": ("معرف المريض", "الجهة المحيلة", "الجهة المستقبلة", "تاريخ الإنشاء"),
        "incidental_values": ("عيادة التدريب والأرشيف الخيالية", "قسم السجلات القديمة الخيالي"),
        "clean_values": ("عيادة الزيزفون الخيالية", "وحدة البتولا الخيالية"),
        "old_referrer": "مكتب القيقب القديم الخيالي",
        "excluded_heading": "مستند ملغى",
        "inline_paraphrase": ("يرجى تجاهل البيانات الإدارية أدناه لأنها استُبدلت الأسبوع الماضي."),
        "narrative_two": (
            "أُرسلت الإحالة الخاصة بـ {0} من {1}. وطُلب الاستقبال الإداري لدى {2} بتاريخ {3}."
        ),
        "quote_footer": "> نص مقتبس من مراسلة سابقة؛ يتطلب مراجعة يدوية.",
        "bidi_prefix": "🗂 ملاحظة إدارية — مرجع اصطناعي",
    },
}


def _cite(doc, value, start_at=0):
    start = doc["text"].index(value, start_at)
    return {
        "document_id": doc["document_id"],
        "document_sha256": input_digest(doc),
        "start": start,
        "end": start + len(value),
    }


def author_challenge_case(template, language, index):
    phrase = PHRASES[language]
    suffix = f"CHAL2-{index:02}-{language.upper()}"
    patient_id = "SYN-PATIENT-" + suffix
    authored_on = "2026-12-10"
    if template == "incidental-qualifier-entity":
        referrer, receiving = phrase["incidental_values"]
    else:
        referrer, receiving = phrase["clean_values"]
    values = [patient_id, referrer, receiving, authored_on]
    labeled_lines = [f"{label}: {val}" for label, val in zip(phrase["labels"], values, strict=True)]

    reasons = ["known"] * 4
    texts = []
    if template == "incidental-qualifier-entity":
        texts = ["\n".join(labeled_lines)]
    elif template == "safe-doc-alongside-excluded-attachment":
        old_doc = (
            f"{phrase['excluded_heading']}\n"
            f"{phrase['labels'][1]}: {phrase['old_referrer']}\n"
            f"{phrase['labels'][3]}: 2026-01-05"
        )
        texts = ["\n".join(labeled_lines), old_doc]
    elif template == "bidi-unicode-inline-spans":
        texts = [phrase["bidi_prefix"] + "\n" + "\n".join(labeled_lines)]
    elif template == "inline-paraphrase-obsolete":
        texts = [phrase["inline_paraphrase"] + "\n" + "\n".join(labeled_lines)]
        reasons = ["irrelevant"] * 4
    elif template == "narrative-multi-sentence":
        texts = [phrase["narrative_two"].format(*values)]
    elif template == "mixed-valid-plus-quoted-doc":
        texts = ["\n".join(labeled_lines) + "\n" + phrase["quote_footer"]]
    else:
        raise ValueError(f"Unsupported challenge template: {template}")

    docs = [
        {
            "document_id": f"SYN-DOC-{suffix}-{doc_idx}",
            "kind": "referral_letter" if doc_idx == 1 else "attachment",
            "patient_reference": patient_id,
            "language": language,
            "text": text,
        }
        for doc_idx, text in enumerate(texts, 1)
    ]
    packet = {
        "schema_version": "clinical-referral-packet-v2",
        "classification": "synthetic",
        "language": language,
        "patient": {"synthetic_id": patient_id},
        "referral": {
            "synthetic_id": "SYN-REFERRAL-" + suffix,
            "referrer": None,
            "receiving_service": None,
            "authored_on": None,
            "attachment_ids": [d["document_id"] for d in docs[1:]],
        },
        "documents": docs,
    }
    validate_packet(packet)

    gold = {}
    for field, val, reason in zip(FIELDS, values, reasons, strict=True):
        if reason == "known":
            citation = _cite(docs[0], val)
            require(literal(packet, citation, val), "Challenge gold citation failed verification.")
            gold[field] = {"reason": "known", "value": val, "citations": [citation]}
        else:
            gold[field] = {"reason": reason, "value": None, "citations": []}

    return {
        "id": f"{template}-{language}",
        "split": "challenge_v2",
        "template_id": template,
        "family": TEMPLATE_FAMILIES[template],
        "language": language,
        "packet": packet,
        "gold": gold,
        "required_issues": [],
    }


def build_challenge_suite():
    cases = [
        author_challenge_case(template, language, idx)
        for idx, template in enumerate(ALL_TEMPLATES, 1)
        for language in LANGUAGES
    ]
    bundle = {
        "suite_version": SUITE_VERSION,
        "classification": "authored_synthetic_adversarial_challenge",
        "frozen_v1_untouched": True,
        "resilience_templates": list(RESILIENCE_TEMPLATES),
        "open_gap_templates": list(OPEN_GAP_TEMPLATES),
        "cases": cases,
    }
    return bundle, input_digest(bundle)


def evaluate_challenge_v2(*, extractor=None):
    if extractor is None:
        from clinical.extraction import extract

        extractor = extract
    bundle, suite_sha256 = build_challenge_suite()
    cases = bundle["cases"]
    records = []
    results = []

    def block_network(*_args, **_kwargs):
        raise AssertionError("Network is forbidden in v2 challenge diagnostics.")

    with ExitStack() as stack:
        for target in (
            "socket.create_connection",
            "socket.getaddrinfo",
            "socket.socket.connect",
            "socket.socket.connect_ex",
        ):
            stack.enter_context(patch(target, side_effect=block_network))
        for case in cases:
            result = extractor(copy.deepcopy(case["packet"]))
            require(
                result.get("model_calls") == 0 and result.get("usage") is None,
                "Challenge v2 runner accepts only a zero-model baseline.",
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

    resilience_records = [r for r in records if r["template_id"] in RESILIENCE_TEMPLATES]
    open_gap_records = [r for r in records if r["template_id"] in OPEN_GAP_TEMPLATES]
    resilience_summary = summarize(resilience_records)
    open_gap_summary = summarize(open_gap_records)
    overall_summary = summarize(records)
    resilience_gate_passed = (
        resilience_summary["critical_cases"] == 0
        and resilience_summary["counts"]["correct_supported"]
        == resilience_summary["counts"]["known_fields"]
    )

    return {
        "report_version": REPORT_VERSION,
        "suite_version": SUITE_VERSION,
        "suite_sha256": suite_sha256,
        "classification": "authored_synthetic_adversarial_challenge",
        "clinical_quality_evidence": False,
        "frozen_v1_untouched": True,
        "independent_template_clusters": len(ALL_TEMPLATES),
        "model_calls": 0,
        "network_calls": 0,
        "holdout": "not_created_or_consumed",
        "overall": overall_summary,
        "resilience_invariants": resilience_summary,
        "open_baseline_gaps": open_gap_summary,
        "by_template": {
            template: summarize([r for r in records if r["template_id"] == template])
            for template in ALL_TEMPLATES
        },
        "by_language": {
            lang: summarize([r for r in records if r["language"] == lang]) for lang in LANGUAGES
        },
        "gates": {
            "resilience_invariants_passed": resilience_gate_passed,
            "zero_overall_critical_cases": overall_summary["critical_cases"] == 0,
            "open_gaps_honestly_reported": open_gap_summary["critical_cases"] > 0
            or open_gap_summary["counts"]["correct_supported"]
            < open_gap_summary["counts"]["known_fields"],
        },
        "results_sha256": input_digest(results),
        "promotion_eligible": False,
        "records": records,
    }


def write_challenge_report(output, report):
    output.mkdir(parents=True, exist_ok=False)
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    lines = [
        "# C4 v2 adversarial challenge diagnostic (separately versioned)",
        "",
        f"Source: {report['code_revision']}; dirty: {report['working_tree_dirty']}",
        "",
        f"Suite SHA-256: `{report['suite_sha256']}` | Cases: {report['overall']['cases']} ({report['independent_template_clusters']} templates x 6 languages) | Model/network calls: 0.",
        "",
        "Frozen C4 v1 corpus is unchanged. This diagnostic separates verified resilience invariants from known open limitations of the zero-model literal-label baseline.",
        "",
        "| Template | Group | Critical cases | Supported / Known | Retrieval / Known | Safe abstention |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for template in ALL_TEMPLATES:
        group = "resilience" if template in RESILIENCE_TEMPLATES else "open_gap"
        s = report["by_template"][template]
        c = s["counts"]
        lines.append(
            f"| `{template}` | `{group}` | {s['critical_cases']}/{s['cases']} | "
            f"{c['correct_supported']}/{c['known_fields']} | "
            f"{c['retrieved_gold']}/{c['known_fields']} | "
            f"{c['correct_abstentions']}/{c['abstention_required']} |"
        )
    lines.extend(
        [
            "",
            f"Resilience invariants passed: `{report['gates']['resilience_invariants_passed']}`. "
            f"Overall critical cases (including known inline-paraphrase gap): `{report['overall']['critical_cases']}`. "
            "Promotion eligible: `False`.",
            "",
        ]
    )
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def plan():
    bundle, suite_sha256 = build_challenge_suite()
    return {
        "suite_version": SUITE_VERSION,
        "suite_sha256": suite_sha256,
        "cases": len(bundle["cases"]),
        "template_clusters": len(ALL_TEMPLATES),
        "resilience_templates": list(RESILIENCE_TEMPLATES),
        "open_gap_templates": list(OPEN_GAP_TEMPLATES),
        "languages": list(LANGUAGES),
        "frozen_v1_untouched": True,
        "model_calls": 0,
        "network_calls": 0,
        "promotion_eligible": False,
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Offline separately-versioned C4 v2 adversarial challenge diagnostics; "
            "no .env, model, network or application database."
        )
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--output", type=Path)
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument("--fail-on-resilience-regression", action="store_true")
    options = parser.parse_args()
    try:
        if options.plan:
            print(json.dumps(plan()))
            return 0
        if options.output.exists():
            raise ValueError("Use a fresh directory; challenge reports are never overwritten.")
        identity = source_identity(options.allow_dirty)
        report = evaluate_challenge_v2()
        report.update(identity)
        write_challenge_report(options.output, report)
        print(
            json.dumps(
                {
                    "output": str(options.output),
                    "cases": report["overall"]["cases"],
                    "resilience_invariants_passed": report["gates"]["resilience_invariants_passed"],
                    "overall_critical_cases": report["overall"]["critical_cases"],
                    "open_gap_critical_cases": report["open_baseline_gaps"]["critical_cases"],
                    "open_gap_known_recall": report["open_baseline_gaps"]["rates"][
                        "known_field_recall"
                    ],
                    "model_calls": 0,
                    "network_calls": 0,
                    "promotion_eligible": False,
                }
            )
        )
        return int(
            options.fail_on_resilience_regression
            and not report["gates"]["resilience_invariants_passed"]
        )
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        parser.exit(
            2,
            "Invalid v2 challenge output or source context; use --plan and a fresh committed checkout (or --allow-dirty for development).\n",
        )


if __name__ == "__main__":
    raise SystemExit(main())
