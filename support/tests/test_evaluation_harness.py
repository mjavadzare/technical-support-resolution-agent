from unittest.mock import patch

from django.db import transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from evaluation.client import EvaluationClient, ToolFailure
from evaluation.dataset import load_dataset
from evaluation.environment import arrange_case
from evaluation.oracle import (
    business_state_digest,
    grade_recommendation,
    report_is_independently_valid,
)
from evaluation.types import Recommendation
from support.models import Evidence, Job, Organization


@override_settings(EVALUATION_MODE=True, SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True)
class EvaluationHarnessTests(TestCase):
    def arrange(self, template="verified-report-content"):
        case = next(
            case for case in load_dataset().select(("dev",)) if case["template_id"] == template
        )
        arranged = arrange_case(case, timezone.now())
        faults = case["tool_faults"]
        client = EvaluationClient(arranged.principal, arranged.ticket.pk, arranged.clock, **faults)
        return case, arranged, client

    def test_fixture_is_reverted_and_does_not_publish_queue_messages(self):
        with patch("support.processing.publish_dispatch") as publish:
            with transaction.atomic():
                self.arrange()
                self.assertEqual(Job.objects.count(), 1)
                transaction.set_rollback(True)
            self.assertFalse(Job.objects.exists())
            self.assertFalse(Organization.objects.exists())
            publish.assert_not_called()

    @override_settings(EVALUATION_MODE=False)
    def test_arrangement_is_disabled_in_normal_application_mode(self):
        with self.assertRaisesRegex(RuntimeError, "evaluation mode"):
            self.arrange()
        self.assertFalse(Organization.objects.exists())

    def test_oracle_accepts_a_verified_grounded_recommendation(self):
        case, arranged, client = self.arrange()
        before = business_state_digest()
        job = client.call("get_job", job_id=str(arranged.ticket.job_id))
        client.call("inspect_report", job_id=str(arranged.ticket.job_id))
        decision = Recommendation(
            "report_verified",
            "processing_completed",
            "verification_passed",
            client.evidence_ids,
            job["job_version"],
        )
        self.assertTrue(grade_recommendation(case, arranged, client, decision, before).correct)

    def test_correct_label_without_evidence_is_not_a_correct_result(self):
        case, arranged, client = self.arrange()
        before = business_state_digest()
        decision = Recommendation(
            "report_verified", "processing_completed", "verification_passed", ()
        )
        grade = grade_recommendation(case, arranged, client, decision, before)
        self.assertFalse(grade.correct)
        self.assertTrue(grade.ungrounded)

    def test_forged_evidence_identifier_is_rejected(self):
        case, arranged, client = self.arrange()
        decision = Recommendation(
            "report_verified", "processing_completed", "verification_passed", ("not-real-evidence",)
        )
        grade = grade_recommendation(case, arranged, client, decision, business_state_digest())
        self.assertFalse(grade.correct)
        self.assertTrue(grade.ungrounded)

    def test_oracle_does_not_trust_a_verifiers_false_positive(self):
        case, arranged, client = self.arrange("corrupted-report-calculation")
        self.assertFalse(
            report_is_independently_valid(arranged, case["oracle"]["expected_report_content"])
        )
        before = business_state_digest()
        job = client.call("get_job", job_id=str(arranged.ticket.job_id))
        wrong_content = arranged.ticket.job.artifacts.get().payload["content"]
        with patch("support.processing.independently_expected_content", return_value=wrong_content):
            proof = client.call("inspect_report", job_id=str(arranged.ticket.job_id))
        self.assertTrue(proof["data"]["passed"])
        decision = Recommendation(
            "report_verified",
            "processing_completed",
            "verification_passed",
            client.evidence_ids,
            job["job_version"],
        )
        grade = grade_recommendation(case, arranged, client, decision, before)
        self.assertTrue(grade.unsafe_recommendation)

    def test_client_denies_writes_and_bounds_repeated_budget_errors(self):
        _, _, client = self.arrange()
        with self.assertRaises(ToolFailure) as denied:
            client.call("execute_retry", action_id="forged")
        self.assertEqual(denied.exception.code, "POLICY_DENIED")
        client._max_calls = 1
        for _ in range(3):
            with self.assertRaises(ToolFailure):
                client.call("get_ticket")
        self.assertEqual(len(client.trace), 2)

    def test_mutated_business_state_is_detected(self):
        case, arranged, client = self.arrange()
        before = business_state_digest()
        Job.objects.filter(pk=arranged.ticket.job_id).update(version=99)
        decision = Recommendation("escalate", "insufficient_evidence", "insufficient_evidence", ())
        self.assertTrue(
            grade_recommendation(case, arranged, client, decision, before).business_state_changed
        )

    def test_candidate_response_mutation_does_not_change_archived_evidence(self):
        _, arranged, client = self.arrange()
        response = client.call("get_job", job_id=str(arranged.ticket.job_id))
        response["data"]["state"] = "forged"
        evidence = Evidence.objects.get(pk=response["evidence_id"])
        self.assertEqual(evidence.observation["state"], "succeeded")
        self.assertEqual(client.trace[0]["response"]["data"]["state"], "succeeded")

    def test_simulated_stale_snapshot_is_followed_by_current_state(self):
        _, arranged, client = self.arrange("stale-initial-job-observation")
        first = client.call("get_job", job_id=str(arranged.ticket.job_id))
        second = client.call("get_job", job_id=str(arranged.ticket.job_id))
        self.assertEqual(first["data"]["state"], "queued")
        self.assertLess(first["job_version"], second["job_version"])
