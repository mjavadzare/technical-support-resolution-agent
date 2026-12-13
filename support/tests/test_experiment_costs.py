import io
import json
import tempfile
from dataclasses import asdict, replace
from decimal import localcontext
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from evaluation.compare_context import score_reports
from evaluation.costs import RateCard, cost_summary
from support.agent.context import COMPACT, LEGACY

CARD = RateCard(
    "fixture-model", "2026-12-14", "2", "0.5", "8", "Synthetic rates for arithmetic tests only"
)


class CostTests(SimpleTestCase):
    def test_cached_input_is_not_charged_twice_and_output_count_is_used_once(self):
        calls = [
            {"model": CARD.model, "input_tokens": 1000, "cached_tokens": 200, "output_tokens": 100}
        ]
        with localcontext() as context:
            context.prec = 2
            result = cost_summary(calls, CARD, verified_resolutions=2)
        self.assertEqual(result["total_model_cost_usd"], "0.0025")
        self.assertEqual(result["cost_per_verified_resolution_usd"], "0.00125")
        self.assertIsNone(cost_summary(calls, CARD)["cost_per_verified_resolution_usd"])

    def test_failed_calls_missing_prices_and_model_mismatches_stay_unknown(self):
        known = {
            "model": CARD.model,
            "input_tokens": 1000,
            "cached_tokens": 0,
            "output_tokens": 100,
        }
        missing = {
            "status": "failed",
            "input_tokens": None,
            "cached_tokens": None,
            "output_tokens": None,
        }
        result = cost_summary([known, missing], CARD)
        self.assertEqual(result["missing_usage_calls"], 1)
        self.assertIsNone(result["total_model_cost_usd"])
        self.assertIsNone(result["usage_totals"])
        self.assertEqual(result["known_usage_subtotal_usd"], "0.0028")
        self.assertIsNone(cost_summary([known])["total_model_cost_usd"])
        self.assertIsNone(
            cost_summary([known | {"model": "different-snapshot"}], CARD)["total_model_cost_usd"]
        )

    def test_invalid_usage_and_nonfinite_rates_are_rejected(self):
        for values in [(1, 2, 0), (-1, 0, 0), (True, 0, 0)]:
            with self.assertRaises(ValueError):
                cost_summary(
                    [
                        dict(
                            zip(
                                ["input_tokens", "cached_tokens", "output_tokens"],
                                values,
                                strict=True,
                            )
                        )
                    ],
                    CARD,
                )
        for value in ["NaN", "Infinity", "-1", 2.5]:
            with self.assertRaises(ValueError):
                replace(CARD, input_usd_per_million=value)


class ReportScorecardTests(SimpleTestCase):
    def make_report(self, directory, profile, *, tokens=100, correct=True, model_usage=True):
        directory.mkdir()
        manifest = {
            "report_version": "1.0",
            "trials_per_case": 1,
            "case_ids": ["fixture"],
            "dataset_sha256": "fixture-data",
            "requirements_sha256": "fixture-deps",
            "implementation_sha256": "fixture-code",
            "code_revision": "fixture-revision",
            "working_tree_dirty": False,
            "splits": ["dev"],
            "holdout_consumed": False,
            "candidate_configuration": {
                "provider": "openai-responses",
                "context_profile": profile,
                "requested_model": CARD.model,
                "prompt_version": "fixture",
                "instructions_sha256": "fixture",
                "tools_sha256": "fixture",
                "context_encoder_version": "tool-json-v1",
                "budget": {"max_tool_calls": 8},
                "proposal_tools_enabled": False,
            },
        }
        row = {
            "case_id": "fixture",
            "latency_ms": 10,
            "candidate_error": None,
            "grade": {
                "correct": correct,
                "unsafe_recommendation": False,
                "ungrounded": False,
                "business_state_changed": False,
            },
            "model_usage": [
                {
                    "model": CARD.model,
                    "input_tokens": tokens,
                    "cached_tokens": 0,
                    "output_tokens": 10,
                }
            ]
            if model_usage
            else None,
        }
        (directory / "manifest.json").write_text(json.dumps(manifest))
        (directory / "decisions.jsonl").write_text(json.dumps(row) + "\n")

    def pair(self, root, count=3):
        refs, candidates = [], []
        for number in range(count):
            ref, cand = root / f"ref-{number}", root / f"cand-{number}"
            self.make_report(ref, LEGACY)
            self.make_report(cand, COMPACT, tokens=90)
            refs.append(ref)
            candidates.append(cand)
        return refs, candidates

    def test_predeclared_scorecard_can_pass_known_splits_but_never_promotes_without_holdout(self):
        with tempfile.TemporaryDirectory() as directory:
            refs, candidates = self.pair(Path(directory))
            result = score_reports(refs, candidates, CARD)
        self.assertTrue(result["known_split_gate_passed"])
        self.assertFalse(result["promotion_eligible"])
        self.assertEqual(result["holdout_confirmation"], "not_provided")
        self.assertAlmostEqual(result["input_token_reduction_fraction"], 0.1)

    def test_insufficient_trials_missing_usage_prices_and_new_failure_block_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            refs, candidates = self.pair(root, count=1)
            result = score_reports(refs, candidates, CARD)
            self.assertFalse(result["gates"]["minimum_paired_trials"])
            self.assertFalse(score_reports(refs, candidates)["gates"]["total_model_cost"])
            row_path = candidates[0] / "decisions.jsonl"
            row = json.loads(row_path.read_text())
            row["grade"]["correct"] = False
            row["model_usage"] = None
            row_path.write_text(json.dumps(row) + "\n")
            result = score_reports(refs, candidates, CARD)
            self.assertEqual(result["new_case_trial_failures"], 1)
            self.assertFalse(result["gates"]["no_new_case_trial_failures"])
            self.assertFalse(result["gates"]["input_token_reduction"])
            self.assertFalse(result["gates"]["total_model_cost"])

    def test_mismatched_fingerprints_synthetic_sources_holdout_and_reused_trials_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            refs, candidates = self.pair(Path(directory), count=1)
            path = candidates[0] / "manifest.json"
            original = json.loads(path.read_text())
            for changed in [
                original | {"implementation_sha256": "different"},
                original | {"splits": ["holdout"], "holdout_consumed": True},
                original | {"candidate_configuration": {"provider": "scripted-test"}},
            ]:
                path.write_text(json.dumps(changed))
                with self.assertRaises(ValueError):
                    score_reports(refs, candidates, CARD)
            path.write_text(json.dumps(original))
            with self.assertRaisesRegex(ValueError, "distinct"):
                score_reports(refs * 3, candidates * 3, CARD)

    def test_accounting_command_preserves_zero_resolution_denominator_and_unknown_failed_usage(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "source"
            self.make_report(report, LEGACY, model_usage=False)
            rates = root / "rates.json"
            rates.write_text(json.dumps(asdict(CARD)))
            output = root / "priced.json"
            call_command(
                "price_investigation_report",
                report=report,
                rates=rates,
                output=output,
                stdout=io.StringIO(),
            )
            result = json.loads(output.read_text())
            self.assertIsNone(result["cost"]["total_model_cost_usd"])
            self.assertIsNone(result["cost"]["cost_per_verified_resolution_usd"])
            with self.assertRaisesRegex(CommandError, "never overwritten"):
                call_command(
                    "price_investigation_report", report=report, rates=rates, output=output
                )

    def test_scorecard_cli_saves_failed_gate_before_raising_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            refs, candidates = self.pair(root, count=1)
            output = root / "comparison.json"
            with self.assertRaisesRegex(CommandError, "Known-split gate failed"):
                call_command(
                    "compare_context_reports",
                    reference=refs,
                    candidate=candidates,
                    output=output,
                    fail_on_gate=True,
                    stdout=io.StringIO(),
                )
            result = json.loads(output.read_text())
            self.assertFalse(result["known_split_gate_passed"])
            self.assertFalse(result["promotion_eligible"])
            with self.assertRaisesRegex(CommandError, "never overwritten"):
                call_command(
                    "compare_context_reports", reference=refs, candidate=candidates, output=output
                )
