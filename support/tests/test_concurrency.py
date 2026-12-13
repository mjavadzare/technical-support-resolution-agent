from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection, connections
from django.test import TransactionTestCase

from support.demo import VALID_INPUT, ensure_organization, ensure_principal
from support.models import JobEvent, Membership, ReportArtifact
from support.processing import process_attempt, submit_upload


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
