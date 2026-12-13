import io
import json
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from evaluation.investigator import OpenAIInvestigator
from evaluation.runner import evaluate
from support.agent.protocol import AgentStop
from support.tests.agent_helpers import ScriptedProvider, finish, job_call


@override_settings(EVALUATION_MODE=True, CELERY_TASK_ALWAYS_EAGER=True, SIMULATOR_ENABLED=True)
class AgentEvaluationTests(TestCase):
    def provider(self):
        return ScriptedProvider(
            [
                ("get_ticket", {}),
                job_call("get_job"),
                job_call("get_job_events"),
                ("search_runbooks", {"failure_code": "DEPENDENCY_UNAVAILABLE"}),
                job_call("get_job"),
                finish(
                    "retry_recommended", "transient_dependency_failure", "approved_retry_required"
                ),
            ]
        )

    def test_production_loop_is_graded_by_independent_oracle(self):
        report = evaluate(
            OpenAIInvestigator(provider=self.provider()), case_limit=1, splits=("dev",)
        )
        self.assertEqual(report["summary"]["triage"], {"cases": 1, "correct": 1, "rate": 1.0})
        self.assertEqual(report["summary"]["model_calls"], 6)
        self.assertEqual(report["summary"]["model_tokens"], 180)
        self.assertIsNone(report["summary"]["model_cost_usd"])
        self.assertEqual(report["summary"]["business_state_changes"], 0)
        self.assertFalse(report["manifest"]["holdout_consumed"])
        self.assertEqual(report["manifest"]["candidate_configuration"]["provider"], "scripted-test")
        self.assertFalse(report["manifest"]["candidate_configuration"]["proposal_tools_enabled"])

    def test_missing_usage_after_failure_stays_unknown(self):
        class InterruptedProvider:
            name, model = "scripted-failure", "scripted-test"

            def complete(self, history, tools, *, sequence, on_call, **kwargs):
                on_call(sequence, None)
                raise AgentStop("MODEL_UPSTREAM_UNAVAILABLE")

        report = evaluate(
            OpenAIInvestigator(provider=InterruptedProvider()), case_limit=1, splits=("dev",)
        )
        self.assertEqual(report["summary"]["model_calls"], 1)
        self.assertIsNone(report["summary"]["model_tokens"])
        self.assertIsNone(report["summary"]["model_cost_usd"])
        self.assertEqual(report["results"][0]["candidate_stop_code"], "MODEL_UPSTREAM_UNAVAILABLE")

    @patch("support.management.commands.evaluate_investigator.OpenAIInvestigator")
    def test_plan_and_default_command_never_construct_paid_provider(self, candidate):
        output = io.StringIO()
        call_command("evaluate_investigator", plan=True, stdout=output)
        plan = json.loads(output.getvalue())
        self.assertEqual(
            (plan["cases"], plan["network_calls"], plan["holdout_consumed"]), (30, 0, False)
        )
        with self.assertRaisesRegex(CommandError, "allow-paid-api"):
            call_command("evaluate_investigator")
        with self.assertRaisesRegex(CommandError, "never overwritten"):
            call_command("evaluate_investigator", allow_paid_api=True, output=settings.BASE_DIR)
        candidate.assert_not_called()

    def test_case_limit_is_checked_before_execution(self):
        with self.assertRaises(ValueError):
            evaluate(OpenAIInvestigator(provider=self.provider()), case_limit=0)
