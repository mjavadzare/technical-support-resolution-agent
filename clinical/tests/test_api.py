import copy
import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from clinical.ingestion import inspect_packet
from clinical.models import (
    AdministrativeReview,
    ClinicalMembership,
    ClinicalOrganization,
    ReferralPacket,
)
from clinical.tests.test_contract import complete_packet, examples
from support.demo import ensure_organization, ensure_principal
from support.models import Membership

ROOT = "/api/clinical/v1/"


def principal(organization, role):
    user = get_user_model().objects.create_user(username="clinical-" + uuid.uuid4().hex)
    user.set_unusable_password()
    user.save(update_fields=["password"])
    ClinicalMembership.objects.create(user=user, organization=organization, role=role)
    return user


@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class ClinicalAPITests(TestCase):
    def setUp(self):
        self.organization = ClinicalOrganization.objects.create(name="Fictional clinic A")
        self.coordinator = principal(self.organization, "coordinator")
        self.clinician = principal(self.organization, "clinician")
        self.other = ClinicalOrganization.objects.create(name="Fictional clinic B")
        self.foreign = principal(self.other, "clinician")
        self.support_user = ensure_principal(
            "support-no-clinical-access",
            ensure_organization("support-only"),
            Membership.Role.OPERATOR,
        )
        self.client = APIClient()
        self.login(self.coordinator)

    def login(self, user):
        token = Token.objects.get_or_create(user=user)[0]
        self.client.credentials(HTTP_AUTHORIZATION="Token " + token.key)

    def import_case(self, payload=None, request_id=None):
        self.login(self.coordinator)
        return self.client.post(
            ROOT + "packets/",
            {"request_id": request_id or str(uuid.uuid4()), "packet": payload or complete_packet()},
            format="json",
        )

    def review_body(self, data):
        return {
            "request_id": str(uuid.uuid4()),
            "expected_version": data["version"],
            "input_sha256": data["input_sha256"],
            "assessment_sha256": data["assessment"]["assessment_sha256"],
            "comment": "Synthetic administrative review; medical content not assessed.",
        }

    def test_readiness_does_not_complete_without_explicit_clinician_review(self):
        response = self.import_case()
        self.assertEqual(response.status_code, 201)
        data = response.data
        self.assertEqual(data["state"], "ready_for_clinician_review")
        self.assertIsNone(data["review"])
        self.assertFalse(data["export_available"])
        self.assertEqual(data["clinical_validity"], "not_assessed")
        body = self.review_body(data)
        url = ROOT + f"packets/{data['packet_id']}/complete/"
        self.assertEqual(self.client.post(url, body, format="json").status_code, 404)
        self.login(self.clinician)
        approved = self.client.post(url, body, format="json")
        self.assertEqual(approved.status_code, 201, approved.data)
        self.assertEqual(approved.data["state"], "administratively_complete")
        self.assertEqual(approved.data["version"], 2)
        self.assertEqual(approved.data["review"]["input_sha256"], data["input_sha256"])
        self.assertEqual(approved.data["clinical_validity"], "not_assessed")
        self.assertEqual(self.client.post(url, body, format="json").status_code, 200)
        self.assertEqual(AdministrativeReview.objects.count(), 1)
        self.assertEqual(
            self.client.post(url, body | {"comment": "Changed reviewed text"}, format="json").data[
                "error"
            ]["code"],
            "CLINICAL_IDEMPOTENCY_CONFLICT",
        )
        self.assertEqual(
            self.client.post(url, body | {"request_id": str(uuid.uuid4())}, format="json").data[
                "error"
            ]["code"],
            "CLINICAL_ALREADY_REVIEWED",
        )

    def test_mismatch_and_explicit_unknowns_block_even_an_authorized_clinician(self):
        for case in examples():
            if not case["expected_issue_codes"]:
                continue
            data = self.import_case(case["packet"]).data
            self.assertEqual(data["state"], "needs_clarification")
            self.login(self.clinician)
            response = self.client.post(
                ROOT + f"packets/{data['packet_id']}/complete/",
                self.review_body(data),
                format="json",
            )
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.data["error"]["code"], "CLINICAL_PACKET_INCOMPLETE")
            packet = ReferralPacket.objects.get(pk=data["packet_id"])
            self.assertEqual(packet.payload, case["packet"])
            self.assertEqual(packet.version, 1)
        self.assertFalse(AdministrativeReview.objects.exists())

    def test_support_roles_foreign_organizations_inactive_and_revoked_roles_are_denied(self):
        data = self.import_case().data
        url = ROOT + f"packets/{data['packet_id']}/"
        for user in [self.foreign, self.support_user]:
            self.login(user)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(
                self.client.post(
                    url + "complete/", self.review_body(data), format="json"
                ).status_code,
                404,
            )
        self.login(self.foreign)
        self.assertEqual(self.client.get(ROOT + "packets/").data["total"], 0)
        self.login(self.clinician)
        ClinicalMembership.objects.filter(user=self.clinician).update(role="coordinator")
        self.assertEqual(
            self.client.post(url + "complete/", self.review_body(data), format="json").status_code,
            404,
        )
        get_user_model().objects.filter(pk=self.clinician.pk).update(is_active=False)
        self.assertEqual(self.client.get(url).status_code, 401)
        self.login(self.coordinator)
        self.assertEqual(self.client.get("/api/operator/me/").status_code, 404)

    def test_clinician_cannot_import_and_unauthenticated_access_is_rejected(self):
        self.login(self.clinician)
        response = self.client.post(
            ROOT + "packets/",
            {"request_id": str(uuid.uuid4()), "packet": complete_packet()},
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        self.client.credentials()
        self.assertEqual(self.client.get(ROOT + "me/").status_code, 401)

    @override_settings(CLINICAL_SANDBOX_ENABLED=False)
    def test_disabled_sandbox_is_unavailable_even_with_valid_clinical_token(self):
        for method, path in [("get", "me/"), ("get", "packets/"), ("post", "packets/")]:
            self.assertEqual(getattr(self.client, method)(ROOT + path).status_code, 404)
        self.assertFalse(ReferralPacket.objects.exists())

    def test_import_replay_is_stable_and_conflicting_input_does_not_overwrite(self):
        request_id = str(uuid.uuid4())
        data = self.import_case(request_id=request_id).data
        repeated = self.import_case(request_id=request_id)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.data["packet_id"], data["packet_id"])
        changed = complete_packet()
        changed["documents"][0]["text"] += " Different input."
        conflict = self.import_case(changed, request_id)
        self.assertEqual(conflict.data["error"]["code"], "CLINICAL_IDEMPOTENCY_CONFLICT")
        self.assertEqual(ReferralPacket.objects.count(), 1)
        packet = ReferralPacket.objects.get()
        self.assertEqual(packet.payload, complete_packet())
        packet.payload = changed
        with self.assertRaises(ValidationError):
            packet.save()
        self.assertEqual(
            self.client.patch(
                ROOT + f"packets/{data['packet_id']}/", {}, format="json"
            ).status_code,
            405,
        )

    def test_stale_or_coerced_context_cannot_create_review(self):
        data = self.import_case().data
        body = self.review_body(data)
        url = ROOT + f"packets/{data['packet_id']}/complete/"
        self.login(self.clinician)
        for changes, expected in [
            ({"expected_version": 2}, "CLINICAL_STALE_REVIEW"),
            ({"input_sha256": "0" * 64}, "CLINICAL_STALE_REVIEW"),
            ({"assessment_sha256": "0" * 64}, "CLINICAL_STALE_REVIEW"),
            ({"expected_version": "1"}, "CLINICAL_INVALID_ARGUMENT"),
            ({"expected_version": True}, "CLINICAL_INVALID_ARGUMENT"),
            ({"extra": "value"}, "CLINICAL_INVALID_ARGUMENT"),
        ]:
            with self.subTest(changes=changes):
                response = self.client.post(url, body | changes, format="json")
                self.assertEqual(response.data["error"]["code"], expected)
        self.assertFalse(AdministrativeReview.objects.exists())

    def test_policy_change_after_loading_review_context_requires_a_refresh(self):
        data = self.import_case().data
        self.login(self.clinician)
        with patch("clinical.pipeline.PIPELINE_VERSION", "changed-pipeline"):
            response = self.client.post(
                ROOT + f"packets/{data['packet_id']}/complete/",
                self.review_body(data),
                format="json",
            )
        self.assertEqual(response.data["error"]["code"], "CLINICAL_STALE_REVIEW")
        self.assertFalse(AdministrativeReview.objects.exists())

    def test_completed_review_remains_append_only_and_cannot_be_reused_after_policy_change(self):
        data = self.import_case().data
        self.login(self.clinician)
        url = ROOT + f"packets/{data['packet_id']}/"
        body = self.review_body(data)
        self.assertEqual(self.client.post(url + "complete/", body, format="json").status_code, 201)
        review = AdministrativeReview.objects.get()
        review.comment = "An attempted rewrite of the original review."
        with self.assertRaises(ValidationError):
            review.save()
        with patch("clinical.pipeline.PIPELINE_VERSION", "changed-pipeline"):
            self.assertEqual(
                self.client.get(url).data["error"]["code"], "CLINICAL_REVIEW_CONTEXT_CHANGED"
            )
            self.assertEqual(
                self.client.post(url + "complete/", body, format="json").data["error"]["code"],
                "CLINICAL_REVIEW_CONTEXT_CHANGED",
            )
        self.assertEqual(AdministrativeReview.objects.count(), 1)

    def test_stored_input_tampering_fails_closed(self):
        data = self.import_case().data
        changed = copy.deepcopy(data["packet"])
        changed["documents"][0]["text"] += " Tampered."
        ReferralPacket.objects.filter(pk=data["packet_id"]).update(payload=changed)
        self.login(self.clinician)
        url = ROOT + f"packets/{data['packet_id']}/"
        self.assertEqual(
            self.client.get(url).data["error"]["code"], "CLINICAL_PACKET_INTEGRITY_FAILURE"
        )
        self.assertEqual(
            self.client.post(url + "complete/", self.review_body(data), format="json").data[
                "error"
            ]["code"],
            "CLINICAL_PACKET_INTEGRITY_FAILURE",
        )
        self.assertFalse(AdministrativeReview.objects.exists())

    def test_bounded_strict_json_and_private_error_responses(self):
        for raw, expected in [
            ('{"request_id":"a","request_id":"b"}', 400),
            ('{"value": NaN}', 400),
            ('{"value":1e999}', 400),
            ('{"value":"' + "x" * 74000 + '"}', 413),
            ('{"private-canary": "sensitive-value-canary"}', 400),
        ]:
            response = self.client.post(ROOT + "packets/", raw, content_type="application/json")
            self.assertEqual(response.status_code, expected)
            self.assertNotIn("sensitive-value-canary", str(response.data))
            self.assertNotIn("private-canary", str(response.data))
            self.assertEqual(response["Cache-Control"], "no-store")
        self.assertFalse(ReferralPacket.objects.exists())

    def test_read_only_bounded_queue_and_detail_do_not_create_reviews(self):
        data = self.import_case().data
        count = (ReferralPacket.objects.count(), AdministrativeReview.objects.count())
        self.assertEqual(self.client.get(ROOT + "packets/?limit=1").data["total"], 1)
        queue = self.client.get(ROOT + "packets/?offset=1")
        self.assertEqual(queue.data["results"], [])
        self.assertNotIn("documents", str(queue.data))
        for suffix in ["?limit=51", "?offset=-1", "?secret=x", "?limit=1&limit=2"]:
            self.assertEqual(self.client.get(ROOT + "packets/" + suffix).status_code, 400)
        for _ in range(2):
            response = self.client.get(ROOT + f"packets/{data['packet_id']}/")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(
            count, (ReferralPacket.objects.count(), AdministrativeReview.objects.count())
        )

    def test_source_manifest_and_quality_are_reproducible_without_text_interpretation(self):
        packet = complete_packet("fa")
        first = inspect_packet(packet)
        self.assertEqual(first, inspect_packet(packet))
        self.assertEqual(first["data_quality"]["blocking_issues"], 0)
        self.assertEqual(first["sources"][0]["modality"], "clinical_text")
        self.assertEqual(len(first["sources"][0]["text_sha256"]), 64)
        self.assertNotIn(packet["documents"][0]["text"], str(first))
        packet["documents"][0]["text"] += " "
        second = inspect_packet(packet)
        self.assertNotEqual(first["sources"][0]["text_sha256"], second["sources"][0]["text_sha256"])
        self.assertNotEqual(first["assessment_sha256"], second["assessment_sha256"])

    def test_issue_messages_follow_request_language_without_translating_machine_codes(self):
        packet = complete_packet()
        packet["documents"][0]["patient_reference"] = None
        data = self.import_case(packet).data
        for language in ["en", "fa", "nl", "de", "ja", "ar"]:
            response = self.client.get(
                ROOT + f"packets/{data['packet_id']}/", HTTP_ACCEPT_LANGUAGE=language
            )
            issue = response.data["assessment"]["issues"][0]
            self.assertEqual(issue["code"], "MISSING_DOCUMENT_SUBJECT")
            if language != "en":
                self.assertNotEqual(
                    issue["message"],
                    "The document subject is unknown and requires human clarification.",
                )
