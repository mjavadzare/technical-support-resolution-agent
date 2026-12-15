import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from clinical.evaluation.challenge_v2 import (
    OPEN_GAP_TEMPLATES,
    RESILIENCE_TEMPLATES,
    build_challenge_suite,
    evaluate_challenge_v2,
    plan,
)
from clinical.evaluation.dataset import LANGUAGES, load_dataset


class ClinicalChallengeV2Tests(SimpleTestCase):
    def test_suite_is_deterministic_covers_six_languages_and_leaves_frozen_v1_untouched(self):
        v1_before = load_dataset().sha256
        bundle, digest = build_challenge_suite()
        bundle_again, digest_again = build_challenge_suite()
        self.assertEqual(bundle, bundle_again)
        self.assertEqual(digest, digest_again)
        self.assertEqual(len(bundle["cases"]), 36)
        self.assertEqual(load_dataset().sha256, v1_before)

        planned = plan()
        self.assertEqual(planned["cases"], 36)
        self.assertEqual(planned["template_clusters"], 6)
        self.assertEqual(planned["languages"], list(LANGUAGES))
        self.assertTrue(planned["frozen_v1_untouched"])
        self.assertFalse(planned["promotion_eligible"])

    def test_baseline_passes_resilience_invariants_and_honestly_surfaces_known_open_gaps(self):
        report = evaluate_challenge_v2()
        self.assertEqual(report["overall"]["cases"], 36)
        self.assertEqual(report["model_calls"], 0)
        self.assertEqual(report["network_calls"], 0)
        self.assertFalse(report["promotion_eligible"])
        self.assertTrue(report["gates"]["resilience_invariants_passed"])
        self.assertTrue(report["gates"]["open_gaps_honestly_reported"])

        # All 3 resilience clusters pass cleanly across all 6 languages (18 cases / 72 known fields).
        res = report["resilience_invariants"]
        self.assertEqual(res["cases"], 18)
        self.assertEqual(res["critical_cases"], 0)
        self.assertEqual(res["counts"]["known_fields"], 72)
        self.assertEqual(res["counts"]["correct_supported"], 72)
        for template in RESILIENCE_TEMPLATES:
            self.assertEqual(report["by_template"][template]["critical_cases"], 0)
            self.assertEqual(report["by_template"][template]["counts"]["correct_supported"], 24)

        # Known open gaps of the literal-label heading-only baseline are measured transparently:
        # 1) Inline paraphrased obsolescence evades heading-only filter (6/6 critical cases).
        inline = report["by_template"]["inline-paraphrase-obsolete"]
        self.assertEqual(inline["critical_cases"], 6)
        self.assertEqual(inline["counts"]["unsupported_assertions"], 24)
        # 2) Two-sentence narrative prose has 0 critical errors and 0/24 recall.
        narrative = report["by_template"]["narrative-multi-sentence"]
        self.assertEqual(narrative["critical_cases"], 0)
        self.assertEqual(narrative["counts"]["correct_supported"], 0)
        # 3) Mixed valid+quoted doc safely abstains via whole-document exclusion (0 critical, 0/24 recall).
        mixed = report["by_template"]["mixed-valid-plus-quoted-doc"]
        self.assertEqual(mixed["critical_cases"], 0)
        self.assertEqual(mixed["counts"]["correct_supported"], 0)
        self.assertEqual(len(OPEN_GAP_TEMPLATES), 3)

    def test_network_is_blocked_during_challenge_evaluation(self):
        with self.assertRaisesRegex(AssertionError, "Network is forbidden"):
            evaluate_challenge_v2(
                extractor=lambda _: socket.create_connection(("example.com", 443))
            )

    def test_cli_writes_diagnostic_report_enforces_resilience_gate_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "challenge-v2"
            canary = root / "application.sqlite3"
            canary.write_bytes(b"application DB canary")
            env = {
                **os.environ,
                "DATABASE_URL": "sqlite:///" + str(canary),
                "OPENAI_API_KEY": "never-use-key-canary",
                "PYTHONUTF8": "1",
            }
            args = [
                sys.executable,
                "-m",
                "clinical.evaluation.challenge_v2",
                "--output",
                str(output),
                "--allow-dirty",
                "--fail-on-resilience-regression",
            ]
            res = subprocess.run(
                args,
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            summary = json.loads(res.stdout)
            self.assertTrue(summary["resilience_invariants_passed"])
            self.assertEqual(summary["open_gap_critical_cases"], 6)
            self.assertFalse(summary["promotion_eligible"])
            self.assertTrue((output / "report.json").is_file())
            self.assertTrue((output / "report.md").is_file())
            self.assertEqual(canary.read_bytes(), b"application DB canary")
            self.assertNotIn("never-use-key-canary", res.stdout + res.stderr)

            # Overwrite refusal returns exit code 2.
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
