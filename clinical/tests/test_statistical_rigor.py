import math

from django.test import SimpleTestCase

from clinical.evaluation.statistical_rigor import (
    calibration_metrics,
    conformal_risk_control,
    exact_cluster_permutation_test,
)


def _record(template_id, language, *, known=4, supported=4, critical=False):
    return {
        "template_id": template_id,
        "language": language,
        "critical_failure": critical,
        "counts": {
            "known_fields": known,
            "correct_supported": supported,
        },
    }


class StatisticalRigorTests(SimpleTestCase):
    def test_exact_cluster_permutation_enumerates_2_to_the_g_and_crossed_languages(self):
        # 4 templates x 2 languages = 8 paired records.
        # Every template has strictly positive delta (+1 supported field):
        # all 2^4 = 16 sign flips have only (+,+,+,+) and (-,-,-,-) reaching |observed| => p = 2/16 = 0.125.
        base = []
        cand = []
        for idx in range(4):
            tid = f"tpl-{idx}"
            base.append(_record(tid, "en", known=4, supported=2, critical=False))
            cand.append(_record(tid, "en", known=4, supported=3, critical=False))
            base.append(_record(tid, "fa", known=4, supported=1, critical=True))
            cand.append(_record(tid, "fa", known=4, supported=2, critical=False))

        res = exact_cluster_permutation_test(base, cand)
        self.assertEqual(res["design"], "crossed_4x2_templates_by_languages")
        self.assertEqual(res["template_clusters"], 4)
        self.assertEqual(res["languages_count"], 2)

        rec_test = res["recall_delta_test"]
        self.assertTrue(rec_test["exact"])
        self.assertEqual(rec_test["permutations"], 16)
        self.assertAlmostEqual(rec_test["observed_mean_delta"], 0.25)
        self.assertAlmostEqual(rec_test["two_sided_p_value"], 2.0 / 16.0)
        self.assertAlmostEqual(rec_test["min_achievable_p_value"], 2.0 / 16.0)

        crit_test = res["critical_case_rate_delta_test"]
        self.assertAlmostEqual(crit_test["observed_mean_delta"], -0.5)
        self.assertAlmostEqual(crit_test["two_sided_p_value"], 2.0 / 16.0)

        # Crossed language breakdown verifies en recall = 12/16 = 0.75, fa recall = 8/16 = 0.50.
        asym = res["language_asymmetry"]
        self.assertAlmostEqual(asym["by_language"]["en"]["model_recall"], 0.75)
        self.assertAlmostEqual(asym["by_language"]["fa"]["model_recall"], 0.50)
        self.assertAlmostEqual(asym["model_recall_range"], 0.25)
        self.assertAlmostEqual(asym["model_critical_rate_range"], 0.0)

    def test_exact_cluster_permutation_returns_pvalue_1_when_all_deltas_are_zero(self):
        base = [_record(f"tpl-{i}", "en", known=4, supported=3) for i in range(6)]
        res = exact_cluster_permutation_test(base, base)
        self.assertEqual(res["recall_delta_test"]["permutations"], 64)
        self.assertAlmostEqual(res["recall_delta_test"]["two_sided_p_value"], 1.0)
        self.assertAlmostEqual(res["supported_fields_delta_test"]["observed_mean_delta"], 0.0)

    def test_calibration_metrics_detects_constant_degeneracy_and_computes_proper_scores(self):
        # 1) Constant overconfident scores (all 0.95) on 75% accuracy: degenerate_constant_confidence=True.
        constant_obs = [
            {"suggested": True, "correct_supported": True, "confidence": 0.95},
            {"suggested": True, "correct_supported": True, "confidence": 0.95},
            {"suggested": True, "correct_supported": True, "confidence": 0.95},
            {"suggested": True, "correct_supported": False, "confidence": 0.95},
            {"suggested": False, "correct_supported": False, "confidence": None},
        ]
        c_cal = calibration_metrics(constant_obs, score_key="confidence", bins=5)
        self.assertEqual(c_cal["evaluated_proposals"], 4)
        self.assertTrue(c_cal["degenerate_constant_confidence"])
        expected_brier = (3 * (0.95 - 1.0) ** 2 + (0.95 - 0.0) ** 2) / 4.0
        self.assertAlmostEqual(c_cal["brier_score"], expected_brier, places=9)
        self.assertAlmostEqual(c_cal["ece"], abs(0.75 - 0.95), places=9)

        # 2) Sharp, well-separated logprob scores: much lower Brier, NLL, and non-degenerate.
        sharp_obs = [
            {"suggested": True, "correct_supported": True, "logprob_score": 0.98},
            {"suggested": True, "correct_supported": True, "logprob_score": 0.96},
            {"suggested": True, "correct_supported": True, "logprob_score": 0.94},
            {"suggested": True, "correct_supported": False, "logprob_score": 0.15},
        ]
        s_cal = calibration_metrics(sharp_obs, score_key="logprob_score", bins=5)
        self.assertFalse(s_cal["degenerate_constant_confidence"])
        self.assertLess(s_cal["brier_score"], c_cal["brier_score"])
        self.assertLess(s_cal["nll"], c_cal["nll"])
        self.assertGreater(s_cal["score_std"], 0.3)

        # 3) Empty proposals handled cleanly.
        empty_cal = calibration_metrics(
            [{"suggested": False, "correct_supported": False, "confidence": None}]
        )
        self.assertEqual(empty_cal["evaluated_proposals"], 0)
        self.assertIsNone(empty_cal["brier_score"])
        self.assertTrue(empty_cal["degenerate_constant_confidence"])

    def test_conformal_risk_control_stratifies_templates_and_enforces_finite_sample_bound(self):
        # Build 12 templates x 4 cases = 48 cases (n_cal = 24 => min attainable CRC bound = 1/25 = 0.04).
        # Correct predictions carry high score (0.92), wrong predictions carry low score (0.35).
        case_observations = []
        for t_idx in range(12):
            tid = f"tpl-{t_idx:02d}"
            for lang_idx in range(4):
                obs = [
                    {"suggested": True, "correct_supported": True, "logprob_score": 0.92},
                    {"suggested": True, "correct_supported": True, "logprob_score": 0.90},
                    {"suggested": True, "correct_supported": True, "logprob_score": 0.88},
                    {
                        "suggested": True,
                        "correct_supported": False,
                        "logprob_score": 0.35,
                    },
                ]
                case_observations.append((f"{tid}-lang{lang_idx}", tid, obs))

        crc = conformal_risk_control(
            case_observations,
            score_key="logprob_score",
            alphas=(0.02, 0.05, 0.10, 0.30),
            seed=20261215,
        )
        self.assertIsNotNone(crc)
        self.assertEqual(crc["calibration_cases"], 24)
        self.assertEqual(crc["eval_cases"], 24)
        self.assertTrue(set(crc["calibration_templates"]).isdisjoint(set(crc["eval_templates"])))
        self.assertAlmostEqual(crc["min_attainable_crc_bound"], 1.0 / 25.0)

        by_alpha = {row["alpha"]: row for row in crc["results_by_alpha"]}

        # alpha=0.02 < 1/25 = 0.04 => infeasible at n_cal=24, must fail closed with 0 risk & 0 coverage.
        self.assertFalse(by_alpha[0.02]["feasible_at_n_cal"])
        self.assertIsNone(by_alpha[0.02]["selected_threshold"])
        self.assertEqual(by_alpha[0.02]["heldout_eval_risk"], 0.0)
        self.assertEqual(by_alpha[0.02]["heldout_eval_coverage"], 0.0)

        # alpha=0.05 >= 0.04 => feasible! Selecting threshold > 0.35 (specifically 0.88) eliminates
        # all unsupported assertions (empirical cal risk = 0.0 => CRC bound = 1/25 = 0.04 <= 0.05)
        # while retaining 75% held-out coverage and 0% held-out risk!
        self.assertTrue(by_alpha[0.05]["feasible_at_n_cal"])
        self.assertAlmostEqual(by_alpha[0.05]["selected_threshold"], 0.88)
        self.assertAlmostEqual(by_alpha[0.05]["calibration_crc_upper_bound"], 1.0 / 25.0)
        self.assertAlmostEqual(by_alpha[0.05]["heldout_eval_risk"], 0.0)
        self.assertAlmostEqual(by_alpha[0.05]["heldout_eval_coverage"], 0.75)
        self.assertTrue(by_alpha[0.05]["heldout_within_alpha"])

        # alpha=0.30 => threshold 0.0 suffices since (24/25)*0.25 + 1/25 = 0.28 <= 0.30.
        self.assertTrue(by_alpha[0.30]["feasible_at_n_cal"])
        self.assertAlmostEqual(by_alpha[0.30]["selected_threshold"], 0.0)
        self.assertAlmostEqual(by_alpha[0.30]["heldout_eval_coverage"], 1.0)
        self.assertTrue(math.isclose(by_alpha[0.30]["calibration_crc_upper_bound"], 0.28))
