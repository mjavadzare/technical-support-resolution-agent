import copy
import uuid
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from clinical.contracts import input_digest
from clinical.fixtures import traceable_example
from clinical.models import AdministrativeReview, CoordinatorReview, PacketExport, ReferralPacket
from clinical.tests import test_api as helpers
from clinical.tests.test_api import ROOT


@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class TraceableWorkflowTests(TestCase):
    setUp = helpers.ClinicalAPITests.setUp
    login = helpers.ClinicalAPITests.login
    review_body = helpers.ClinicalAPITests.review_body

    def create(self, language="en", missing=False):
        self.login(self.coordinator)
        packet, evidence = traceable_example(language, missing=missing)
        response = self.client.post(
            ROOT + "workflows/",
            {
                "request_id": str(uuid.uuid4()),
                "packet": packet,
                "evidence": evidence,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def action(self, data, action, body=None):
        return self.client.post(
            ROOT + f"packets/{data['packet_id']}/{action}/",
            body or self.review_body(data),
            format="json",
        )

    def coordinated(self, language="en"):
        data = self.create(language)
        response = self.action(data, "source-review")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def completed(self, language="en"):
        data = self.coordinated(language)
        self.login(self.clinician)
        response = self.action(data, "complete")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def export_body(self, data):
        body = self.review_body(data)
        del body["comment"]
        return body

    def test_sources_resolve_and_both_reviews_are_required_in_all_languages(self):
        for language in ["en", "fa", "nl", "de", "ja", "ar"]:
            data = self.create(language)
            source = data["workflow"]["sources"][0]
            self.assertEqual(source["packet_revision"], 1)
            self.assertEqual(
                source["document_sha256"], input_digest(data["packet"]["documents"][0])
            )
            self.login(self.clinician)
            self.assertEqual(self.action(data, "complete").status_code, 409)
            self.assertEqual(self.action(data, "export", self.export_body(data)).status_code, 409)
            self.login(self.coordinator)
            body = self.review_body(data)
            reviewed = self.action(data, "source-review", body)
            self.assertEqual(reviewed.status_code, 201)
            self.assertEqual(self.action(data, "source-review", body).status_code, 200)
            self.assertEqual(self.action(data, "complete").status_code, 404)
            self.login(self.clinician)
            completed = self.action(reviewed.data, "complete")
            self.assertTrue(completed.data["export_available"])
            self.assertEqual(completed.data["version"], 3)

    def test_citations_reject_invented_offsets_wrong_document_hash_and_patient(self):
        packet, evidence = traceable_example("ja")
        for changes in [
            {"start": True},
            {"end": 9000},
            {"document_sha256": "0" * 64},
            {"document_id": []},
            {"start": 0},
            {"extra": "ignored?"},
        ]:
            altered = copy.deepcopy(evidence)
            altered["referrer"].update(changes)
            response = self.client.post(
                ROOT + "workflows/",
                {
                    "request_id": str(uuid.uuid4()),
                    "packet": packet,
                    "evidence": altered,
                },
                format="json",
            )
            self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(ReferralPacket.objects.exists())
        data = self.create(missing=True)
        self.assertEqual(self.action(data, "source-review").status_code, 409)
        self.assertIsNone(data["workflow"]["coordinator_review"])

    def replacement_body(self, data):
        packet = copy.deepcopy(data["packet"])
        packet["documents"][1]["text"] += "\nSynthetic corrected attachment."
        return self.review_body(data) | {
            "packet": packet,
            "evidence": data["assessment"]["traceability"]["evidence"],
        }

    def test_correction_is_immutable_retains_history_and_invalidates_review_and_exports(self):
        data = self.completed("ar")
        body = self.export_body(data)
        exported = self.action(data, "export", body)
        self.assertEqual(exported.status_code, 201)
        self.assertEqual(self.action(data, "export", body).data, exported.data)
        self.assertEqual(PacketExport.objects.count(), 1)
        self.assertEqual(exported.data["body_sha256"], input_digest(exported.data["body"]))
        self.login(self.coordinator)
        correction = self.replacement_body(data)
        newer = self.action(data, "revisions", correction)
        self.assertEqual(newer.status_code, 201, newer.data)
        self.assertEqual(self.action(data, "revisions", correction).data, newer.data)
        self.assertEqual(newer.data["revision"], 2)
        self.assertEqual(newer.data["workflow"]["parent_id"], data["packet_id"])
        self.assertIsNone(newer.data["review"])
        self.assertIsNone(newer.data["workflow"]["coordinator_review"])
        old = self.client.get(ROOT + f"packets/{data['packet_id']}/").data
        self.assertFalse(old["is_current"])
        self.assertFalse(old["export_available"])
        self.assertIsNotNone(old["review"])
        self.assertEqual(old["packet"], data["packet"])
        self.login(self.clinician)
        for action, action_body in [("export", body), ("complete", self.review_body(data))]:
            self.assertEqual(
                self.action(data, action, action_body).data["error"]["code"],
                "CLINICAL_PACKET_SUPERSEDED",
            )
        self.assertEqual(self.action(newer.data, "complete").status_code, 409)
        self.assertEqual(AdministrativeReview.objects.count(), 1)
        self.assertEqual(CoordinatorReview.objects.count(), 1)
        self.assertEqual(PacketExport.objects.count(), 1)

    def test_replacement_rejects_stale_context_noop_identity_change_and_reused_request(self):
        data = self.create()
        original = self.replacement_body(data)
        for changes, expected in [
            ({"expected_version": True}, 400),
            ({"expected_version": 2}, 409),
            ({"assessment_sha256": "0" * 64}, 409),
            ({"packet": data["packet"]}, 400),
        ]:
            self.assertEqual(
                self.action(data, "revisions", original | changes).status_code, expected
            )
        changed = copy.deepcopy(original)
        changed["packet"]["patient"]["synthetic_id"] = "SYN-PATIENT-999"
        changed["evidence"] = {key: None for key in changed["evidence"]}
        self.assertEqual(self.action(data, "revisions", changed).status_code, 400)
        self.assertEqual(self.action(data, "revisions", original).status_code, 201)
        changed = copy.deepcopy(original)
        changed["comment"] += " changed"
        self.assertEqual(
            self.action(data, "revisions", changed).data["error"]["code"],
            "CLINICAL_IDEMPOTENCY_CONFLICT",
        )
        self.assertEqual(ReferralPacket.objects.count(), 2)

    def test_export_and_source_review_are_scoped_and_policy_bound(self):
        data = self.completed()
        for user in [self.foreign, self.support_user]:
            self.login(user)
            self.assertEqual(self.action(data, "export", self.export_body(data)).status_code, 404)
            self.assertEqual(self.action(data, "source-review").status_code, 404)
            self.assertEqual(
                self.action(data, "revisions", self.replacement_body(data)).status_code, 404
            )
        self.login(self.coordinator)
        self.assertEqual(self.action(data, "export", self.export_body(data)).status_code, 404)
        self.login(self.clinician)
        with patch("clinical.evidence.WORKFLOW_VERSION", "changed-policy"):
            self.assertEqual(self.action(data, "export", self.export_body(data)).status_code, 409)
        self.assertFalse(PacketExport.objects.exists())

    def test_persisted_exports_and_coordinator_reviews_are_append_only_and_tamper_checked(self):
        data = self.completed()
        response = self.action(data, "export", self.export_body(data))
        artifact = PacketExport.objects.get(pk=response.data["export_id"])
        artifact.body["clinical_validity"] = "verified"
        with self.assertRaises(ValidationError):
            artifact.save()
        review = CoordinatorReview.objects.get()
        with self.assertRaises(ValidationError):
            review.save()
        PacketExport.objects.filter(pk=artifact.pk).update(body=artifact.body)
        self.assertEqual(
            self.action(
                data, "export", self.export_body(data) | {"request_id": str(artifact.request_id)}
            ).data["error"]["code"],
            "CLINICAL_PACKET_INTEGRITY_FAILURE",
        )
