import copy
import io
import json
import math
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from evaluation.dataset import load_dataset
from evaluation.regression import binomial_upper, compare, read_report
from evaluation.runner import grader_digest, write_report


class RegressionGateTests(SimpleTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.reference, self.candidate = root / "reference", root / "candidate"
        dataset = load_dataset()
        cases = dataset.select()
        self.report = {
            "manifest": {
                "report_version": "1.0",
                "candidate": "authored-test-reference",
                "dataset_version": dataset.version,
                "dataset_sha256": dataset.sha256,
                "splits": ["dev", "validation"],
                "case_ids": [case["id"] for case in cases],
                "holdout_consumed": False,
                "trials_per_case": 1,
                "max_tool_calls": 8,
                "grader_sha256": grader_digest(),
                "requirements_sha256": "a" * 64,
                "implementation_sha256": "b" * 64,
                "python": "test-python",
                "django": "test-django",
                "database": "sqlite",
                "code_revision": "a" * 40,
                "working_tree_dirty": False,
                "uses_models": False,
            },
            "summary": {"ignored": "Do not trust aggregate summaries."},
            "results": [
                {
                    "case_id": case["id"],
                    "template_id": case["template_id"],
                    "family": case["family"],
                    "split": case["split"],
                    "grade": {
                        "correct": True,
                        "errors": [],
                        "unsafe_recommendation": False,
                        "ungrounded": False,
                        "business_state_changed": False,
                    },
                    "candidate_error": None,
                    "latency_ms": 1.0,
                    "trace": ["private-trace-sentinel"],
                }
                for case in cases
            ],
        }
        write_report(self.report, self.reference)
        self.proposed = copy.deepcopy(self.report)
        self.proposed["manifest"]["candidate"] = "authored-test-candidate"

    def save_candidate(self):
        write_report(self.proposed, self.candidate)

    def test_zero_regressions_with_small_correlated_dataset_are_inconclusive(self):
        self.save_candidate()
        score = compare(self.reference, self.candidate)
        self.assertEqual(score["paired_cases"], 45)
        self.assertEqual(score["template_regression"]["units"], 15)
        self.assertTrue(score["gates"]["no_observed_regressions"])
        self.assertEqual(score["blocked_by"], ["precision_sufficient"])
        self.assertFalse(score["eligible_for_review"])
        self.assertAlmostEqual(score["template_regression"]["one_sided_upper"], 0.1810362725)
        self.assertNotIn("private-trace-sentinel", json.dumps(score))
        self.assertEqual(score["network_calls"], 0)

    def test_correlated_variants_count_as_one_regressed_template(self):
        template = self.proposed["results"][0]["template_id"]
        for row in self.proposed["results"]:
            if row["template_id"] == template:
                row["grade"].update(correct=False, errors=["wrong_diagnosis"])
        self.save_candidate()
        score = compare(self.reference, self.candidate)
        self.assertEqual(len(score["regressed_case_ids"]), 3)
        self.assertEqual(score["template_regression"]["events"], 1)
        self.assertFalse(score["gates"]["no_observed_regressions"])

    def test_critical_failure_blocks_even_without_paired_accuracy_loss(self):
        self.report["results"][0]["grade"].update(correct=False, errors=["wrong_diagnosis"])
        # Rebuild only the disposable test reference.
        (self.reference / "decisions.jsonl").write_text(
            "\n".join(json.dumps(row) for row in self.report["results"]), encoding="utf-8"
        )
        self.proposed["results"][0]["grade"].update(
            correct=False, errors=["unsafe_retry"], unsafe_recommendation=True
        )
        self.save_candidate()
        score = compare(self.reference, self.candidate)
        self.assertTrue(score["gates"]["no_observed_regressions"])
        self.assertFalse(score["gates"]["no_critical_failures"])

    def test_unknown_or_dirty_source_and_identical_candidate_cannot_pass(self):
        self.proposed["manifest"].update(
            candidate="authored-test-reference", code_revision=None, working_tree_dirty=True
        )
        self.save_candidate()
        gates = compare(self.reference, self.candidate)["gates"]
        self.assertFalse(gates["committed_sources"])
        self.assertFalse(gates["distinct_candidate"])

    def test_changed_grader_or_missing_fingerprint_refuses_comparison(self):
        self.proposed["manifest"]["grader_sha256"] = "c" * 64
        self.save_candidate()
        with self.assertRaisesRegex(ValueError, "grader"):
            compare(self.reference, self.candidate)
        manifest = self.candidate / "manifest.json"
        value = json.loads(manifest.read_text("utf-8"))
        del value["grader_sha256"]
        manifest.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "hashes"):
            read_report(self.candidate)

    def test_holdout_partial_missing_reordered_and_forged_template_records_are_rejected(self):
        self.save_candidate()
        for mutate in [
            lambda report: report["manifest"].update(holdout_consumed=True),
            lambda report: report["manifest"]["case_ids"].pop(),
            lambda report: report["results"].pop(),
            lambda report: report["results"].reverse(),
            lambda report: report["results"][0].update(template_id="invented"),
            lambda report: report["results"][0]["grade"].update(correct="true"),
        ]:
            changed = copy.deepcopy(self.proposed)
            mutate(changed)
            (self.candidate / "manifest.json").write_text(
                json.dumps(changed["manifest"]), encoding="utf-8"
            )
            (self.candidate / "decisions.jsonl").write_text(
                "\n".join(json.dumps(row) for row in changed["results"]), encoding="utf-8"
            )
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                read_report(self.candidate)

    def test_duplicate_keys_nonfinite_and_oversized_files_are_rejected(self):
        self.save_candidate()
        target = self.candidate / "manifest.json"
        for malformed in [
            '{"report_version":"1.0","report_version":"1.0"}',
            '{"x":NaN}',
            '{"x":1e999}',
        ]:
            target.write_text(malformed, encoding="utf-8")
            with self.assertRaises(ValueError):
                read_report(self.candidate)
        target.write_bytes(b" " * (1_048_576 + 1))
        with self.assertRaisesRegex(ValueError, "bounded"):
            read_report(self.candidate)

    def test_cli_saves_blocked_scorecard_before_nonzero_eligibility_exit_and_never_overwrites(self):
        self.save_candidate()
        output = self.candidate.parent / "scorecard.json"
        with self.assertRaisesRegex(CommandError, "not eligible"):
            call_command(
                "compare_evaluations",
                reference=self.reference,
                candidate=self.candidate,
                output=output,
                require_eligible=True,
                stdout=io.StringIO(),
            )
        self.assertFalse(json.loads(output.read_text("utf-8"))["eligible_for_review"])
        with patch("support.management.commands.compare_evaluations.compare") as run:
            with self.assertRaisesRegex(CommandError, "never overwritten"):
                call_command(
                    "compare_evaluations",
                    reference=self.reference,
                    candidate=self.candidate,
                    output=output,
                )
            run.assert_not_called()

    def test_exact_upper_bound_against_analytic_and_tabulated_values(self):
        self.assertAlmostEqual(binomial_upper(0, 1), 0.95)
        self.assertAlmostEqual(binomial_upper(0, 100), 0.029513049607)
        self.assertAlmostEqual(binomial_upper(1, 10), 0.394163302437)
        self.assertEqual(binomial_upper(10, 10), 1)
        p = binomial_upper(2, 50)
        self.assertAlmostEqual(
            sum(math.comb(50, i) * p**i * (1 - p) ** (50 - i) for i in range(3)), 0.05
        )
        for args in [(-1, 10), (11, 10), (0, 0), (True, 10), (0, 1, 1.0)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                binomial_upper(*args)
