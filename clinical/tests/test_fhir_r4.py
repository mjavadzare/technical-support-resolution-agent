import base64
import copy
import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import httpx
from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings

from clinical.fhir_r4 import (
    CONFORMANCE_CLAIM,
    EXPORT_ENVELOPE_VERSION,
    FHIR_VERSION,
    FhirContractError,
    FhirSandboxClient,
    FhirSandboxError,
    _synthetic_reviewed_export,
    idempotency_key_for,
    map_export_to_fhir_r4,
    validate_fhir_r4_bundle,
    validate_sandbox_base_url,
)
from clinical.fixtures import traceable_example
from clinical.models import PacketExport
from clinical.tests import test_api as helpers
from clinical.tests.test_api import ROOT


class FhirR4MappingAndSandboxTests(SimpleTestCase):
    def test_six_language_fhir_r4_mapping_preserves_unicode_and_is_deterministic(self):
        recorded = "2026-12-15T12:00:00Z"
        for language in ("en", "fa", "nl", "de", "ja", "ar"):
            with self.subTest(language=language):
                export_body = _synthetic_reviewed_export(language)
                first = map_export_to_fhir_r4(export_body, recorded=recorded)
                second = map_export_to_fhir_r4(export_body, recorded=recorded)
                self.assertEqual(first, second)
                self.assertEqual(first["schema_version"], EXPORT_ENVELOPE_VERSION)
                self.assertEqual(first["fhir_version"], FHIR_VERSION)
                self.assertEqual(first["classification"], "synthetic")
                self.assertEqual(first["clinical_validity"], "not_assessed")
                self.assertEqual(first["conformance_claim"], CONFORMANCE_CLAIM)
                self.assertIn("diagnosis", first["unsupported_fields"])
                self.assertIn("external_attachment_urls", first["unsupported_fields"])

                bundle = first["bundle"]
                validate_fhir_r4_bundle(bundle, expected_export_body=export_body)
                sr = bundle["entry"][0]["resource"]
                self.assertEqual(sr["resourceType"], "ServiceRequest")
                self.assertEqual(sr["status"], "draft")
                self.assertEqual(sr["intent"], "proposal")
                self.assertEqual(sr["language"], language)

                doc_entries = [
                    e["resource"]
                    for e in bundle["entry"]
                    if e["resource"]["resourceType"] == "DocumentReference"
                ]
                self.assertEqual(len(doc_entries), len(export_body["packet"]["documents"]))
                for doc_res, src_doc in zip(
                    doc_entries, export_body["packet"]["documents"], strict=True
                ):
                    attachment = doc_res["content"][0]["attachment"]
                    self.assertNotIn("url", attachment)
                    decoded = base64.b64decode(attachment["data"]).decode("utf-8")
                    self.assertEqual(decoded, src_doc["text"])

    def test_validator_rejects_remote_urls_forged_hashes_missing_tags_and_single_role(self):
        export_body = _synthetic_reviewed_export("fa")
        envelope = map_export_to_fhir_r4(export_body, recorded="2026-12-15T12:00:00Z")
        base_bundle = envelope["bundle"]

        def add_attachment_url(bundle):
            bundle["entry"][1]["resource"]["content"][0]["attachment"]["url"] = (
                "https://evil.example/attachment.pdf"
            )

        def external_supporting_ref(bundle):
            bundle["entry"][0]["resource"]["supportingInfo"][0]["reference"] = (
                "https://evil.example/DocumentReference/1"
            )

        def tamper_attachment_data(bundle):
            bundle["entry"][1]["resource"]["content"][0]["attachment"]["data"] = base64.b64encode(
                b"tampered"
            ).decode("ascii")

        def active_order(bundle):
            bundle["entry"][0]["resource"]["status"] = "active"
            bundle["entry"][0]["resource"]["intent"] = "order"

        def remove_tag(bundle):
            bundle["meta"]["tag"] = bundle["meta"]["tag"][:1]

        def same_review_agent(bundle):
            prov = bundle["entry"][-1]["resource"]
            prov["agent"][1]["who"]["identifier"]["value"] = prov["agent"][0]["who"]["identifier"][
                "value"
            ]

        def single_role_agent(bundle):
            prov = bundle["entry"][-1]["resource"]
            prov["agent"][1]["type"]["coding"][0]["code"] = "coordinator"

        for mutate in (
            add_attachment_url,
            external_supporting_ref,
            tamper_attachment_data,
            active_order,
            remove_tag,
            same_review_agent,
            single_role_agent,
        ):
            with self.subTest(mutation=mutate.__name__):
                broken = copy.deepcopy(base_bundle)
                mutate(broken)
                with self.assertRaises(FhirContractError):
                    validate_fhir_r4_bundle(broken, expected_export_body=export_body)

        # Reject unreviewed or tampered export bodies before mapping.
        for bad_export in (
            lambda b: b["assessment"].update(administrative_ready=False),
            lambda b: b.update(clinician_review=None),
            lambda b: b["clinician_review"].update(review_id=b["coordinator_review"]["review_id"]),
            lambda b: b.update(input_sha256="0" * 64),
        ):
            broken_export = copy.deepcopy(export_body)
            bad_export(broken_export)
            with self.assertRaises(FhirContractError):
                map_export_to_fhir_r4(broken_export, recorded="2026-12-15T12:00:00Z")

    def test_sandbox_url_policy_reconciliation_without_duplicates_and_token_redaction(self):
        for bad_url in (
            "",
            "http://fhir.example.org/r4",
            "file:///tmp/fhir",
            "https://user:pass@fhir.example.org/r4",
            "https://fhir.example.org/r4?token=abc",
            "ftp://127.0.0.1/fhir",
        ):
            with self.assertRaises(FhirSandboxError):
                validate_sandbox_base_url(bad_url)
        self.assertEqual(
            validate_sandbox_base_url("http://127.0.0.1:8080/fhir/"), "http://127.0.0.1:8080/fhir"
        )
        self.assertEqual(
            validate_sandbox_base_url("https://sandbox.example.test/fhir"),
            "https://sandbox.example.test/fhir",
        )

        envelope = map_export_to_fhir_r4(
            _synthetic_reviewed_export("ar"), recorded="2026-12-15T12:00:00Z"
        )
        req_id = "22222222-2222-4222-8222-222222222222"
        secret_token = "sandbox-bearer-secret-canary"

        # Case 1: Timeout after commit -> reconcile finds existing bundle, zero duplicate POSTs.
        stored = {}
        calls = []

        def timeout_after_commit(request):
            calls.append(
                (request.method, request.url.path, request.headers.get("X-Idempotency-Key"))
            )
            if request.method == "POST":
                payload = json.loads(request.content)
                ident = payload["identifier"]["value"]
                stored[ident] = {
                    "resourceType": "Bundle",
                    "id": "srv-1",
                    "identifier": payload["identifier"],
                }
                raise httpx.ReadTimeout("simulated post-commit timeout")
            token = request.url.params["identifier"].split("|", 1)[-1]
            entries = [{"resource": stored[token]}] if token in stored else []
            return httpx.Response(
                200, json={"resourceType": "Bundle", "type": "searchset", "entry": entries}
            )

        with httpx.Client(transport=httpx.MockTransport(timeout_after_commit)) as client:
            sandbox = FhirSandboxClient(
                "http://127.0.0.1:8080/fhir", client=client, auth_token=secret_token
            )
            first = sandbox.deliver(envelope, request_id=req_id)
            reconciled = sandbox.reconcile(envelope, request_id=req_id)

        self.assertEqual(first["status"], "unknown_outcome")
        self.assertTrue(first["retry_requires_reconciliation"])
        self.assertEqual(reconciled["status"], "reconciled_existing")
        self.assertTrue(reconciled["duplicate_prevented"])
        self.assertEqual(reconciled["server_bundle_id"], "srv-1")
        self.assertEqual([c[0] for c in calls], ["POST", "GET"])
        self.assertNotIn(secret_token, json.dumps({"first": first, "reconciled": reconciled}))

        # Case 2: 503 before commit -> reconcile sees 0 matches -> retries with same Idempotency-Key.
        post_keys = []
        attempts = 0

        def fail_then_succeed(request):
            nonlocal attempts
            if request.method == "POST":
                attempts += 1
                post_keys.append(request.headers["X-Idempotency-Key"])
                if attempts == 1:
                    return httpx.Response(503, json={"issue": "temporary"})
                payload = json.loads(request.content)
                return httpx.Response(
                    201,
                    json={
                        "resourceType": "Bundle",
                        "id": "srv-2",
                        "identifier": payload["identifier"],
                    },
                )
            return httpx.Response(
                200, json={"resourceType": "Bundle", "type": "searchset", "entry": []}
            )

        with httpx.Client(transport=httpx.MockTransport(fail_then_succeed)) as client:
            sandbox = FhirSandboxClient(
                "https://sandbox.example.test/fhir", client=client, auth_token=secret_token
            )
            first_503 = sandbox.deliver(envelope, request_id=req_id)
            retried = sandbox.reconcile(envelope, request_id=req_id)

        self.assertEqual(first_503["status"], "unknown_outcome")
        self.assertEqual(first_503["http_status"], 503)
        self.assertEqual(retried["status"], "delivered")
        self.assertEqual(retried["server_bundle_id"], "srv-2")
        self.assertEqual(post_keys, [idempotency_key_for(envelope, req_id)] * 2)

        # Case 3: Duplicate records on server fail closed during reconciliation.
        def duplicate_server(request):
            ident = envelope["bundle"]["identifier"]
            return httpx.Response(
                200,
                json={
                    "resourceType": "Bundle",
                    "type": "searchset",
                    "entry": [
                        {"resource": {"resourceType": "Bundle", "id": "a", "identifier": ident}},
                        {"resource": {"resourceType": "Bundle", "id": "b", "identifier": ident}},
                    ],
                },
            )

        with httpx.Client(transport=httpx.MockTransport(duplicate_server)) as client:
            sandbox = FhirSandboxClient(
                "http://127.0.0.1:8080/fhir", client=client, auth_token=secret_token
            )
            with self.assertRaisesRegex(FhirSandboxError, "Duplicate bundle") as exc:
                sandbox.reconcile(envelope, request_id=req_id)
            self.assertNotIn(secret_token, str(exc.exception))

    def test_cli_check_passes_without_network_or_database(self):
        with tempfile.TemporaryDirectory() as directory:
            canary = Path(directory) / "application.sqlite3"
            canary.write_bytes(b"application DB canary")
            env = {
                **os.environ,
                "DATABASE_URL": "sqlite:///" + str(canary),
                "OPENAI_API_KEY": "never-use-key-canary",
                "PYTHONUTF8": "1",
            }
            res = subprocess.run(
                [sys.executable, "-m", "clinical.fhir_r4", "--check"],
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            summary = json.loads(res.stdout)
            self.assertEqual(summary["languages_verified"], ["en", "fa", "nl", "de", "ja", "ar"])
            self.assertTrue(summary["reconciliation_drill"]["duplicate_prevented"])
            self.assertEqual(summary["reconciliation_drill"]["post_calls"], 1)
            self.assertEqual(summary["external_network_calls"], 0)
            self.assertEqual(summary["model_calls"], 0)
            self.assertEqual(canary.read_bytes(), b"application DB canary")
            self.assertNotIn("never-use-key-canary", res.stdout + res.stderr)


@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class FhirR4ExportAPITests(TestCase):
    setUp = helpers.ClinicalAPITests.setUp
    login = helpers.ClinicalAPITests.login
    review_body = helpers.ClinicalAPITests.review_body

    def _export_context(self, data, request_id=None):
        body = self.review_body(data)
        del body["comment"]
        if request_id is not None:
            body["request_id"] = request_id
        return body

    def test_fhir_r4_export_endpoint_enforces_roles_org_scope_idempotency_and_sandbox_flag(self):
        self.login(self.coordinator)
        packet, evidence = traceable_example("fa")
        created = self.client.post(
            ROOT + "workflows/",
            {"request_id": str(uuid.uuid4()), "packet": packet, "evidence": evidence},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        data = created.data
        export_url = ROOT + f"packets/{data['packet_id']}/export/fhir-r4/"

        # Unreviewed packet cannot export to FHIR R4.
        self.login(self.clinician)
        self.assertEqual(
            self.client.post(export_url, self._export_context(data), format="json").status_code,
            409,
        )

        # Complete both separate coordinator and clinician reviews.
        self.login(self.coordinator)
        reviewed = self.client.post(
            ROOT + f"packets/{data['packet_id']}/source-review/",
            self.review_body(data),
            format="json",
        )
        self.assertEqual(reviewed.status_code, 201)
        self.login(self.clinician)
        completed = self.client.post(
            ROOT + f"packets/{data['packet_id']}/complete/",
            self.review_body(reviewed.data),
            format="json",
        )
        self.assertEqual(completed.status_code, 201)
        approved = completed.data

        # Coordinator, other-organization clinician and support-only operator cannot export.
        self.login(self.coordinator)
        self.assertEqual(
            self.client.post(export_url, self._export_context(approved), format="json").status_code,
            404,
        )
        self.login(self.foreign)
        self.assertEqual(
            self.client.post(export_url, self._export_context(approved), format="json").status_code,
            404,
        )
        self.login(self.support_user)
        self.assertEqual(
            self.client.post(export_url, self._export_context(approved), format="json").status_code,
            404,
        )

        # Disabled sandbox hides the route completely (ordinary/production profile boundary).
        self.login(self.clinician)
        with override_settings(CLINICAL_SANDBOX_ENABLED=False):
            self.assertEqual(
                self.client.post(
                    export_url, self._export_context(approved), format="json"
                ).status_code,
                404,
            )

        # Authorized clinician export succeeds, validates independently, and replays idempotently.
        req_id = str(uuid.uuid4())
        ctx = self._export_context(approved, request_id=req_id)
        first = self.client.post(export_url, ctx, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first["Cache-Control"], "no-store")
        self.assertEqual(first.data["schema_version"], EXPORT_ENVELOPE_VERSION)
        self.assertEqual(first.data["fhir_version"], FHIR_VERSION)
        self.assertEqual(first.data["clinical_validity"], "not_assessed")
        validate_fhir_r4_bundle(first.data["bundle"])

        replay = self.client.post(export_url, ctx, format="json")
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data["export_id"], first.data["export_id"])
        self.assertEqual(replay.data["bundle_sha256"], first.data["bundle_sha256"])
        self.assertEqual(PacketExport.objects.count(), 1)

        # Reusing request_id with altered context fails closed (idempotency conflict).
        conflict_ctx = {**ctx, "expected_version": approved["version"] + 1}
        self.assertEqual(self.client.post(export_url, conflict_ctx, format="json").status_code, 409)
