import copy
import json
import shutil
import subprocess
from unittest import skipUnless

from django.conf import settings
from django.test import TestCase, override_settings

from clinical.tests import test_extraction as extraction_helpers
from clinical.tests import test_workflow as helpers
from clinical.tests.test_api import ROOT

NODE = shutil.which("node")
COMPILED = settings.BASE_DIR / ".frontend-test" / "clinical-contracts.cjs"


@skipUnless(NODE and COMPILED.exists(), "Run npm ci && npm test to enable clinical TS/API checks.")
@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class ClinicalFrontendTests(TestCase):
    setUp = helpers.TraceableWorkflowTests.setUp
    login = helpers.TraceableWorkflowTests.login
    review_body = helpers.TraceableWorkflowTests.review_body
    create = helpers.TraceableWorkflowTests.create
    action = helpers.TraceableWorkflowTests.action
    coordinated = helpers.TraceableWorkflowTests.coordinated
    completed = helpers.TraceableWorkflowTests.completed
    export_body = helpers.TraceableWorkflowTests.export_body
    replacement_body = helpers.TraceableWorkflowTests.replacement_body

    def test_extraction_responses_resolve_against_real_sources_and_detect_corruption(self):
        cases = []
        for language in ["en", "fa", "nl", "de", "ja", "ar"]:
            row, data = extraction_helpers.ExtractionAPITests.create(self, language)
            self.login(self.coordinator)
            body = self.export_body(data)
            response = self.client.post(
                ROOT + f"packets/{row.pk}/extractions/", body, format="json"
            )
            self.assertEqual(response.status_code, 201, response.data)
            value = response.data
            cases.append(
                {"name": language, "schema": "extractionSchema", "data": value, "detail": data}
            )
            legacy = copy.deepcopy(value)
            legacy["result"].pop("source_context")
            legacy["result"]["schema_version"] = "administrative-extraction-v1"
            from clinical.contracts import input_digest

            legacy["result"]["result_sha256"] = input_digest(
                {k: v for k, v in legacy["result"].items() if k != "result_sha256"}
            )
            cases.append(
                {
                    "name": language + "legacy",
                    "schema": "extractionSchema",
                    "data": legacy,
                    "detail": data,
                }
            )
            for name, mutate in [
                ("hash", lambda x: x["result"].update(result_sha256="0" * 64)),
                ("source", lambda x: x["result"]["chunks"][0].update(text="fabricated")),
                (
                    "value",
                    lambda x: x["result"]["suggestions"]["referrer"].update(value="unsupported"),
                ),
                ("context", lambda x: x.update(packet_id="00000000-0000-4000-8000-000000000000")),
                ("model", lambda x: x["result"].update(model_calls=1)),
                (
                    "patient",
                    lambda x: x["result"]["suggestions"]["patient_id"].update(
                        value="SYN-PATIENT-999"
                    ),
                ),
                (
                    "policy-rules",
                    lambda x: x["result"]["source_context"].update(rules_sha256="0" * 64),
                ),
                (
                    "policy-eligibility",
                    lambda x: x["result"]["source_context"]["documents"][0].update(eligible=False),
                ),
                (
                    "policy-document",
                    lambda x: x["result"]["source_context"]["documents"][0].update(
                        document_sha256="0" * 64
                    ),
                ),
                ("policy-missing", lambda x: x["result"]["source_context"]["documents"].pop()),
                (
                    "policy-reason",
                    lambda x: x["result"]["source_context"]["documents"][0].update(
                        reasons=["EXAMPLE_OR_TEMPLATE"]
                    ),
                ),
            ]:
                altered = copy.deepcopy(value)
                mutate(altered)
                # Rehash corrupt bodies as an independent server might; semantic checks must still fail.
                from clinical.contracts import input_digest

                r = altered["result"]
                r["retrieval_sha256"] = input_digest(r["chunks"])
                r["result_sha256"] = input_digest(
                    {k: v for k, v in r.items() if k != "result_sha256"}
                )
                if name == "hash":
                    r["result_sha256"] = "0" * 64
                cases.append(
                    {
                        "name": language + name,
                        "schema": "extractionSchema",
                        "data": altered,
                        "detail": data,
                        "rejects": True,
                    }
                )
        result = subprocess.run(
            [NODE, "frontend/check-clinical-contract.cjs"],
            cwd=settings.BASE_DIR,
            input=json.dumps(cases),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout or result.stderr)
        self.assertEqual(json.loads(result.stdout)["checked"], 78)

    def test_excluded_context_matches_browser_policy_and_cannot_be_rehashed_away(self):
        from uuid import uuid4

        from clinical.api import packet_data
        from clinical.contracts import input_digest
        from clinical.extraction_fixtures import extraction_example
        from clinical.tests.test_source_context import HEADINGS
        from clinical.workflow import create_snapshot

        cases = []
        for language, headings in HEADINGS.items():
            packet, evidence = extraction_example(language)
            packet["documents"][0]["text"] = headings[0] + "\n" + packet["documents"][0]["text"]
            row, _ = create_snapshot(
                self.coordinator, request_id=str(uuid4()), packet=packet, evidence=evidence
            )
            data = packet_data(row)
            value = self.client.post(
                ROOT + f"packets/{row.pk}/extractions/", self.export_body(data), format="json"
            ).data
            cases.append(
                {"name": language, "schema": "extractionSchema", "data": value, "detail": data}
            )
            forged = copy.deepcopy(value)
            forged["result"]["source_context"]["documents"][0].update(eligible=True, reasons=[])
            forged["result"]["result_sha256"] = input_digest(
                {k: v for k, v in forged["result"].items() if k != "result_sha256"}
            )
            cases.append(
                {
                    "name": language + "forged-eligibility",
                    "schema": "extractionSchema",
                    "data": forged,
                    "detail": data,
                    "rejects": True,
                }
            )
        extra_unicode_cases = (
            ("en-cf-obsolete", "en", "Ob\u200csolete\t  document"),
            ("fa-cf-obsolete", "fa", "س\u200cند\u200d منسوخ"),
        )
        for label, language, heading in extra_unicode_cases:
            packet, evidence = extraction_example(language)
            packet["documents"][0]["text"] = heading + "\n" + packet["documents"][0]["text"]
            row, _ = create_snapshot(
                self.coordinator, request_id=str(uuid4()), packet=packet, evidence=evidence
            )
            data = packet_data(row)
            value = self.client.post(
                ROOT + f"packets/{row.pk}/extractions/", self.export_body(data), format="json"
            ).data
            self.assertFalse(value["result"]["source_context"]["documents"][0]["eligible"])
            cases.append(
                {"name": label, "schema": "extractionSchema", "data": value, "detail": data}
            )
            forged = copy.deepcopy(value)
            forged["result"]["source_context"]["documents"][0].update(eligible=True, reasons=[])
            forged["result"]["result_sha256"] = input_digest(
                {k: v for k, v in forged["result"].items() if k != "result_sha256"}
            )
            cases.append(
                {
                    "name": label + "-forged",
                    "schema": "extractionSchema",
                    "data": forged,
                    "detail": data,
                    "rejects": True,
                }
            )
        result = subprocess.run(
            [NODE, "frontend/check-clinical-contract.cjs"],
            cwd=settings.BASE_DIR,
            input=json.dumps(cases),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout or result.stderr)
        self.assertEqual(json.loads(result.stdout)["checked"], 16)

    # This one test consumes real serializers; lifecycle coverage lives in the workflow tests.
    def test_real_serializers_and_unicode_hashes_match_typescript_and_tampering_is_rejected(self):
        cases = []
        for language in ["en", "fa", "nl", "de", "ja", "ar"]:
            data = self.completed(language)
            cases.append({"name": language, "schema": "clinicalDetailSchema", "data": data})
            exported = self.action(data, "export", self.export_body(data)).data
            cases.append(
                {
                    "name": language + "-export",
                    "schema": "clinicalExportSchema",
                    "data": exported,
                    "detail": data,
                }
            )
            self.login(self.coordinator)
            newer = self.action(data, "revisions", self.replacement_body(data)).data
            historical = self.client.get(ROOT + f"packets/{data['packet_id']}/").data
            for name, value in [("revision", newer), ("historical", historical)]:
                cases.append(
                    {"name": language + name, "schema": "clinicalDetailSchema", "data": value}
                )
            for label, mutate in [
                ("false-export", lambda x: x.update(export_available=False)),
                ("false-hash", lambda x: x.update(input_sha256="0" * 64)),
                ("source-content", lambda x: x["packet"]["documents"][0].update(text="fabricated")),
                (
                    "offset",
                    lambda x: x["assessment"]["traceability"]["evidence"]["patient_id"].update(
                        start=0
                    ),
                ),
                ("coordinator", lambda x: x["workflow"].update(coordinator_review=None)),
            ]:
                altered = copy.deepcopy(data)
                mutate(altered)
                cases.append(
                    {
                        "name": language + label,
                        "schema": "clinicalDetailSchema",
                        "data": altered,
                        "rejects": True,
                    }
                )
            altered = copy.deepcopy(exported)
            altered["body"]["packet"]["documents"][0]["text"] += " tampered"
            cases.append(
                {
                    "name": language + "-tampered-export",
                    "schema": "clinicalExportSchema",
                    "data": altered,
                    "detail": data,
                    "rejects": True,
                }
            )
        result = subprocess.run(
            [NODE, "frontend/check-clinical-contract.cjs"],
            cwd=settings.BASE_DIR,
            input=json.dumps(cases),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout or result.stderr)
        self.assertEqual(json.loads(result.stdout)["checked"], 60)

    def test_real_fhir_r4_export_and_audit_responses_match_typescript_and_reject_forgery(self):
        cases = []
        for language in ["en", "fa", "nl", "de", "ja", "ar"]:
            data = self.completed(language)
            fhir_resp = self.action(data, "export/fhir-r4", self.export_body(data))
            self.assertEqual(fhir_resp.status_code, 201, fhir_resp.data)
            fhir_data = fhir_resp.data
            cases.append(
                {
                    "name": language + "-fhir",
                    "schema": "clinicalFhirExportSchema",
                    "data": fhir_data,
                    "detail": data,
                }
            )
            for label, mutate in [
                ("bad-hash", lambda x: x.update(bundle_sha256="0" * 64)),
                (
                    "remote-url",
                    lambda x: x["bundle"]["entry"][1]["resource"]["content"][0][
                        "attachment"
                    ].update(url="https://evil.example/doc.pdf"),
                ),
                (
                    "active-order",
                    lambda x: x["bundle"]["entry"][0]["resource"].update(
                        status="active", intent="order"
                    ),
                ),
            ]:
                forged = copy.deepcopy(fhir_data)
                mutate(forged)
                cases.append(
                    {
                        "name": f"{language}-fhir-{label}",
                        "schema": "clinicalFhirExportSchema",
                        "data": forged,
                        "detail": data,
                        "rejects": True,
                    }
                )
        me = self.client.get(ROOT + "me/").data
        audit = self.client.get(ROOT + "audit/").data
        cases.append(
            {
                "name": "audit-valid",
                "schema": "clinicalAuditListSchema",
                "data": audit,
                "identity": me,
            }
        )
        cross_org = copy.deepcopy(audit)
        cross_org["results"][0]["organization_id"] = "00000000-0000-4000-8000-000000000000"
        cases.append(
            {
                "name": "audit-cross-org",
                "schema": "clinicalAuditListSchema",
                "data": cross_org,
                "identity": me,
                "rejects": True,
            }
        )
        tampered_meta = copy.deepcopy(audit)
        tampered_meta["results"][0]["metadata"]["tampered"] = True
        cases.append(
            {
                "name": "audit-tampered-metadata",
                "schema": "clinicalAuditListSchema",
                "data": tampered_meta,
                "identity": me,
                "rejects": True,
            }
        )
        broken_link = copy.deepcopy(audit)
        broken_link["results"][0]["prev_event_sha256"] = "f" * 64
        cases.append(
            {
                "name": "audit-broken-chain-link",
                "schema": "clinicalAuditListSchema",
                "data": broken_link,
                "identity": me,
                "rejects": True,
            }
        )
        forged_seq = copy.deepcopy(audit)
        forged_seq["results"][0]["sequence"] = forged_seq["results"][0]["sequence"] + 1
        cases.append(
            {
                "name": "audit-forged-sequence",
                "schema": "clinicalAuditListSchema",
                "data": forged_seq,
                "identity": me,
                "rejects": True,
            }
        )
        result = subprocess.run(
            [NODE, "frontend/check-clinical-contract.cjs"],
            cwd=settings.BASE_DIR,
            input=json.dumps(cases),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout or result.stderr)
        self.assertEqual(json.loads(result.stdout)["checked"], 29)

    def test_real_governance_dashboard_response_matches_typescript_and_rejects_forgery(self):
        with override_settings(CLINICAL_SANDBOX_ENABLED=False):
            self.assertEqual(self.client.get(ROOT + "governance/").status_code, 404)

        self.client.credentials()
        self.assertEqual(self.client.get(ROOT + "governance/").status_code, 401)

        self.login(self.coordinator)
        self.assertEqual(self.client.get(ROOT + "governance/?unexpected=1").status_code, 400)
        coord_resp = self.client.get(ROOT + "governance/")
        self.assertEqual(coord_resp.status_code, 200)
        self.assertIn("no-store", coord_resp["Cache-Control"])

        self.login(self.clinician)
        clin_resp = self.client.get(ROOT + "governance/")
        self.assertEqual(clin_resp.status_code, 200)
        gov = clin_resp.data
        self.assertEqual(gov, coord_resp.data)
        self.assertFalse(gov["promotion_eligible"])
        self.assertEqual(gov["model_calls_in_http_runtime"], 0)
        self.assertEqual(gov["evidence"]["c5_multilingual"]["ui_key_count"], 455)
        self.assertEqual(gov["safety_case"]["hazards_total"], 12)
        self.assertEqual(gov["safety_case"]["partial_known_gap_hazards"], ["HAZ-05"])

        cases = [{"name": "governance-valid", "schema": "clinicalGovernanceSchema", "data": gov}]
        for label, mutate in [
            ("bad-checksum", lambda x: x.update(governance_sha256="0" * 64)),
            ("forged-promotion", lambda x: x.update(promotion_eligible=True)),
            ("forged-model-call", lambda x: x.update(model_calls_in_http_runtime=1)),
            (
                "forged-patient-use",
                lambda x: x["evidence"]["c7_supervised_study"].update(
                    real_patient_use_authorized=True
                ),
            ),
            (
                "forged-remote-url",
                lambda x: x["evidence"]["c6_fhir_r4"].update(external_attachment_urls_allowed=True),
            ),
            ("forged-hazard-count", lambda x: x["safety_case"].update(hazards_total=11)),
            ("hidden-open-gap", lambda x: x["safety_case"].update(partial_known_gap_hazards=[])),
            (
                "forged-open-promotion-gate",
                lambda x: x["open_gates"].update(clinical_promotion="open"),
            ),
        ]:
            forged = copy.deepcopy(gov)
            mutate(forged)
            cases.append(
                {
                    "name": f"governance-{label}",
                    "schema": "clinicalGovernanceSchema",
                    "data": forged,
                    "rejects": True,
                }
            )
        result = subprocess.run(
            [NODE, "frontend/check-clinical-contract.cjs"],
            cwd=settings.BASE_DIR,
            input=json.dumps(cases),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout or result.stderr)
        self.assertEqual(json.loads(result.stdout)["checked"], 9)
