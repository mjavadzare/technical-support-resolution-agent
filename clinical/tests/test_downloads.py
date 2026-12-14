from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from clinical.contracts import input_digest
from clinical.downloads import COOKIE
from clinical.models import ClinicalMembership
from clinical.tests import test_workflow as helpers


@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class ClinicalDownloadTests(TestCase):
    setUp = helpers.TraceableWorkflowTests.setUp
    login = helpers.TraceableWorkflowTests.login
    review_body = helpers.TraceableWorkflowTests.review_body
    create = helpers.TraceableWorkflowTests.create
    action = helpers.TraceableWorkflowTests.action
    coordinated = helpers.TraceableWorkflowTests.coordinated
    completed = helpers.TraceableWorkflowTests.completed
    export_body = helpers.TraceableWorkflowTests.export_body
    replacement_body = helpers.TraceableWorkflowTests.replacement_body

    def prepared(self):
        data = self.completed()
        response = self.action(data, "export", self.export_body(data))
        self.assertEqual(response.status_code, 201)
        return data, response

    def test_attachment_download_is_scoped_signed_no_store_and_checksummed(self):
        data, response = self.prepared()
        cookie = response.cookies[COOKIE]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Strict")
        self.assertEqual(cookie["max-age"], 60)
        self.assertEqual(cookie["path"], response.data["download_url"])
        self.assertNotIn("Token ", cookie.value)
        self.client.credentials()
        downloaded = self.client.get(response.data["download_url"])
        self.assertEqual(downloaded.status_code, 200, downloaded.content)
        self.assertIn("attachment;", downloaded["Content-Disposition"])
        self.assertIn("no-store", downloaded["Cache-Control"])
        self.assertEqual(downloaded.json()["body_sha256"], input_digest(downloaded.json()["body"]))
        self.assertEqual(downloaded.json()["packet_id"], data["packet_id"])
        self.assertEqual(APIClient().get(response.data["download_url"]).status_code, 401)
        self.assertEqual(
            self.client.get("/api/clinical/v1/downloads/" + str(uuid4()) + "/").status_code, 401
        )
        self.assertEqual(self.client.get("/api/clinical/v1/me/").status_code, 401)
        self.assertEqual(self.client.delete(response.data["download_url"]).status_code, 204)
        self.assertEqual(self.client.get(response.data["download_url"]).status_code, 401)

    def test_expiry_revocation_and_role_changes_invalidate_download_capability(self):
        _, response = self.prepared()
        url = response.data["download_url"]
        with patch("django.core.signing.time.time", return_value=10**12):
            self.assertEqual(self.client.get(url).status_code, 401)
        original = self.client.cookies[COOKIE].value
        self.client.cookies[COOKIE] = original + "tamper"
        self.assertEqual(self.client.get(url).status_code, 401)
        self.client.cookies[COOKIE] = original
        ClinicalMembership.objects.filter(user=self.clinician).update(role="coordinator")
        self.assertEqual(self.client.get(url).status_code, 404)
        ClinicalMembership.objects.filter(user=self.clinician).update(role="clinician")
        from rest_framework.authtoken.models import Token

        Token.objects.filter(user=self.clinician).delete()
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_correction_after_preparation_blocks_native_download_of_old_current_packet(self):
        data, response = self.prepared()
        self.login(self.coordinator)
        newer = self.action(data, "revisions", self.replacement_body(data))
        self.assertEqual(newer.status_code, 201)
        # Native downloads use only the one-artifact cookie and freshly recheck its owner.
        self.client.credentials()
        denied = self.client.get(response.data["download_url"])
        self.assertEqual(denied.status_code, 409)
        self.assertEqual(denied.data["error"]["code"], "CLINICAL_PACKET_SUPERSEDED")
