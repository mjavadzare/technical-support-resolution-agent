from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from uuid import uuid4

from django.db import connection, connections
from django.test import TransactionTestCase, override_settings

from clinical.extraction_service import propose
from clinical.fixtures import traceable_example
from clinical.models import (
    AdministrativeReview,
    ClinicalOrganization,
    CoordinatorReview,
    ExtractionRun,
    PacketExport,
    ReferralPacket,
)
from clinical.services import assessment_for, complete_packet, import_packet
from clinical.tests.test_api import principal
from clinical.tests.test_contract import complete_packet as authored_packet
from clinical.workflow import create_snapshot, export_packet, review_sources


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

    def test_same_extraction_request_serializes_one_run_without_changing_packet(self):
        packet = self.traceable()
        body = self.context(packet)
        results = self.parallel(lambda: propose(self.coordinator, packet.pk, **body))
        self.assertEqual(len({run.pk for run, _ in results}), 1)
        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual(ExtractionRun.objects.count(), 1)
        packet.refresh_from_db()
        self.assertEqual(packet.version, 1)
        self.assertFalse(CoordinatorReview.objects.exists())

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

    def traceable(self):
        payload, evidence = traceable_example()
        return create_snapshot(
            self.coordinator, request_id=str(uuid4()), packet=payload, evidence=evidence
        )[0]

    def context(self, packet):
        packet.refresh_from_db()
        return {
            "request_id": str(uuid4()),
            "expected_version": packet.version,
            "input_sha256": packet.input_sha256,
            "assessment_sha256": assessment_for(packet)["assessment_sha256"],
        }

    def test_same_source_review_and_export_replays_have_one_record_each(self):
        packet = self.traceable()
        body = self.context(packet) | {"comment": "Synthetic concurrent source review."}
        results = self.parallel(lambda: review_sources(self.coordinator, packet.pk, **body))
        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual(CoordinatorReview.objects.count(), 1)
        complete_packet(
            self.clinician,
            packet.pk,
            **(self.context(packet) | {"comment": "Synthetic clinician administrative review."}),
        )
        body = self.context(packet)
        results = self.parallel(lambda: export_packet(self.clinician, packet.pk, **body))
        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual(len({artifact.pk for artifact, _ in results}), 1)
        self.assertEqual(PacketExport.objects.count(), 1)

    def test_concurrent_different_corrections_cannot_fork_the_snapshot_chain(self):
        import copy

        from clinical.services import ClinicalPolicyError

        packet = self.traceable()
        body = self.context(packet)
        payload = copy.deepcopy(packet.payload)
        payload["documents"][1]["text"] += " Synthetic correction."

        def attempt():
            try:
                create_snapshot(
                    self.coordinator,
                    parent_id=packet.pk,
                    **(body | {"request_id": str(uuid4())}),
                    packet=payload,
                    evidence=packet.evidence,
                    comment="Concurrent synthetic correction.",
                )
                return "created"
            except ClinicalPolicyError as error:
                return error.policy_code

        self.assertCountEqual(self.parallel(attempt), ["created", "CLINICAL_PACKET_SUPERSEDED"])
        self.assertEqual(ReferralPacket.objects.filter(parent=packet).count(), 1)

    def test_concurrent_fhir_dispatch_claims_serialize_single_active_lease(self):
        import json

        import httpx

        from clinical.fhir_r4 import FhirSandboxClient
        from clinical.models import FhirExportDispatch
        from clinical.operations import create_fhir_dispatch, execute_fhir_dispatch
        from clinical.services import ClinicalPolicyError

        packet = self.traceable()
        review_sources(
            self.coordinator,
            packet.pk,
            **(self.context(packet) | {"comment": "Synthetic concurrent source review."}),
        )
        complete_packet(
            self.clinician,
            packet.pk,
            **(self.context(packet) | {"comment": "Synthetic clinician administrative review."}),
        )
        target = "http://127.0.0.1:8080/fhir"
        dispatch, created = create_fhir_dispatch(
            self.clinician,
            packet.pk,
            **self.context(packet),
            target_base_url=target,
        )
        self.assertTrue(created)

        post_count = 0

        def handler(request):
            nonlocal post_count
            if request.method == "POST":
                post_count += 1
                body = json.loads(request.content)
                return httpx.Response(
                    201,
                    json={
                        "resourceType": "Bundle",
                        "id": "pg-concurrent-bundle-1",
                        "identifier": body["identifier"],
                    },
                )
            return httpx.Response(404)

        def run_worker():
            with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                sandbox = FhirSandboxClient(target, client=client, auth_token="pg-test-secret")
                try:
                    res = execute_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
                    return res.state
                except ClinicalPolicyError as err:
                    return err.policy_code

        outcomes = self.parallel(run_worker)
        self.assertEqual(post_count, 1)
        self.assertIn(FhirExportDispatch.State.DELIVERED, outcomes)
        self.assertTrue(
            all(
                o in (FhirExportDispatch.State.DELIVERED, "CLINICAL_DISPATCH_LEASE_ACTIVE")
                for o in outcomes
            )
        )
        dispatch.refresh_from_db()
        self.assertEqual(dispatch.state, FhirExportDispatch.State.DELIVERED)
        self.assertEqual(dispatch.attempts, 1)
        self.assertEqual(dispatch.lease_owner, "")
        self.assertIsNone(dispatch.lease_expires_at)

    def test_concurrent_audit_event_appends_produce_linear_verified_hash_chain(self):
        from clinical.models import ClinicalAuditEvent
        from clinical.operations import record_audit_event, verify_clinical_audit_chain

        org = self.coordinator.clinicalmembership.organization

        def append_batch():
            seqs = []
            for idx in range(4):
                ev = record_audit_event(
                    organization=org,
                    actor=self.clinician,
                    actor_role="clinician",
                    event_type="fhir_export_mapped",
                    metadata={"http_status": 200 + idx},
                )
                seqs.append(ev.sequence)
            return seqs

        batches = self.parallel(append_batch)
        all_seqs = sorted(batches[0] + batches[1])
        self.assertEqual(all_seqs, [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(ClinicalAuditEvent.objects.filter(organization=org).count(), 8)
        report = verify_clinical_audit_chain(organization_id=org.pk)
        self.assertTrue(report["verified"])
        self.assertEqual(report["events_checked"], 8)
