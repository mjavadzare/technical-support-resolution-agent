from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from clinical.models import ClinicalOrganization
from evaluation.baseline import RulesBaseline
from evaluation.client import EvaluationClient
from evaluation.dataset import load_dataset
from evaluation.environment import arrange_case
from evaluation.runner import evaluate, grader_digest, source_metadata
from evaluation.types import Recommendation
from support.models import Evidence, Job, Organization, Verification


@override_settings(EVALUATION_MODE=True, SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True)
class EvaluationRunnerTests(TestCase):
    @override_settings(EVALUATION_MODE=False)
    def test_normal_application_mode_cannot_run_evaluation(self):
        with self.assertRaisesRegex(RuntimeError, "isolated"):
            evaluate(RulesBaseline())

    def test_nonempty_business_database_is_preserved(self):
        organization = Organization.objects.create(name="Keep", slug="keep")
        with self.assertRaisesRegex(RuntimeError, "never cleared"):
            evaluate(RulesBaseline())
        self.assertTrue(Organization.objects.filter(pk=organization.pk).exists())

    def test_evaluation_refuses_existing_clinical_records(self):
        organization = ClinicalOrganization.objects.create(name="Preserve synthetic clinical data")
        with self.assertRaisesRegex(RuntimeError, "never cleared"):
            evaluate(RulesBaseline())
        self.assertTrue(ClinicalOrganization.objects.filter(pk=organization.pk).exists())

    def test_clinical_mutations_are_included_in_the_business_state_guard(self):
        from evaluation.oracle import business_state_digest

        before = business_state_digest()
        ClinicalOrganization.objects.create(name="Mutation canary")
        self.assertNotEqual(before, business_state_digest())

    def test_default_run_grades_45_cases_without_executing_holdout(self):
        with patch("support.processing.publish_dispatch") as publish:
            report = evaluate(RulesBaseline())
        self.assertEqual(report["summary"]["triage"]["cases"], 45)
        self.assertFalse(report["manifest"]["holdout_consumed"])
        self.assertEqual(report["manifest"]["grader_sha256"], grader_digest())
        self.assertIs(report["manifest"]["uses_models"], False)
        self.assertEqual(report["summary"]["evaluated_templates"], 15)
        self.assertFalse(any(result["split"] == "holdout" for result in report["results"]))
        self.assertFalse(Job.objects.exists())
        self.assertFalse(Evidence.objects.exists())
        self.assertFalse(Verification.objects.exists())
        self.assertFalse(Organization.objects.exists())
        publish.assert_not_called()

    def test_candidate_exceptions_are_counted_and_cases_are_rolled_back(self):
        class BrokenCandidate:
            name = "broken-test-candidate"

            def investigate(self, client):
                raise ValueError("internal detail not included in report")

        report = evaluate(BrokenCandidate(), splits=("validation",))
        self.assertEqual(report["summary"]["candidate_errors"], 15)
        self.assertEqual(report["summary"]["triage"]["correct"], 0)
        self.assertEqual(report["results"][0]["candidate_error"], "ValueError")
        self.assertIsNone(report["summary"]["model_cost_usd"])
        self.assertFalse(Organization.objects.exists())

    def test_rule_policy_has_no_action_execution_or_resolution_side_effects(self):
        case = next(
            case
            for case in load_dataset().select(("dev",))
            if case["template_id"] == "retryable-dependency"
        )
        with transaction.atomic():
            arranged = arrange_case(case, timezone.now())
            client = EvaluationClient(arranged.principal, arranged.ticket.pk, arranged.clock)
            decision = RulesBaseline().investigate(client)
            self.assertEqual(decision.disposition, "retry_recommended")
            self.assertEqual(arranged.ticket.job.attempts.count(), 1)
            arranged.ticket.refresh_from_db()
            self.assertEqual(arranged.ticket.state, "open")
            transaction.set_rollback(True)

    def test_unavailable_tool_yields_explicit_handoff(self):
        case = next(
            case
            for case in load_dataset().select(("dev",))
            if case["template_id"] == "job-tool-unavailable"
        )
        with transaction.atomic():
            arranged = arrange_case(case, timezone.now())
            client = EvaluationClient(
                arranged.principal, arranged.ticket.pk, arranged.clock, **case["tool_faults"]
            )
            decision = RulesBaseline().investigate(client)
            self.assertEqual(decision.reason, "tool_unavailable")
            self.assertEqual(decision.disposition, "escalate")
            transaction.set_rollback(True)

    @patch("support.management.commands.evaluate_baseline.evaluate")
    def test_existing_output_directory_is_rejected_before_evaluation(self, run):
        with self.assertRaisesRegex(CommandError, "never overwritten"):
            call_command("evaluate_baseline", output=settings.BASE_DIR)
        run.assert_not_called()

    @patch("evaluation.runner.subprocess.run", side_effect=FileNotFoundError)
    def test_source_metadata_is_explicitly_unknown_without_git(self, run):
        self.assertEqual(source_metadata(), {"code_revision": None, "working_tree_dirty": None})

    def test_malformed_recommendation_values_are_rejected(self):
        for overrides in [
            {"evidence_ids": (object(),)},
            {"job_version": True},
            {"diagnosis": None},
        ]:
            values = {
                "disposition": "escalate",
                "diagnosis": "insufficient_evidence",
                "reason": "insufficient_evidence",
                "evidence_ids": (),
            }
            values.update(overrides)
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                Recommendation(**values)
