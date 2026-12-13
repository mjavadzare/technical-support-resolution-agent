from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from threading import Barrier, Event, Lock
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.db import connection, connections
from django.test import TransactionTestCase, override_settings

from support.actions import PolicyError
from support.agent.protocol import AgentStop
from support.approvals import review_action
from support.demo import VALID_INPUT, ensure_organization, ensure_principal
from support.feedback import record_feedback
from support.investigations import create_run, run_investigation
from support.models import (
    ActionExecution,
    Approval,
    Feedback,
    InvestigationRun,
    JobEvent,
    Membership,
    ReportArtifact,
    Verification,
)
from support.processing import process_attempt, submit_upload
from support.recovery import execute_retry
from support.tasks import generate_report
from support.tests.recovery_helpers import make_proposal


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row-lock behavior requires PostgreSQL.")
class ConcurrentDeliveryTests(TransactionTestCase):
    @patch("support.processing.publish_dispatch")
    def test_concurrent_deliveries_commit_one_terminal_result(self, mocked):
        organization = ensure_organization("concurrent")
        user = ensure_principal("concurrent", organization, Membership.Role.OPERATOR)
        ticket = submit_upload(user, VALID_INPUT, "Concurrent delivery")
        barrier = Barrier(2)

        def deliver():
            try:
                barrier.wait(timeout=10)
                process_attempt(ticket.job.current_attempt_id)
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(deliver) for _ in range(2)]
            for future in futures:
                future.result(timeout=20)
        self.assertEqual(ReportArtifact.objects.filter(job=ticket.job).count(), 1)
        self.assertEqual(
            JobEvent.objects.filter(job=ticket.job, code="REPORT_GENERATED").count(), 1
        )


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row-lock behavior requires PostgreSQL.")
@override_settings(OPENAI_API_KEY="unit-test-never-sent", OPENAI_MODEL="scripted-test")
class ConcurrentInvestigationTests(TransactionTestCase):
    @patch("support.investigations.publish_run")
    @patch("support.processing.publish_dispatch")
    def test_duplicate_starts_and_deliveries_claim_one_run(self, dispatch, publish):
        organization = ensure_organization("concurrent-agent")
        user = ensure_principal("concurrent-agent", organization, Membership.Role.OPERATOR)
        ticket = submit_upload(user, VALID_INPUT, "Concurrent investigation")
        barrier = Barrier(2)

        def start():
            try:
                barrier.wait(timeout=10)
                run, created = create_run(user, ticket.pk)
                return run.pk, created
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = [
                future.result(timeout=20) for future in [executor.submit(start) for _ in range(2)]
            ]
        self.assertEqual(len({value[0] for value in results}), 1)
        self.assertEqual(sum(value[1] for value in results), 1)
        run_id = results[0][0]
        gate, lock = Event(), Lock()

        class OneCallProvider:
            calls = 0

            def complete(self, *args, **kwargs):
                with lock:
                    self.calls += 1
                gate.wait(timeout=10)
                raise AgentStop("TEST_STOP")

        provider = OneCallProvider()
        barrier = Barrier(2)

        def deliver():
            try:
                barrier.wait(timeout=10)
                return run_investigation(run_id, provider=provider).state
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(deliver) for _ in range(2)]
            done, _ = wait(futures, timeout=10, return_when=FIRST_COMPLETED)
            gate.set()
            self.assertTrue(done)
            for future in futures:
                future.result(timeout=20)
        self.assertEqual(provider.calls, 1)
        self.assertEqual(InvestigationRun.objects.get(pk=run_id).error_code, "TEST_STOP")


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row-lock behavior requires PostgreSQL.")
@override_settings(SIMULATOR_ENABLED=True)
class ConcurrentRecoveryTests(TransactionTestCase):
    def setUp(self):
        self.user, self.ticket, self.action = make_proposal()

    def parallel(self, function):
        barrier = Barrier(2)

        def call(index):
            try:
                barrier.wait(timeout=10)
                return function(index)
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            return [
                future.result(timeout=30)
                for future in [executor.submit(call, index) for index in range(2)]
            ]

    def review(self, decision="approve"):
        return review_action(
            self.user,
            self.ticket.pk,
            self.action.pk,
            decision=decision,
            request_hash=self.action.request_hash,
            expected_job_version=self.action.expected_job_version,
        )

    def test_duplicate_reviews_create_one_immutable_approval(self):
        results = self.parallel(lambda index: self.review()[1])
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(Approval.objects.count(), 1)

    def test_conflicting_reviews_have_one_winner(self):
        def vote(index):
            try:
                self.review("approve" if index == 0 else "reject")
                return "accepted"
            except PolicyError as exc:
                return exc.policy_code

        self.assertEqual(sorted(self.parallel(vote)), ["IDEMPOTENCY_CONFLICT", "accepted"])
        self.assertEqual(Approval.objects.count(), 1)

    def test_concurrent_execution_and_task_delivery_commit_one_retry_and_report(self):
        self.review()
        with patch("support.recovery.publish_dispatch") as publish:
            self.parallel(
                lambda index: (
                    execute_retry(
                        self.user,
                        self.ticket.pk,
                        self.action.pk,
                        request_hash=self.action.request_hash,
                    ).pk
                )
            )
        publish.assert_called_once()
        execution = ActionExecution.objects.get(action=self.action)
        self.assertEqual(self.ticket.job.attempts.count(), 2)
        self.assertEqual(ActionExecution.objects.count(), 1)
        self.parallel(lambda index: generate_report.run(str(execution.attempt_id)))
        self.action.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual((self.action.state, self.ticket.state), ("succeeded", "resolved"))
        self.assertEqual(ReportArtifact.objects.count(), 1)
        self.assertEqual(Verification.objects.filter(ticket=self.ticket, passed=True).count(), 1)

    def feedback(self, request_id):
        return record_feedback(
            self.user,
            self.ticket.pk,
            request_id=request_id,
            expected_ticket_version=self.ticket.version,
            expected_job_version=self.action.expected_job_version,
            run_id=self.action.run_id,
            verdict="correct",
            disposition="keep",
            summary="Operator correction",
            reason="Additional context",
            customer_reply_draft="",
            handoff_target="",
        )

    def test_concurrent_feedback_replay_records_one_review(self):
        request_id = uuid4()
        self.assertEqual(
            sorted(self.parallel(lambda index: self.feedback(request_id)[1])), [False, True]
        )
        self.assertEqual(Feedback.objects.count(), 1)

    def test_correction_and_execution_cannot_both_commit(self):
        self.review()

        def act(index):
            try:
                if index == 0:
                    self.feedback(uuid4())
                    return "corrected"
                execute_retry(
                    self.user, self.ticket.pk, self.action.pk, request_hash=self.action.request_hash
                )
                return "executed"
            except PolicyError as exc:
                return exc.policy_code

        with patch("support.recovery.publish_dispatch"):
            results = self.parallel(act)
        self.assertEqual(sum(value in {"corrected", "executed"} for value in results), 1)
        self.assertEqual(Feedback.objects.count() + ActionExecution.objects.count(), 1)
