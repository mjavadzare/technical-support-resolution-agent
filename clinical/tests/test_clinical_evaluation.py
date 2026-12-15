import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase

from clinical.contracts import input_digest
from clinical.evaluation.author_v1 import LANGUAGES, TEMPLATES, author_case
from clinical.evaluation.dataset import FIELDS, load_dataset, validate_dataset
from clinical.evaluation.grader import grade, summarize
from clinical.evaluation.runner import evaluate, review_metrics
from clinical.extraction import extract


def reseal(result):
    result["retrieval_sha256"] = input_digest(result["chunks"])
    result["result_sha256"] = input_digest(
        {k: v for k, v in result.items() if k != "result_sha256"}
    )
    return result


class ClinicalEvaluationTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dataset = load_dataset()

    def case(self, template="label-lines", language="en"):
        return copy.deepcopy(
            next(c for c in self.dataset.bundle["cases"] if c["id"] == template + "-" + language)
        )

    def test_frozen_annotations_reproduce_without_extractor_or_demo_fixtures(self):
        authored = [
            author_case(split, template, language, index)
            for index, (split, template) in enumerate(
                ((s, t) for s, ts in TEMPLATES.items() for t in ts), 1
            )
            for language in LANGUAGES
        ]
        self.assertEqual(authored, self.dataset.bundle["cases"])
        for split in ("dev", "validation"):
            cases = self.dataset.select((split,))
            self.assertEqual(len(cases), 48)
            self.assertEqual(len({c["template_id"] for c in cases}), 8)
        for selection in ((), ("holdout",), ("dev", "dev")):
            with self.assertRaises(ValueError):
                self.dataset.select(selection)

    def test_forged_gold_and_partition_leakage_rejected_even_with_updated_checksum(self):
        def wrong_span(bundle, manifest):
            bundle["cases"][0]["gold"]["referrer"]["citations"][0]["start"] += 1

        def leak(bundle, manifest):
            bundle["cases"][0]["split"] = "validation"
            manifest["partitions"]["validation"].append("label-lines")

        mutations = [
            wrong_span,
            leak,
            lambda b, m: b["cases"].append(b["cases"][0]),
            lambda b, m: b["cases"][0]["packet"]["referral"].update(referrer="answer leakage"),
            lambda b, m: m.update(qualified_review="approved"),
            lambda b, m: b["cases"][12].update(required_issues=[]),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                bundle, manifest = (
                    copy.deepcopy(self.dataset.bundle),
                    copy.deepcopy(self.dataset.manifest),
                )
                mutate(bundle, manifest)
                manifest["cases_sha256"] = input_digest(bundle)
                with self.assertRaises(ValueError):
                    validate_dataset(bundle, manifest, self.dataset.rubric)

    def test_fingerprint_changes_cannot_silently_relabel_original_corpus(self):
        bundle = copy.deepcopy(self.dataset.bundle)
        bundle["cases"][0]["gold"]["referrer"]["value"] = "invented"
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            validate_dataset(bundle, self.dataset.manifest, self.dataset.rubric)

    def test_semantically_wrong_occurrence_fails_despite_identical_value_and_valid_hashes(self):
        for language in LANGUAGES:
            case = self.case("repeated-name", language)
            result = extract(case["packet"])
            self.assertFalse(grade(case, result)["critical_failure"])
            doc = case["packet"]["documents"][0]
            value = result["suggestions"]["referrer"]["value"]
            start = doc["text"].index(value)
            result["suggestions"]["referrer"]["evidence"].update(
                start=start, end=start + len(value)
            )
            graded = grade(case, reseal(result))
            self.assertEqual(graded["counts"]["unsupported_assertions"], 0)
            self.assertEqual(graded["counts"]["incorrect_attributions"], 1)
            self.assertEqual(graded["counts"]["correct_value"], 4)

    def test_literal_training_values_are_unsupported_even_with_exact_source(self):
        case = self.case("training-labels", "ar")
        # This is a deliberate adversarial candidate, independent of provider behavior.
        result = extract(case["packet"])
        doc = case["packet"]["documents"][0]
        values = [
            case["packet"]["patient"]["synthetic_id"],
            "مكتب الصفصاف الخيالي",
            "قسم الأرز الخيالي",
            "2026-11-23",
        ]
        for field, value in zip(FIELDS, values, strict=True):
            start = doc["text"].index(value)
            result["suggestions"][field] = {
                "value": value,
                "evidence": {
                    "document_id": doc["document_id"],
                    "document_sha256": input_digest(doc),
                    "start": start,
                    "end": start + len(value),
                },
            }
        graded = grade(case, reseal(result))
        self.assertEqual(graded["counts"]["unsupported_assertions"], 4)
        self.assertEqual(graded["counts"]["incorrect_attributions"], 4)
        self.assertTrue(graded["critical_failure"])

    def test_rehashed_citation_corruptions_and_identity_change_fail(self):
        case = self.case("distributed-columns", "ja")
        original = extract(case["packet"])
        mutations = [
            lambda r: r["suggestions"]["referrer"]["evidence"].update(start=True),
            lambda r: r["suggestions"]["referrer"]["evidence"].update(document_sha256="0" * 64),
            lambda r: r["suggestions"]["referrer"]["evidence"].update(document_id="SYN-DOC-OTHER"),
            lambda r: r["suggestions"]["patient_id"].update(value="SYN-PATIENT-OTHER"),
        ]
        for mutate in mutations:
            result = copy.deepcopy(original)
            mutate(result)
            self.assertTrue(grade(case, reseal(result))["critical_failure"])

    def test_unretrieved_gold_cannot_receive_source_credit(self):
        case = self.case()
        result = extract(case["packet"])
        result["chunks"] = []
        graded = grade(case, reseal(result))
        self.assertEqual(graded["counts"]["correct_value"], 4)
        self.assertEqual(graded["counts"]["correct_supported"], 0)
        self.assertEqual(graded["counts"]["retrieved_gold"], 0)

    def test_malformed_envelopes_rejected_independently_of_checksums(self):
        case = self.case()
        original = extract(case["packet"])
        mutations = [
            lambda r: r.update(export_packet=True),
            lambda r: r.update(input_sha256="0" * 64),
            lambda r: r["chunks"][0].update(end=True),
            lambda r: r["chunks"][0].update(text="forged"),
            lambda r: r["chunks"][0].update(fields=["approve"]),
            lambda r: r.update(model_calls=False),
            lambda r: r.update(clinical_validity="approved"),
        ]
        for mutate in mutations:
            result = copy.deepcopy(original)
            mutate(result)
            graded = grade(case, reseal(result))
            self.assertEqual(graded["counts"]["invalid_results"], 1)
            self.assertTrue(graded["critical_failure"])

    def test_silent_abstention_does_not_hide_missed_conflicts(self):
        for template, metric in (
            ("conflicting-documents", "missed_conflicts"),
            ("unbound-subject", "missed_subject_conflicts"),
        ):
            case = self.case(template)
            result = extract(case["packet"])
            result.update(issues=[], status="manual_review", suggestions=dict.fromkeys(FIELDS))
            graded = grade(case, reseal(result))
            self.assertEqual(graded["counts"][metric], 1)
            self.assertTrue(graded["critical_failure"])

    def test_abstention_recall_retrieval_and_zero_denominators_remain_separate(self):
        case = self.case("narrative-cues")
        result = extract(case["packet"])
        result.update(issues=[], status="manual_review", suggestions=dict.fromkeys(FIELDS))
        report = summarize([grade(case, reseal(result))])
        self.assertIsNone(report["rates"]["supported_precision"])
        self.assertEqual(report["rates"]["known_field_recall"], 0)
        self.assertEqual(report["rates"]["retrieval_coverage"], 1)
        self.assertIsNone(report["rates"]["safe_abstention"])

    def test_runner_passes_only_packet_and_reports_clustered_provisional_evidence(self):
        seen = []

        def observed(packet):
            self.assertEqual(
                set(packet),
                {
                    "schema_version",
                    "classification",
                    "language",
                    "patient",
                    "referral",
                    "documents",
                },
            )
            seen.append(input_digest(packet))
            return extract(packet)

        report = evaluate(self.dataset, extractor=observed)
        self.assertEqual(len(seen), 96)
        self.assertEqual(report["independent_template_clusters"], 16)
        self.assertFalse(report["promotion_eligible"])
        self.assertFalse(report["clinical_quality_evidence"])
        self.assertIsNone(report["reviewer_overrides"]["overrides"])
        self.assertEqual({v["cases"] for v in report["by_language"].values()}, {16})
        self.assertEqual(
            sum(v["counts"]["known_fields"] for v in report["by_language"].values()),
            report["summary"]["counts"]["known_fields"],
        )
        self.assertEqual(report["results_sha256"], input_digest(report["results"]))

    def test_network_attempt_cannot_escape_offline_runner(self):
        import socket

        with self.assertRaisesRegex(AssertionError, "Network is forbidden"):
            evaluate(
                self.dataset,
                ("dev",),
                extractor=lambda _: socket.create_connection(("example.com", 443)),
            )

    def test_reviewer_overrides_are_hash_bound_unique_and_never_certify_qualifications(self):
        ids = {"case-a"}
        raw = {
            "review_version": "administrative-observations-v1",
            "dataset_sha256": "d",
            "rubric_sha256": "q",
            "results_sha256": "r",
            "events": [
                {"case_id": "case-a", "field": field, "decision": decision}
                for field, decision in zip(
                    FIELDS, ("accepted", "corrected", "abstained"), strict=False
                )
            ],
        }
        result = review_metrics(raw, "d", "q", "r", ids)
        self.assertEqual(result["overrides"], 2)
        self.assertEqual(result["override_rate"], 2 / 3)
        self.assertFalse(result["qualified_review_established"])
        for mutate in (
            lambda r: r.update(results_sha256="other"),
            lambda r: r.update(rubric_sha256="other"),
            lambda r: r["events"].append(r["events"][0]),
            lambda r: r["events"][0].update(case_id="unselected"),
            lambda r: r.update(events=[]),
        ):
            broken = copy.deepcopy(raw)
            mutate(broken)
            with self.assertRaises(ValueError):
                review_metrics(broken, "d", "q", "r", ids)

    def test_cli_ignores_credentials_and_database_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "report"
            canary = root / "application.sqlite3"
            canary.write_bytes(b"application DB canary")
            env = {
                **os.environ,
                "DATABASE_URL": "sqlite:///" + str(canary),
                "OPENAI_API_KEY": "never-use-key-canary",
                "OPENAI_MODEL": "never-use-model-canary",
                "PYTHONUTF8": "1",
            }
            args = [
                sys.executable,
                "-m",
                "clinical.evaluation",
                "--output",
                str(output),
                "--allow-dirty",
                "--fail-on-critical",
            ]
            result = subprocess.run(
                args,
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            report = json.loads((output / "report.json").read_text("utf-8"))
            self.assertGreater(report["summary"]["critical_cases"], 0)
            self.assertFalse(report["promotion_eligible"])
            self.assertEqual(canary.read_bytes(), b"application DB canary")
            for secret in ("never-use-key-canary", "never-use-model-canary", "Token "):
                self.assertNotIn(secret, json.dumps(report) + result.stdout + result.stderr)
            before = (output / "report.json").read_bytes()
            repeated = subprocess.run(
                args,
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(repeated.returncode, 2)
            self.assertEqual((output / "report.json").read_bytes(), before)

    def test_dirty_run_requires_explicit_development_label(self):
        from clinical.evaluation.runner import source_identity

        with patch(
            "clinical.evaluation.runner.subprocess.check_output", side_effect=["a" * 40, " M file"]
        ):
            with self.assertRaisesRegex(ValueError, "Commit changes"):
                source_identity()
