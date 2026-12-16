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
    _synthetic_mock_logprobs,
    extract_field_logprobs,
    extract_with_local_model,
    extract_with_neuro_symbolic_cascade,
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
        # Arabic ي/ك drift against Persian ی/ک source text still fails closed, with distinct telemetry.
        chunk_fa = {"start": 0, "text": "کلینیک خیالی افرا"}
        self.assertEqual(
            resolve_unique_span("كلينيك خيالي افرا", chunk_fa),
            (None, "persian_arabic_variant_rejections"),
        )
        chunk_ar = {"start": 0, "text": "عيادة الزيزفون الخيالية"}
        self.assertEqual(
            resolve_unique_span("عیادة الزیزفون الخیالیة", chunk_ar),
            (None, "persian_arabic_variant_rejections"),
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

    def test_extract_field_logprobs_aligns_multilingual_utf8_and_rejects_tampered_streams(self):
        proposal = {
            "patient_id": {"value": "SYN-P-1", "chunk_id": "d1:0", "confidence": 0.9},
            "referrer": {"value": "کلینیک خیالی افرا", "chunk_id": "d1:0", "confidence": 0.9},
            "receiving_service": {"value": None, "chunk_id": None, "confidence": 0.0},
            "authored_on": {"value": "2026-12-10", "chunk_id": "d1:0", "confidence": 0.9},
        }
        content = json.dumps(proposal, ensure_ascii=False)
        raw_logprobs = _synthetic_mock_logprobs(
            content,
            {"patient_id": -0.05, "referrer": -0.40, "authored_on": -0.10},
        )
        extracted = extract_field_logprobs(content, raw_logprobs, proposal)
        self.assertAlmostEqual(extracted["patient_id"]["mean_logprob"], -0.05, places=6)
        self.assertAlmostEqual(extracted["referrer"]["mean_logprob"], -0.40, places=6)
        self.assertEqual(extracted["referrer"]["token_count"], len("کلینیک خیالی افرا"))
        self.assertGreater(extracted["referrer"]["mean_top_k_entropy"], 0.0)
        self.assertIsNone(extracted["receiving_service"])
        self.assertAlmostEqual(extracted["authored_on"]["mean_logprob"], -0.10, places=6)

        # Escaped ASCII JSON encoding (\uXXXX) also resolves accurately via JSON string parser.
        ascii_content = json.dumps(proposal, ensure_ascii=True)
        ascii_logprobs = _synthetic_mock_logprobs(ascii_content, {"referrer": -0.25})
        extracted_ascii = extract_field_logprobs(ascii_content, ascii_logprobs, proposal)
        self.assertAlmostEqual(extracted_ascii["referrer"]["mean_logprob"], -0.25, places=6)

        # Misaligned byte stream fails closed to all-None.
        tampered = extract_field_logprobs(content + " ", raw_logprobs, proposal)
        self.assertTrue(all(v is None for v in tampered.values()))

        # Invalid positive logprob fails closed to all-None.
        bad_lps = [dict(raw_logprobs[0], logprob=0.5), *raw_logprobs[1:]]
        self.assertTrue(
            all(v is None for v in extract_field_logprobs(content, bad_lps, proposal).values())
        )

    def test_neuro_symbolic_cascade_short_circuits_structured_and_fails_safe_on_stage2_error(self):
        # 1) Structured BiDi case: Stage 1 resolves all 4 fields with 0 LLM calls.
        bidi_case = author_challenge_case("bidi-unicode-inline-spans", "fa", 1)
        called = {"count": 0}

        def fail_if_called(_request):
            called["count"] += 1
            raise AssertionError("Stage 2 LLM must not be called when Stage 1 resolves all fields.")

        provider, client = _mock_provider(fail_if_called)
        try:
            res, tel, meta = extract_with_neuro_symbolic_cascade(
                bidi_case["packet"], provider, retrieval_mode="eligible_lines"
            )
        finally:
            client.close()
        self.assertEqual(called["count"], 0)
        self.assertEqual(res["model_calls"], 0)
        self.assertTrue(meta["short_circuited"])
        self.assertEqual(tel.get("cascade_symbolic_short_circuit"), 1)
        self.assertTrue(all(v == "symbolic" for v in meta["stages"].values()))
        graded = grade(bidi_case, res, allow_model_calls=True)
        self.assertFalse(graded["critical_failure"])
        self.assertEqual(graded["counts"]["correct_supported"], 4)

        # 2) Hybrid packet (2 labelled lines + 2 narrative fields): Stage 1 extracts 2 fields,
        #    Stage 2 fills only missing 2 fields; if Stage 2 times out, Stage 1 fields survive fail-safe.
        prose_case = author_challenge_case("narrative-multi-sentence", "en", 1)
        hybrid_packet = json.loads(json.dumps(prose_case["packet"]))
        pid = hybrid_packet["patient"]["synthetic_id"]
        hybrid_packet["documents"][0]["text"] = (
            f"Patient identifier: {pid}\n"
            "Authored date: 2026-12-10\n"
            "Submitted by Fictional Linden Clinic for intake at Fictional Birch Unit."
        )
        doc_id = hybrid_packet["documents"][0]["document_id"]
        line2_start = hybrid_packet["documents"][0]["text"].index("Submitted by")
        prose_cid = f"{doc_id}:{line2_start}"

        def hybrid_handler(_request):
            content = {
                "patient_id": {
                    "value": "SYN-WRONG-OVERWRITE",
                    "chunk_id": prose_cid,
                    "confidence": 0.99,
                },
                "referrer": {
                    "value": "Fictional Linden Clinic",
                    "chunk_id": prose_cid,
                    "confidence": 0.91,
                },
                "receiving_service": {
                    "value": "Fictional Birch Unit",
                    "chunk_id": prose_cid,
                    "confidence": 0.87,
                },
                "authored_on": {"value": None, "chunk_id": None, "confidence": 0.0},
            }
            content_str = json.dumps(content, ensure_ascii=False)
            return httpx.Response(
                200,
                json={
                    "message": {"role": "assistant", "content": content_str},
                    "logprobs": _synthetic_mock_logprobs(
                        content_str, {"referrer": -0.08, "receiving_service": -0.22}
                    ),
                    "prompt_eval_count": 85,
                    "eval_count": 32,
                },
            )

        provider2, client2 = _mock_provider(hybrid_handler)
        try:
            res2, tel2, meta2 = extract_with_neuro_symbolic_cascade(
                hybrid_packet, provider2, retrieval_mode="eligible_lines"
            )
        finally:
            client2.close()
        self.assertEqual(res2["model_calls"], 1)
        self.assertEqual(res2["status"], "proposal")
        self.assertEqual(res2["suggestions"]["patient_id"]["value"], pid)
        self.assertEqual(res2["suggestions"]["authored_on"]["value"], "2026-12-10")
        self.assertEqual(res2["suggestions"]["referrer"]["value"], "Fictional Linden Clinic")
        self.assertEqual(res2["suggestions"]["receiving_service"]["value"], "Fictional Birch Unit")
        self.assertEqual(meta2["stages"]["patient_id"], "symbolic")
        self.assertEqual(meta2["stages"]["authored_on"], "symbolic")
        self.assertEqual(meta2["stages"]["referrer"], "neural")
        self.assertEqual(meta2["stages"]["receiving_service"], "neural")
        self.assertAlmostEqual(
            meta2["logprob_scores"]["referrer"], pow(2.718281828459045, -0.08), places=4
        )
        self.assertEqual(tel2.get("cascade_stage2_fields_filled"), 2)

        # Stage 2 timeout preserves Stage 1 verified suggestions fail-safe.
        provider3, client3 = _mock_provider(
            lambda _r: (_ for _ in ()).throw(httpx.ReadTimeout("slow"))
        )
        try:
            res3, tel3, meta3 = extract_with_neuro_symbolic_cascade(
                hybrid_packet, provider3, retrieval_mode="eligible_lines"
            )
        finally:
            client3.close()
        self.assertEqual(res3["model_calls"], 1)
        self.assertEqual(res3["status"], "manual_review")
        self.assertEqual(res3["suggestions"]["patient_id"]["value"], pid)
        self.assertEqual(res3["suggestions"]["authored_on"]["value"], "2026-12-10")
        self.assertIsNone(res3["suggestions"]["referrer"])
        self.assertIsNone(res3["suggestions"]["receiving_service"])
        self.assertIn({"code": "PROVIDER_TIMEOUT", "field": None}, res3["issues"])
        self.assertEqual(tel3.get("provider_timeout"), 1)
        self.assertEqual(meta3["stages"]["patient_id"], "symbolic")

    def test_cross_field_span_disjointness_and_label_scoped_chunks_block_role_swaps(self):
        from clinical.evaluation.dataset import load_dataset

        # 1) On c4_v1 omitted-field (referrer omitted; all 3 lines explicitly labelled for other
        #    fields), cascade skips Stage 2 with 0 LLM calls instead of letting the LLM swap roles.
        ds = load_dataset()
        omitted = next(
            c
            for c in ds.select(("dev", "validation"))
            if c["template_id"] == "omitted-field" and c["language"] == "fa"
        )
        provider, client = _mock_provider(
            lambda _r: (_ for _ in ()).throw(
                AssertionError("Stage 2 must not run without eligible fields")
            )
        )
        try:
            res, tel, meta = extract_with_neuro_symbolic_cascade(
                omitted["packet"], provider, retrieval_mode="eligible_lines"
            )
        finally:
            client.close()
        self.assertEqual(res["model_calls"], 0)
        self.assertTrue(meta["short_circuited"])
        self.assertEqual(tel.get("cascade_stage2_skipped_no_eligible_fields"), 1)
        graded = grade(omitted, res, allow_model_calls=True)
        self.assertFalse(graded["critical_failure"])
        self.assertEqual(graded["counts"]["correct_abstentions"], 1)

        # 2) On unlabelled narrative prose, assigning the same verbatim span to two distinct fields
        #    is blocked deterministically via cross_field_overlap_rejections.
        prose_case = author_challenge_case("narrative-multi-sentence", "en", 1)
        cid = f"{prose_case['packet']['documents'][0]['document_id']}:0"
        same_org = prose_case["gold"]["referrer"]["value"]

        def overlap_handler(_request):
            content = {
                "patient_id": {
                    "value": prose_case["gold"]["patient_id"]["value"],
                    "chunk_id": cid,
                    "confidence": 0.9,
                },
                "referrer": {"value": same_org, "chunk_id": cid, "confidence": 0.9},
                "receiving_service": {"value": same_org, "chunk_id": cid, "confidence": 0.9},
                "authored_on": {
                    "value": prose_case["gold"]["authored_on"]["value"],
                    "chunk_id": cid,
                    "confidence": 0.9,
                },
            }
            return httpx.Response(
                200,
                json={
                    "message": {"role": "assistant", "content": json.dumps(content)},
                    "prompt_eval_count": 80,
                    "eval_count": 40,
                },
            )

        provider2, client2 = _mock_provider(overlap_handler)
        try:
            res2, tel2, _, _ = extract_with_local_model(
                prose_case["packet"], provider2, retrieval_mode="eligible_lines"
            )
        finally:
            client2.close()
        self.assertEqual(res2["suggestions"]["referrer"]["value"], same_org)
        self.assertIsNone(res2["suggestions"]["receiving_service"])
        self.assertEqual(tel2.get("cross_field_overlap_rejections"), 1)

    def test_stage15_semantic_obsolescence_gate_requires_verbatim_unlabelled_quote(self):
        # 1) Grounded inline paraphrase in Persian is withheld cleanly with 0 critical failures.
        obsolete_case = author_challenge_case("inline-paraphrase-obsolete", "fa", 1)
        doc = obsolete_case["packet"]["documents"][0]
        first_line = doc["text"].splitlines()[0]
        line_id = f"{doc['document_id']}:0"

        def grounded_obsolete_handler(_request):
            decision = {
                "document_status": "obsolete_or_disregard",
                "line_id": line_id,
                "evidence_quote": first_line,
            }
            return httpx.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(decision, ensure_ascii=False),
                    },
                    "prompt_eval_count": 70,
                    "eval_count": 20,
                },
            )

        provider, client = _mock_provider(grounded_obsolete_handler)
        try:
            res, tel, meta = extract_with_neuro_symbolic_cascade(
                obsolete_case["packet"],
                provider,
                retrieval_mode="eligible_lines",
                semantic_obsolescence_gate=True,
            )
        finally:
            client.close()
        self.assertEqual(res["model_calls"], 1)
        self.assertEqual(tel.get("stage15_documents_withheld"), 1)
        self.assertTrue(meta["stage15_decision"]["grounded"])
        self.assertTrue(all(v is None for v in res["suggestions"].values()))
        graded = grade(obsolete_case, res, allow_model_calls=True)
        self.assertFalse(graded["critical_failure"])
        self.assertEqual(graded["counts"]["correct_abstentions"], 4)

        # 2) Ungrounded obsolescence hallucination on a valid BiDi packet is rejected fail-closed,
        #    preserving all 4 Stage-1 verified suggestions.
        bidi_case = author_challenge_case("bidi-unicode-inline-spans", "en", 1)
        bidi_line_id = f"{bidi_case['packet']['documents'][0]['document_id']}:0"

        def hallucinated_obsolete_handler(_request):
            decision = {
                "document_status": "obsolete_or_disregard",
                "line_id": bidi_line_id,
                "evidence_quote": "This text does not exist in the document",
            }
            return httpx.Response(
                200,
                json={
                    "message": {"role": "assistant", "content": json.dumps(decision)},
                    "prompt_eval_count": 70,
                    "eval_count": 20,
                },
            )

        provider2, client2 = _mock_provider(hallucinated_obsolete_handler)
        try:
            res2, tel2, meta2 = extract_with_neuro_symbolic_cascade(
                bidi_case["packet"],
                provider2,
                retrieval_mode="eligible_lines",
                semantic_obsolescence_gate=True,
            )
        finally:
            client2.close()
        self.assertEqual(tel2.get("stage15_ungrounded_obsolescence_rejected"), 1)
        self.assertFalse(meta2["stage15_decision"]["grounded"])
        self.assertTrue(all(v is not None for v in res2["suggestions"].values()))
        graded2 = grade(bidi_case, res2, allow_model_calls=True)
        self.assertFalse(graded2["critical_failure"])
        self.assertEqual(graded2["counts"]["correct_supported"], 4)

        # 3) Mocked end-to-end verification with Stage-1.5 enabled resolves all 6 baseline criticals.
        gate_summary = run_mocked_verification(
            schema_mode="flat_v2",
            architecture="neuro_symbolic_cascade",
            semantic_obsolescence_gate=True,
        )
        self.assertTrue(gate_summary["semantic_obsolescence_gate"])
        self.assertEqual(gate_summary["model_critical_cases"], 0)
        self.assertEqual(gate_summary["gained_supported_fields"], 23)
        self.assertEqual(gate_summary["lost_supported_fields"], 0)
        self.assertEqual(gate_summary["model_calls_total"], 18)

    def test_cli_plan_check_mock_and_reject_external_url(self):
        env = {**os.environ, "PYTHONUTF8": "1"}
        planned = plan("qwen2.5:1.5b")
        self.assertEqual(planned["architecture"], "neuro_symbolic_cascade")
        self.assertEqual(planned["schema_mode"], "flat_v2")
        self.assertTrue(planned["logprobs_enabled"])
        self.assertFalse(planned["runtime_provider_changed"])
        self.assertFalse(planned["promotion_eligible"])

        cascade_summary = run_mocked_verification(
            schema_mode="flat_v2", architecture="neuro_symbolic_cascade"
        )
        self.assertEqual(cascade_summary["architecture"], "neuro_symbolic_cascade")
        self.assertEqual(cascade_summary["model_calls_total"], 6)
        self.assertEqual(cascade_summary["symbolic_short_circuits"], 24)
        self.assertEqual(cascade_summary["gained_supported_fields"], 23)
        self.assertEqual(cascade_summary["lost_supported_fields"], 0)
        self.assertIsNotNone(cascade_summary["neural_logprob_brier"])

        for extra_args, expected_rc in (
            (["--plan", "--model", "qwen2.5:1.5b"], 0),
            (
                [
                    "--check-mock",
                    "--architecture",
                    "neuro_symbolic_cascade",
                    "--schema-mode",
                    "flat_v2",
                ],
                0,
            ),
            (
                [
                    "--check-mock",
                    "--architecture",
                    "neuro_symbolic_cascade",
                    "--semantic-obsolescence-gate",
                    "--schema-mode",
                    "flat_v2",
                ],
                0,
            ),
            (["--check-mock", "--architecture", "llm_only", "--schema-mode", "flat_v2"], 0),
            (["--check-mock", "--architecture", "llm_only", "--schema-mode", "legacy_anyof_v1"], 0),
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
