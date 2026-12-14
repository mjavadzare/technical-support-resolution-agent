from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from uuid import uuid4

from django.db import connection, connections
from django.test import TransactionTestCase, override_settings

from clinical.models import AdministrativeReview, ClinicalOrganization, ReferralPacket
from clinical.services import assessment_for, complete_packet, import_packet
from clinical.tests.test_api import principal
from clinical.tests.test_contract import complete_packet as authored_packet


@skipUnless(connection.vendor == "postgresql", "Clinical row-lock checks require PostgreSQL.")
@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class ClinicalConcurrencyTests(TransactionTestCase):
    def setUp(self):
        organization = ClinicalOrganization.objects.create(name="Synthetic concurrent clinic")
        self.coordinator = principal(organization, "coordinator")
        self.clinician = principal(organization, "clinician")

    def parallel(self, operation):
        barrier = Barrier(2)

        def run():
            try:
                barrier.wait(timeout=10)
                return operation()
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(run) for _ in range(2)]
            return [future.result(timeout=20) for future in futures]

    def test_same_import_request_commits_one_immutable_packet(self):
        request_id = str(uuid4())
        results = self.parallel(
            lambda: import_packet(self.coordinator, request_id=request_id, packet=authored_packet())
        )
        self.assertEqual(len({row.pk for row, _ in results}), 1)
        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual(ReferralPacket.objects.count(), 1)

    def test_same_clinician_completion_commits_one_review_and_one_version_transition(self):
        packet, _ = import_packet(
            self.coordinator, request_id=str(uuid4()), packet=authored_packet()
        )
        body = {
            "request_id": str(uuid4()),
            "expected_version": packet.version,
            "input_sha256": packet.input_sha256,
            "assessment_sha256": assessment_for(packet)["assessment_sha256"],
            "comment": "Concurrent synthetic administrative review.",
        }
        results = self.parallel(lambda: complete_packet(self.clinician, packet.pk, **body))
        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual(AdministrativeReview.objects.count(), 1)
        packet.refresh_from_db()
        self.assertEqual((packet.state, packet.version), ("administratively_complete", 2))
