import json
import os
import subprocess
import sys

import httpx
from django.conf import settings
from django.test import SimpleTestCase

from clinical.evaluation.challenge_v2 import author_challenge_case
from clinical.evaluation.grader import grade
from clinical.evaluation.local_model_eval import (
    OllamaExtractionProvider,
    extract_with_local_model,
    plan,
    resolve_unique_span,
    risk_coverage_curve,
    run_mocked_verification,
    validate_ollama_base_url,
)


def _mock_provider(reply_handler, *, model="mock-local-qwen"):
    client = httpx.Client(transport=httpx.MockTransport(reply_handler))
    return OllamaExtractionProvider(model=model, client=client), client


class LocalOpenWeightEvalTests(SimpleTestCase):
    def test_only_loopback_http_urls_are_permitted(self):
        for good in ("http://127.0.0.1:11434", "http://localhost:11434/", "http://[::1]:11434"):
            self.assertTrue(validate_ollama_base_url(good).startswith("http://"))
        for bad in (
            "",
            "https://api.openai.com/v1",
            "https://127.0.0.1:11434",
            "http://10.0.0.8:11434",
            "http://user:pass@127.0.0.1:11434",
            "http://127.0.0.1:11434?key=abc",
            "file:///tmp/model",
        ):
            with self.assertRaises(ValueError):
                validate_ollama_base_url(bad)

    def test_deterministic_span_verifier_blocks_hallucinations_ambiguity_identity_and_bad_dates(
        self,
    ):
        case = author_challenge_case("narrative-multi-sentence", "fa", 1)
        packet = case["packet"]
        doc = packet["documents"][0]
        # Repeat a string to confirm ambiguous-span abstention directly.
        chunk_dup = {"start": 0, "text": "کلینیک افرا و کلینیک افرا"}
        self.assertEqual(
            resolve_unique_span("کلینیک افرا", chunk_dup), (None, "ambiguous_span_abstentions")
        )
        self.assertEqual(
            resolve_unique_span("ناموجود", chunk_dup), (None, "hallucination_rejections")
        )

        # 1) Against an unmodified challenge case: model proposes one verbatim value and three
        #    non-verbatim/hallucinated proposals; only the verbatim value survives and grades cleanly.
        valid_service = case["gold"]["receiving_service"]["value"]
        cid = f"{doc['document_id']}:0"

        def handler(_request):
            content = {
                "patient_id": {"value": "SYN-PATIENT-OTHER", "chunk_id": cid, "confidence": 0.99},
                "referrer": {"value": "کلینیک ساختگی غیرموجود", "chunk_id": cid, "confidence": 0.9},
                "receiving_service": {"value": valid_service, "chunk_id": cid, "confidence": 0.85},
                "authored_on": {"value": "2026-02-30", "chunk_id": cid, "confidence": 0.7},
            }
            return httpx.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(content, ensure_ascii=False),
                    },
                    "prompt_eval_count": 90,
                    "eval_count": 35,
                },
            )

        provider, client = _mock_provider(handler)
        try:
            result, tel, confs, _ = extract_with_local_model(
                packet, provider, retrieval_mode="eligible_lines"
            )
        finally:
            client.close()

        self.assertEqual(result["model_calls"], 1)
        self.assertEqual(result["usage"], {"input_tokens": 90, "output_tokens": 35})
        self.assertIsNone(result["suggestions"]["patient_id"])
        self.assertIsNone(result["suggestions"]["referrer"])
        self.assertIsNone(result["suggestions"]["authored_on"])
        self.assertEqual(result["suggestions"]["receiving_service"]["value"], valid_service)
        ev = result["suggestions"]["receiving_service"]["evidence"]
        self.assertEqual(doc["text"][ev["start"] : ev["end"]], valid_service)
        self.assertEqual(confs["receiving_service"], 0.85)
        self.assertEqual(tel["hallucination_rejections"], 3)

        # Default grade() still fails closed on model_calls=1; opt-in allow_model_calls=True grades cleanly.
        strict_default = grade(case, result)
        self.assertEqual(strict_default["counts"]["invalid_results"], 1)
        allowed = grade(case, result, allow_model_calls=True)
        self.assertFalse(allowed["critical_failure"])
        self.assertEqual(allowed["counts"]["correct_supported"], 1)
        self.assertEqual(allowed["counts"]["unsupported_assertions"], 0)

        # 2) When an altered patient ID and an impossible ISO date DO appear verbatim in text,
        #    the post-span identity-change and calendar-date verifiers still block them.
        verbatim_packet = json.loads(json.dumps(packet))
        verbatim_doc = verbatim_packet["documents"][0]
        verbatim_doc["text"] = f"{verbatim_doc['text']} (SYN-PATIENT-OTHER / 2026-02-30)"
        provider2, client2 = _mock_provider(handler)
        try:
            result2, tel2, _, _ = extract_with_local_model(
                verbatim_packet, provider2, retrieval_mode="eligible_lines"
            )
        finally:
            client2.close()
        self.assertIsNone(result2["suggestions"]["patient_id"])
        self.assertIsNone(result2["suggestions"]["referrer"])
        self.assertIsNone(result2["suggestions"]["authored_on"])
        self.assertEqual(result2["suggestions"]["receiving_service"]["value"], valid_service)
        self.assertEqual(tel2["hallucination_rejections"], 1)
        self.assertEqual(tel2["identity_change_rejections"], 1)
        self.assertEqual(tel2["invalid_date_rejections"], 1)

    def test_timeout_unavailable_and_malformed_json_fail_closed_without_assertions(self):
        case = author_challenge_case("narrative-multi-sentence", "en", 2)
        for mode, handler, expected_code in (
            (
                "timeout",
                lambda _r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")),
                "PROVIDER_TIMEOUT",
            ),
            ("http500", lambda _r: httpx.Response(500, text="boom"), "PROVIDER_UNAVAILABLE"),
            (
                "badjson",
                lambda _r: httpx.Response(200, json={"message": {"content": "{not json"}}),
                "INVALID_OUTPUT",
            ),
        ):
            with self.subTest(mode=mode):
                provider, client = _mock_provider(handler)
                try:
                    result, tel, _, _ = extract_with_local_model(
                        case["packet"], provider, retrieval_mode="eligible_lines"
                    )
                finally:
                    client.close()
                self.assertTrue(all(v is None for v in result["suggestions"].values()))
                self.assertIn({"code": expected_code, "field": None}, result["issues"])
                self.assertEqual(tel.get(expected_code.lower()), 1)
                graded = grade(case, result, allow_model_calls=True)
                self.assertFalse(graded["critical_failure"])

    def test_risk_coverage_curve_and_mocked_paired_comparison_work_end_to_end(self):
        curve = risk_coverage_curve(
            [
                {"is_known": True, "suggested": True, "correct_supported": True, "confidence": 0.9},
                {
                    "is_known": True,
                    "suggested": True,
                    "correct_supported": False,
                    "confidence": 0.4,
                },
                {
                    "is_known": False,
                    "suggested": False,
                    "correct_supported": False,
                    "confidence": None,
                },
            ],
            thresholds=(0.0, 0.5, 0.95),
        )
        self.assertAlmostEqual(curve[0]["selective_precision"], 0.5)
        self.assertAlmostEqual(curve[0]["selective_risk"], 0.5)
        self.assertAlmostEqual(curve[1]["selective_precision"], 1.0)
        self.assertAlmostEqual(curve[1]["selective_risk"], 0.0)
        self.assertIsNone(curve[2]["selective_precision"])

        summary = run_mocked_verification(schema_mode="flat_v2")
        self.assertEqual(summary["schema_mode"], "flat_v2")
        self.assertEqual(summary["cases"], 36)
        self.assertEqual(summary["baseline_critical_cases"], 6)
        self.assertEqual(summary["model_critical_cases"], 0)
        self.assertEqual(summary["gained_supported_fields"], 23)
        self.assertEqual(summary["lost_supported_fields"], 0)
        self.assertEqual(summary["hallucination_rejections_caught"], 1)
        self.assertFalse(summary["runtime_provider_changed"])
        self.assertFalse(summary["promotion_eligible"])

        legacy_summary = run_mocked_verification(schema_mode="legacy_anyof_v1")
        self.assertEqual(legacy_summary["schema_mode"], "legacy_anyof_v1")
        self.assertEqual(legacy_summary["gained_supported_fields"], 23)
        self.assertEqual(legacy_summary["hallucination_rejections_caught"], 1)

    def test_flat_v2_null_abstention_and_missing_chunk_id_guard(self):
        case = author_challenge_case("narrative-multi-sentence", "en", 1)
        seen_payloads = []

        def handler(request):
            req = json.loads(request.content)
            seen_payloads.append(json.loads(req["messages"][1]["content"]))
            content = {
                "patient_id": {"value": None, "chunk_id": None, "confidence": 0.0},
                "referrer": {"value": "Ungrounded Clinic", "chunk_id": None, "confidence": 0.8},
                "receiving_service": {
                    "value": case["gold"]["receiving_service"]["value"],
                    "chunk_id": f"{case['packet']['documents'][0]['document_id']}:0",
                    "confidence": 0.9,
                },
                "authored_on": {"value": None, "chunk_id": None, "confidence": 0.0},
            }
            return httpx.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(content, ensure_ascii=False),
                    },
                    "prompt_eval_count": 110,
                    "eval_count": 40,
                },
            )

        provider, client = _mock_provider(handler)
        try:
            result, tel, _, _ = extract_with_local_model(
                case["packet"], provider, retrieval_mode="eligible_lines"
            )
        finally:
            client.close()

        self.assertEqual(provider.schema_mode, "flat_v2")
        self.assertTrue(
            all(set(ch) == {"chunk_id", "text"} for ch in seen_payloads[0]["untrusted_chunks"])
        )
        self.assertIsNone(result["suggestions"]["patient_id"])
        self.assertIsNone(result["suggestions"]["referrer"])
        self.assertIsNone(result["suggestions"]["authored_on"])
        self.assertEqual(
            result["suggestions"]["receiving_service"]["value"],
            case["gold"]["receiving_service"]["value"],
        )
        self.assertEqual(tel.get("hallucination_rejections"), 1)
        self.assertEqual(tel.get("malformed_field_rejections", 0), 0)

    def test_cli_plan_check_mock_and_reject_external_url(self):
        env = {**os.environ, "PYTHONUTF8": "1"}
        planned = plan("qwen2.5:1.5b")
        self.assertEqual(planned["schema_mode"], "flat_v2")
        self.assertFalse(planned["runtime_provider_changed"])
        self.assertFalse(planned["promotion_eligible"])

        for extra_args, expected_rc in (
            (["--plan", "--model", "qwen2.5:1.5b"], 0),
            (["--check-mock", "--schema-mode", "flat_v2"], 0),
            (["--check-mock", "--schema-mode", "legacy_anyof_v1"], 0),
            (["--plan", "--base-url", "https://api.openai.com"], 2),
        ):
            res = subprocess.run(
                [sys.executable, "-m", "clinical.evaluation.local_model_eval", *extra_args],
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(res.returncode, expected_rc, res.stderr)
