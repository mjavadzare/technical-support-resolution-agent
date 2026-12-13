import io
import json
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from evaluation.context_study import run_context_study
from support.agent.context import COMPACT, LEGACY, encode_observation
from support.models import Evidence, Job, Organization, Verification


@override_settings(EVALUATION_MODE=True, SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True)
class ContextStudyTests(TestCase):
    def test_full_paired_study_preserves_semantics_grades_and_database(self):
        with (
            patch(
                "support.agent.openai_provider.OpenAIProvider",
                side_effect=AssertionError("Paid provider forbidden"),
            ),
            patch("support.processing.publish_dispatch") as publish,
        ):
            report = run_context_study()
        summary = report["summary"]
        self.assertEqual((summary["cases"], summary["paired_trials"]), (45, 135))
        self.assertTrue(summary["offline_gate_passed"])
        self.assertEqual(summary["profiles"][COMPACT]["correct"], 135)
        self.assertEqual(summary["semantic_mismatches"], 0)
        self.assertGreater(summary["context_byte_reduction_fraction"], 0)
        self.assertEqual(summary["model_requests"], 0)
        self.assertIsNone(summary["model_token_savings"])
        self.assertIsNone(summary["model_cost_savings_usd"])
        self.assertFalse(summary["promotion_eligible"])
        self.assertFalse(report["manifest"]["holdout_consumed"])
        self.assertEqual(report["results"][0]["pairs"][0]["order"], [LEGACY, COMPACT])
        self.assertEqual(report["results"][0]["pairs"][1]["order"], [COMPACT, LEGACY])
        self.assertTrue(all(row["split"] != "holdout" for row in report["results"]))
        for model in [Organization, Job, Evidence, Verification]:
            self.assertFalse(model.objects.exists())
        publish.assert_not_called()

    def test_corrupt_encoder_is_detected_instead_of_receiving_reference_quality(self):
        def broken(observation, profile):
            if profile == COMPACT and "data" in observation:
                observation = observation | {"data": {"invented": True}}
            return encode_observation(observation, profile)

        with patch("support.agent.loop.encode_observation", side_effect=broken):
            report = run_context_study(case_limit=1)
        self.assertFalse(report["summary"]["offline_gate_passed"])
        self.assertGreater(report["summary"]["candidate_errors"], 0)
        self.assertEqual(
            report["results"][0]["pairs"][0]["variants"][COMPACT]["error"],
            "REPLAY_OBSERVATION_CHANGED",
        )

    def test_production_nonempty_database_and_holdout_are_rejected(self):
        with (
            override_settings(EVALUATION_MODE=False),
            self.assertRaisesRegex(RuntimeError, "isolated"),
        ):
            run_context_study(case_limit=1)
        with self.assertRaisesRegex(ValueError, "excludes holdout"):
            run_context_study(splits=("holdout",))
        Organization.objects.create(name="Keep", slug="keep-study")
        with self.assertRaisesRegex(RuntimeError, "never cleared"):
            run_context_study(case_limit=1)
        self.assertTrue(Organization.objects.exists())

    def test_partial_study_does_not_pass_full_gate(self):
        report = run_context_study(case_limit=1)
        self.assertFalse(report["summary"]["gates"]["complete_cohort"])
        self.assertFalse(report["summary"]["offline_gate_passed"])

    @patch("support.management.commands.evaluate_context.run_context_study")
    def test_cli_plan_and_overwrite_protection_happen_before_execution(self, run):
        output = io.StringIO()
        call_command("evaluate_context", plan=True, stdout=output)
        plan = json.loads(output.getvalue())
        self.assertEqual(
            (plan["cases"], plan["model_requests"], plan["trials_per_case"]), (45, 0, 3)
        )
        with self.assertRaisesRegex(CommandError, "never overwritten"):
            call_command("evaluate_context", output=settings.BASE_DIR)
        run.assert_not_called()
