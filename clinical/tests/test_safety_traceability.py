import copy
import json
import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from clinical.contracts import strict_json
from clinical.evaluation.safety_traceability import (
    HAZARD_LOG_PATH,
    load_and_verify,
    verify_hazard_log,
)


class ClinicalSafetyTraceabilityTests(SimpleTestCase):
    def test_committed_hazard_log_resolves_all_controls_and_test_methods(self):
        summary = load_and_verify()
        self.assertEqual(summary["hazards_total"], 12)
        self.assertGreaterEqual(summary["verified_code_controls"], 18)
        self.assertGreaterEqual(summary["verified_test_methods"], 30)
        self.assertIn("HAZ-05", summary["partial_known_gap_hazards"])
        self.assertTrue(summary["all_links_resolved"])
        self.assertFalse(summary["clinical_certification_claimed"])
        self.assertEqual(
            summary["regulatory_compliance_claim"], "none_engineering_traceability_only"
        )

    def test_verifier_fails_closed_on_missing_control_missing_test_or_compliance_claim(self):
        base = strict_json(Path(HAZARD_LOG_PATH).read_bytes())

        mutations = [
            lambda d: d.update(regulatory_compliance_claim="iso14971_certified"),
            lambda d: d.update(medical_device_status="class_iia_samd"),
            lambda d: d["hazards"].append(copy.deepcopy(d["hazards"][0])),
            lambda d: d["hazards"][0]["code_controls"].append("clinical/does_not_exist.py"),
            lambda d: d["hazards"][0]["code_controls"].append("../outside.py"),
            lambda d: d["hazards"][0]["verification_tests"].append(
                "clinical.tests.test_api.ClinicalAPITests.test_deleted_method"
            ),
            lambda d: d["hazards"][0]["verification_tests"].append(
                "clinical.tests.test_api.MissingClass.test_anything"
            ),
            lambda d: d["hazards"][0].update(residual_risk=""),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                broken = copy.deepcopy(base)
                mutate(broken)
                with self.assertRaises(ValueError):
                    verify_hazard_log(broken)

    def test_cli_check_runs_standalone_without_django_or_network(self):
        env = {**os.environ, "PYTHONUTF8": "1"}
        res = subprocess.run(
            [sys.executable, "-m", "clinical.evaluation.safety_traceability", "--check"],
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
        self.assertEqual(summary["hazards_total"], 12)
        self.assertTrue(summary["all_links_resolved"])
        self.assertFalse(summary["clinical_certification_claimed"])
