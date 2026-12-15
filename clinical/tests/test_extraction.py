import copy
import json
import uuid
from unittest.mock import patch

import httpx
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, override_settings
from openai import OpenAI

from clinical.contracts import input_digest
from clinical.evidence import FIELDS
from clinical.extraction import LiteralLabelProvider, ProviderReply, extract
from clinical.extraction_fixtures import extraction_example
from clinical.extraction_provider import OpenAIExtractionProvider
from clinical.models import AdministrativeReview, CoordinatorReview, ExtractionRun, ReferralPacket
from clinical.tests.test_api import ROOT, ClinicalAPITests
from clinical.workflow import create_snapshot
from support.i18n import LANGUAGES


class ExtractionTests(SimpleTestCase):
    def test_six_languages_extract_from_text_without_structured_answer_leakage(self):
        for language in LANGUAGES:
            packet, _ = extraction_example(language)
            before = copy.deepcopy(packet)
            result = extract(packet)
            self.assertEqual(result["status"], "proposal", result)
            self.assertEqual(result["model_calls"], 0)
            self.assertIsNone(result["usage"])
            self.assertEqual(packet, before)
            for field, suggestion in result["suggestions"].items():
                citation = suggestion["evidence"]
                doc = next(
                    d for d in packet["documents"] if d["document_id"] == citation["document_id"]
                )
                self.assertEqual(
                    doc["text"][citation["start"] : citation["end"]], suggestion["value"]
                )
                self.assertEqual(citation["document_sha256"], input_digest(doc))
                if field != "patient_id":
                    self.assertIsNone(packet["referral"][field])
            self.assertEqual(
                input_digest({k: v for k, v in result.items() if k != "result_sha256"}),
                result["result_sha256"],
            )

    def test_conflicting_labels_and_unknowns_are_not_guessed(self):
        packet, _ = extraction_example("ar")
        packet["documents"][1]["text"] = "الجهة المحيلة: خدمة مختلفة"
        result = extract(packet)
        self.assertIsNone(result["suggestions"]["referrer"])
        self.assertIn({"code": "CONFLICTING_VALUES", "field": "referrer"}, result["issues"])
        packet, _ = extraction_example("en")
        packet["documents"][0]["text"] = "Referrer: unknown\nAuthored date: 2026-02-30"
        result = extract(packet)
        self.assertEqual(result["status"], "manual_review")
        self.assertTrue(all(v is None for v in result["suggestions"].values()))

    def test_subject_conflict_budget_and_no_sources_do_not_call_provider(self):
        for mutation in [
            lambda p: p["documents"][1].update(patient_reference=None),
            lambda p: p["documents"][1].update(patient_reference="SYN-PATIENT-999"),
            lambda p: p["documents"][0].update(text="Referrer: value\n" * 20),
            lambda p: p["documents"][0].update(text="No relevant fields."),
            lambda p: p["documents"][0].update(text="Referrer: " + "x" * 600),
        ]:
            packet, _ = extraction_example("en")
            mutation(packet)
            provider = LiteralLabelProvider()
            with patch.object(provider, "extract", side_effect=AssertionError("must not run")):
                result = extract(packet, provider)
            self.assertEqual(result["status"], "manual_review")
            self.assertEqual(result["model_calls"], 0)
            self.assertTrue(all(v is None for v in result["suggestions"].values()))

    def test_invalid_grounding_and_injected_actions_fail_closed(self):
        packet, _ = extraction_example("ja")
        valid = LiteralLabelProvider().extract(extract(packet)["chunks"]).data
        for mutate in [
            lambda d: d.update(export_packet=True),
            lambda d: d["referrer"].update(value="unsupported-canary"),
            lambda d: d["referrer"].update(start=True),
            lambda d: d["referrer"].update(chunk_id="other-packet:0"),
            lambda d: d["patient_id"].update(value="SYN-PATIENT-999"),
            lambda d: d["receiving_service"].update(end=99999),
        ]:
            proposed = copy.deepcopy(valid)
            mutate(proposed)
            provider = LiteralLabelProvider()
            with patch.object(provider, "extract", return_value=ProviderReply(proposed)):
                result = extract(packet, provider)
            self.assertEqual(result["status"], "manual_review")
            self.assertTrue(all(v is None for v in result["suggestions"].values()))
            self.assertNotIn("unsupported-canary", json.dumps(result))

    def test_late_result_is_not_a_usable_proposal(self):
        packet, _ = extraction_example("en")
        with patch("clinical.extraction.time.monotonic", side_effect=[10, 16]):
            result = extract(packet)
        self.assertEqual(result["issues"], [{"code": "PROVIDER_TIMEOUT", "field": None}])
        self.assertTrue(all(v is None for v in result["suggestions"].values()))

    def test_sdk_one_request_no_tools_no_retries_and_narrative_source_offsets(self):
        packet, _ = extraction_example("en")
        packet["documents"][0]["text"] = "The referral was referred by Fictional source."
        value = "Fictional source"
        start = packet["documents"][0]["text"].index(value)
        proposed = {field: None for field in FIELDS}
        proposed["referrer"] = {
            "value": value,
            "start": start,
            "end": start + len(value),
            "chunk_id": "SYN-DOC-001:0",
        }
        requests = []

        def handler(request):
            requests.append(json.loads(request.content))
            return httpx.Response(
                200,
                json={
                    "id": "resp_synthetic",
                    "object": "response",
                    "created_at": 0,
                    "model": "scripted-test",
                    "status": "completed",
                    "parallel_tool_calls": False,
                    "output": [
                        {
                            "type": "message",
                            "id": "msg_synthetic",
                            "role": "assistant",
                            "status": "completed",
                            "content": [
                                {
                                    "type": "output_text",
                                    "text": json.dumps(proposed),
                                    "annotations": [],
                                }
                            ],
                        }
                    ],
                    "usage": {"input_tokens": 10, "output_tokens": 20, "total_tokens": 30},
                },
            )

        client = OpenAI(
            api_key="mock-never-sent",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            max_retries=0,
        )
        try:
            result = extract(packet, OpenAIExtractionProvider(client=client, model="scripted-test"))
        finally:
            client.close()
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["text"]["format"]["strict"], True)
        self.assertFalse(requests[0]["store"])
        self.assertNotIn("tools", requests[0])
        self.assertNotIn("referral", json.loads(requests[0]["input"]))
        self.assertEqual(result["suggestions"]["referrer"]["value"], value)
        self.assertEqual(result["usage"], {"input_tokens": 10, "output_tokens": 20})
        self.assertEqual(result["model_calls"], 1)

    def test_sdk_timeouts_refusals_incomplete_malformed_and_upstream_failure_abstain(self):
        packet, _ = extraction_example("fa")
        for failure in ["timeout", "refusal", "incomplete", "json", "upstream"]:
            calls = []

            def handler(request, calls=calls, failure=failure):
                calls.append(True)
                if failure == "timeout":
                    raise httpx.ReadTimeout("private-error-canary", request=request)
                if failure == "upstream":
                    return httpx.Response(
                        503,
                        json={"error": {"message": "private-error-canary", "type": "server_error"}},
                    )
                return httpx.Response(
                    200,
                    json={
                        "id": "resp_synthetic",
                        "object": "response",
                        "created_at": 0,
                        "model": "scripted-test",
                        "status": "incomplete" if failure == "incomplete" else "completed",
                        "output": [
                            {
                                "type": "message",
                                "id": "msg_synthetic",
                                "role": "assistant",
                                "status": "completed",
                                "content": [{"type": "refusal", "refusal": "private-error-canary"}]
                                if failure == "refusal"
                                else [
                                    {
                                        "type": "output_text",
                                        "text": "malformed private-error-canary",
                                        "annotations": [],
                                    }
                                ],
                            }
                        ],
                        "usage": None,
                    },
                )

            client = OpenAI(
                api_key="mock-never-sent",
                http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            )
            try:
                result = extract(
                    packet, OpenAIExtractionProvider(client=client, model="scripted-test")
                )
            finally:
                client.close()
            self.assertEqual(len(calls), 1)
            self.assertEqual(result["model_calls"], 1)
            self.assertEqual(result["status"], "manual_review")
            self.assertTrue(all(v is None for v in result["suggestions"].values()))
            self.assertNotIn("private-error-canary", json.dumps(result))


@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class ExtractionAPITests(TestCase):
    setUp = ClinicalAPITests.setUp
    login = ClinicalAPITests.login

    def create(self, language="en"):
        packet, evidence = extraction_example(language)
        row, _ = create_snapshot(
            self.coordinator, request_id=str(uuid.uuid4()), packet=packet, evidence=evidence
        )
        from clinical.api import packet_data

        return row, packet_data(row)

    def test_scoped_replay_safe_proposal_has_no_packet_review_or_export_effect(self):
        for language in LANGUAGES:
            row, data = self.create(language)
            self.login(self.coordinator)
            body = {
                k: v for k, v in ClinicalAPITests.review_body(self, data).items() if k != "comment"
            }
            url = ROOT + f"packets/{row.pk}/extractions/"
            with patch(
                "clinical.extraction_provider.OpenAIExtractionProvider",
                side_effect=AssertionError("no live provider"),
            ):
                first = self.client.post(url, body, format="json")
                self.assertEqual(first.status_code, 201, first.data)
                replay = self.client.post(url, body, format="json")
            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.data, first.data)
            self.assertEqual(first.data["result"]["status"], "proposal")
            row.refresh_from_db()
            self.assertEqual(row.version, 1)
            self.assertIsNone(row.payload["referral"]["referrer"])
            for user in [self.foreign, self.support_user, self.clinician]:
                self.login(user)
                self.assertEqual(self.client.post(url, body, format="json").status_code, 404)
        self.assertFalse(AdministrativeReview.objects.exists())
        self.assertFalse(CoordinatorReview.objects.exists())

    def test_stale_corrupt_and_provider_selection_requests_are_rejected(self):
        row, data = self.create()
        body = {k: v for k, v in ClinicalAPITests.review_body(self, data).items() if k != "comment"}
        url = ROOT + f"packets/{row.pk}/extractions/"
        self.assertEqual(
            self.client.post(url, body | {"provider": "openai"}, format="json").status_code, 400
        )
        self.assertEqual(
            self.client.post(url, body | {"expected_version": 2}, format="json").status_code, 409
        )
        self.assertEqual(self.client.post(url, body, format="json").status_code, 201)
        run = ExtractionRun.objects.get()
        with self.assertRaises(ValidationError):
            run.save()
        ExtractionRun.objects.filter(pk=run.pk).update(result={})
        self.assertEqual(self.client.post(url, body, format="json").status_code, 409)
        self.assertEqual(ReferralPacket.objects.count(), 1)

    def test_legacy_runs_replay_unchanged_and_new_requests_use_context_checked_version(self):
        row, data = self.create()
        body = {k: v for k, v in ClinicalAPITests.review_body(self, data).items() if k != "comment"}
        url = ROOT + f"packets/{row.pk}/extractions/"
        first = self.client.post(url, body, format="json")
        legacy = copy.deepcopy(first.data["result"])
        legacy.pop("source_context")
        legacy["schema_version"] = "administrative-extraction-v1"
        legacy["result_sha256"] = input_digest(
            {k: v for k, v in legacy.items() if k != "result_sha256"}
        )
        ExtractionRun.objects.filter(pk=first.data["run_id"]).update(result=legacy)
        replay = self.client.post(url, body, format="json")
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data["result"], legacy)
        current = self.client.post(url, body | {"request_id": str(uuid.uuid4())}, format="json")
        self.assertEqual(current.status_code, 201)
        self.assertEqual(current.data["result"]["schema_version"], "administrative-extraction-v2")
        row.refresh_from_db()
        self.assertEqual(row.version, 1)
        self.assertFalse(AdministrativeReview.objects.exists())
        self.assertFalse(CoordinatorReview.objects.exists())
