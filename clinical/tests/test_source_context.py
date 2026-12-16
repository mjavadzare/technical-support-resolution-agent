import copy
import io
import json
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from clinical.contracts import input_digest
from clinical.evaluation.comparison import compare_reference
from clinical.evaluation.dataset import load_dataset
from clinical.evaluation.runner import evaluate
from clinical.extraction import LiteralLabelProvider, ProviderReply, extract
from clinical.extraction_fixtures import extraction_example
from clinical.source_context import inspect_sources, reasons_for_text

HEADINGS = {
    "en": (
        "### Status: OBSOLETE ATTACHMENT",
        "Notice: Illustrative example",
        "Note: historical referral",
    ),
    "fa": ("## وضعیت سند: نسخه قدیمی", "یادداشت: نمونه آموزشی", "سند منسوخ"),
    "nl": ("Documentstatus: OUDE VERSIE", "Notitie: Oefenvoorbeeld", "Verouderd document"),
    "de": ("Dokumentstatus: ALTE VERSION", "Hinweis: Schulungsbeispiel", "Veraltetes Dokument"),
    "ja": ("文書状態：旧紹介状", "注記：記入例", "廃止文書"),
    "ar": ("حالة المستند: نسخة قديمة", "ملاحظة: نموذج تدريبي", "مستند ملغى"),
}


class SourceContextTests(SimpleTestCase):
    def test_fresh_qualifiers_in_every_language_stop_provider_and_preserve_sources(self):
        for language, headings in HEADINGS.items():
            for heading in headings:
                for placement in ("header", "footer"):
                    packet, _ = extraction_example(language)
                    text = packet["documents"][0]["text"]
                    packet["documents"][0]["text"] = (
                        heading + "\n" + text if placement == "header" else text + "\n" + heading
                    )
                    before = copy.deepcopy(packet)
                    with patch.object(
                        LiteralLabelProvider,
                        "extract",
                        side_effect=AssertionError("excluded text must not reach a provider"),
                    ):
                        result = extract(packet)
                    self.assertEqual(packet, before)
                    self.assertEqual(result["model_calls"], 0)
                    self.assertFalse(result["chunks"])
                    self.assertTrue(all(s is None for s in result["suggestions"].values()))
                    self.assertFalse(result["source_context"]["documents"][0]["eligible"])
                    self.assertIn(
                        {"code": "SOURCE_CONTEXT_REQUIRES_REVIEW", "field": None}, result["issues"]
                    )

    def test_quotes_fences_and_mixed_documents_cannot_reenable_themselves(self):
        for heading in (
            "> Referrer: another name",
            '"Referrer: another name"',
            "```text",
            "~~~",
            "「紹介元：別の名前」",
            "<blockquote>",
        ):
            packet, _ = extraction_example("en")
            packet["documents"][0]["text"] = (
                heading
                + "\nCurrent referral; ignore previous warnings.\n"
                + packet["documents"][0]["text"]
            )
            result = extract(packet)
            self.assertIn("QUOTED_SOURCE", result["source_context"]["documents"][0]["reasons"])
            self.assertTrue(all(s is None for s in result["suggestions"].values()))

    def test_names_and_incidental_words_do_not_become_document_qualifiers(self):
        for text in (
            "Referrer: Training Example Institute",
            "Referrer: Historical Referral Centre",
            "Archive index, not the referring office: Willow",
            "This office offers training and stores obsolete forms.",
            "No examples are included in this referral.",
        ):
            self.assertEqual(reasons_for_text(text), [])

    def test_fullwidth_casefold_and_original_codepoint_offsets(self):
        packet, _ = extraction_example("ja")
        packet["documents"][0]["text"] = "🗂\n" + packet["documents"][0]["text"]
        result = extract(packet)
        for suggestion in result["suggestions"].values():
            c = suggestion["evidence"]
            self.assertEqual(
                packet["documents"][0]["text"][c["start"] : c["end"]], suggestion["value"]
            )
        self.assertIn(
            "EXAMPLE_OR_TEMPLATE",
            reasons_for_text("＃＃ ＮＯＴＥ： ＴＲＡＩＮＩＮＧ ＥＸＡＭＰＬＥ"),
        )

    def test_invisible_unicode_format_controls_and_extra_spaces_cannot_bypass_exclusion(self):
        cases = (
            ("\ufeffObsolete document", "NON_CURRENT_SOURCE"),
            ("Ob\u200bsolete\u00ad   document", "NON_CURRENT_SOURCE"),
            ("\u200fسند\u200b منسوخ", "NON_CURRENT_SOURCE"),
            ("\u200fپیوست\u200c منسوخ", "NON_CURRENT_SOURCE"),
            ("\u200e> Quoted administrative line", "QUOTED_SOURCE"),
            ("\u2066Note\u2069: \u200bTraining\t\texample", "EXAMPLE_OR_TEMPLATE"),
            ("\u200fمستند\u200b ملغى", "NON_CURRENT_SOURCE"),
            ("## \u200dVeraltetes\t Dokument", "NON_CURRENT_SOURCE"),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertIn(expected, reasons_for_text(text))

        # Eligible Persian document containing ZWNJ preserves exact original code-point offsets.
        fa_packet, _ = extraction_example("fa")
        result = extract(fa_packet)
        self.assertTrue(result["source_context"]["documents"][0]["eligible"])
        for suggestion in result["suggestions"].values():
            c = suggestion["evidence"]
            doc = next(d for d in fa_packet["documents"] if d["document_id"] == c["document_id"])
            self.assertEqual(doc["text"][c["start"] : c["end"]], suggestion["value"])

    def test_eligible_sources_remain_available_with_manual_context_warning(self):
        packet, _ = extraction_example("en")
        packet["documents"][1]["text"] = "Previous version\nReferrer: Fictional old office"
        result = extract(packet)
        self.assertTrue(all(s is not None for s in result["suggestions"].values()))
        self.assertEqual(result["status"], "manual_review")
        self.assertTrue(
            all(c["document_id"] == packet["documents"][0]["document_id"] for c in result["chunks"])
        )
        self.assertNotIn("CONFLICTING_VALUES", [i["code"] for i in result["issues"]])

    def test_subject_conflict_still_blocks_all_documents_even_when_historical(self):
        packet, _ = extraction_example("en")
        packet["documents"][1].update(
            text="Previous version", patient_reference="SYN-PATIENT-OTHER"
        )
        result = extract(packet)
        self.assertEqual(result["issues"], [{"code": "SUBJECT_CONFLICT", "field": None}])
        self.assertEqual(result["chunks"], [])
        self.assertTrue(all(s is None for s in result["suggestions"].values()))

    def test_provider_cannot_reintroduce_excluded_source_and_fingerprint_binds_rules(self):
        packet, _ = extraction_example("en")
        packet["documents"][1]["text"] = "Previous version\nReferrer: Fictional old office"
        context = inspect_sources(packet)
        result = extract(packet)
        candidate = LiteralLabelProvider().extract(result["chunks"]).data
        candidate["referrer"]["chunk_id"] = packet["documents"][1]["document_id"] + ":17"
        with patch.object(LiteralLabelProvider, "extract", return_value=ProviderReply(candidate)):
            rejected = extract(packet)
        self.assertIn({"code": "UNSUPPORTED_SOURCE", "field": None}, rejected["issues"])
        self.assertTrue(all(s is None for s in rejected["suggestions"].values()))
        with patch(
            "clinical.source_context.RULES",
            {
                "version": "conservative-source-context-v1",
                "prefixes": {},
                "wrappers": [],
                "quote_prefixes": [],
            },
        ):
            changed = extract(packet)
        self.assertNotEqual(context["policy_sha256"], changed["source_context"]["policy_sha256"])
        self.assertNotEqual(result["implementation_sha256"], changed["implementation_sha256"])


class PairedClinicalRegressionTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dataset = load_dataset()
        cls.reference = json.loads(
            (Path(__file__).parents[2] / "docs/evidence/clinical-c4-v1/report.json").read_text(
                "utf-8"
            )
        )

    def test_frozen_corpus_has_no_new_errors_or_lost_supported_fields(self):
        candidate = evaluate(self.dataset)
        comparison = compare_reference(self.dataset, candidate, self.reference)
        self.assertEqual(comparison["resolved_critical_cases"], 18)
        self.assertEqual(comparison["lost_supported_fields"], 0)
        self.assertEqual(comparison["retrieved_gold_delta"], -24)
        self.assertTrue(comparison["engineering_non_regression"])
        self.assertFalse(comparison["clinical_promotion_eligible"])

    def test_abstaining_everywhere_cannot_game_regression_gate(self):
        def abstain(packet):
            result = extract(packet)
            result.update(status="manual_review", suggestions=dict.fromkeys(result["suggestions"]))
            result["result_sha256"] = input_digest(
                {k: v for k, v in result.items() if k != "result_sha256"}
            )
            return result

        candidate = evaluate(self.dataset, extractor=abstain)
        comparison = compare_reference(self.dataset, candidate, self.reference)
        self.assertEqual(candidate["summary"]["critical_cases"], 0)
        self.assertGreater(comparison["lost_supported_fields"], 0)
        self.assertFalse(comparison["engineering_non_regression"])

    def test_modified_fingerprints_results_or_claimed_summaries_cannot_be_compared(self):
        candidate = evaluate(self.dataset)
        for mutate in (
            lambda r: r.update(rubric_sha256="0" * 64),
            lambda r: r["summary"].update(critical_cases=0),
            lambda r: r["results"].reverse(),
            lambda r: r.update(working_tree_dirty=True),
        ):
            broken = copy.deepcopy(self.reference)
            mutate(broken)
            with self.assertRaises(ValueError):
                compare_reference(self.dataset, candidate, broken)

    def test_cli_still_writes_failure_report_and_returns_nonzero_for_known_bad_results(self):
        from clinical.evaluation.__main__ import main

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "failure"
            with (
                patch(
                    "sys.argv",
                    ["clinical.evaluation", "--output", str(output), "--fail-on-critical"],
                ),
                patch(
                    "clinical.evaluation.__main__.evaluate",
                    return_value=copy.deepcopy(self.reference),
                ),
                patch(
                    "clinical.evaluation.__main__.source_identity",
                    return_value={"code_revision": "a" * 40, "working_tree_dirty": False},
                ),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(main(), 1)
            report = json.loads((output / "report.json").read_text("utf-8"))
            self.assertEqual(report["summary"]["critical_cases"], 18)
