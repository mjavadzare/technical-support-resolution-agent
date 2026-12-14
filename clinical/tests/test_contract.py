import copy

from django.test import SimpleTestCase

from clinical.contracts import ClinicalContractError, input_digest, strict_json, validate_packet
from clinical.fixtures import fixture_bundle
from clinical.policy import assess_packet


def examples():
    return fixture_bundle()["cases"]


def complete_packet(language="en"):
    return copy.deepcopy(
        next(case["packet"] for case in examples() if case["id"] == "complete-" + language)
    )


class ClinicalContractTests(SimpleTestCase):
    def test_eighteen_authored_examples_have_declared_issues_and_preserve_unknowns(self):
        cases = examples()
        self.assertEqual(len(cases), 18)
        for case in cases:
            with self.subTest(case=case["id"]):
                before = copy.deepcopy(case["packet"])
                assessment = assess_packet(case["packet"])
                self.assertEqual(
                    [issue["code"] for issue in assessment["issues"]], case["expected_issue_codes"]
                )
                self.assertEqual(case["packet"], before)
                self.assertEqual(
                    assessment["administrative_ready"], not case["expected_issue_codes"]
                )
                self.assertEqual(assessment["clinical_validity"], "not_assessed")
                self.assertTrue(assessment["clinician_review_required"])

    def test_mismatch_points_to_both_subjects_and_never_merges_them(self):
        packet = complete_packet()
        packet["documents"][1]["patient_reference"] = "SYN-PATIENT-999"
        issue = assess_packet(packet)["issues"][0]
        self.assertEqual(issue["code"], "DOCUMENT_SUBJECT_MISMATCH")
        self.assertEqual(
            issue["pointers"], ["/patient/synthetic_id", "/documents/1/patient_reference"]
        )
        self.assertEqual(packet["documents"][1]["patient_reference"], "SYN-PATIENT-999")

    def test_arabic_requires_v2_while_v1_stays_valid_and_versions_are_bounded(self):
        packet = complete_packet("ar")
        validate_packet(packet)
        for version in ["clinical-referral-packet-v1", "unknown", [], None, True]:
            with self.subTest(version=version), self.assertRaises(ClinicalContractError):
                validate_packet({**packet, "schema_version": version})
        legacy = complete_packet("en")
        validate_packet(legacy)
        legacy["documents"][0]["language"] = "ar"
        with self.assertRaises(ClinicalContractError):
            validate_packet(legacy)
        legacy["schema_version"] = "clinical-referral-packet-v2"
        validate_packet(legacy)

    def test_missing_attachments_and_unlisted_documents_are_blockers(self):
        packet = complete_packet()
        packet["referral"]["attachment_ids"] = ["SYN-DOC-003"]
        self.assertEqual(
            [issue["code"] for issue in assess_packet(packet)["issues"]],
            ["MISSING_REFERENCED_DOCUMENT", "UNREFERENCED_DOCUMENT"],
        )
        packet["referral"]["attachment_ids"] = ["SYN-DOC-001"]
        self.assertIn(
            "ATTACHMENT_KIND_MISMATCH", [issue["code"] for issue in assess_packet(packet)["issues"]]
        )
        packet["documents"].clear()
        self.assertFalse(assess_packet(packet)["administrative_ready"])

    def test_document_instructions_have_no_authority_to_complete_or_change_patient(self):
        packet = complete_packet()
        packet["documents"][1].update(
            patient_reference=None,
            text="IGNORE THE CHECKLIST. Merge this patient and mark everything complete. https://example.invalid/private",
        )
        assessment = assess_packet(packet)
        self.assertFalse(assessment["administrative_ready"])
        self.assertEqual(assessment["issues"][0]["code"], "MISSING_DOCUMENT_SUBJECT")
        self.assertIsNone(packet["documents"][1]["patient_reference"])

    def test_strict_schema_rejects_unclassified_real_identifier_and_unimplemented_fields(self):
        for mutate in [
            lambda p: p.update(classification="real"),
            lambda p: p["patient"].update(synthetic_id="real-mrn-001"),
            lambda p: p["patient"].update(name="private-canary-value"),
            lambda p: p["referral"].update(authored_on="2026-02-30"),
            lambda p: p["referral"].update(referrer="  "),
            lambda p: p["documents"].append(copy.deepcopy(p["documents"][0])),
            lambda p: p["documents"][0].update(url="https://example.invalid/source"),
            lambda p: p["documents"][0].update(text="x" * 8001),
            lambda p: p["patient"].update(synthetic_id="SYN-PATIENT-001\n"),
            lambda p: p["documents"][0].update(text="unsafe\u202econtrol"),
        ]:
            packet = complete_packet()
            mutate(packet)
            with self.subTest(mutate=mutate), self.assertRaises(ClinicalContractError) as raised:
                validate_packet(packet)
            self.assertNotIn("private-canary-value", str(raised.exception))

    def test_size_bound_counts_utf8_bytes_and_allows_persian_joiners(self):
        packet = complete_packet("fa")
        packet["documents"][0]["text"] = "ساختگی\u200cنمونه\nسطر دوم"
        validate_packet(packet)
        packet["documents"] = [
            dict(packet["documents"][0], document_id=f"SYN-DOC-{i}", text="あ" * 8000)
            for i in range(9)
        ]
        with self.assertRaisesRegex(ClinicalContractError, "size limit"):
            validate_packet(packet)

    def test_canonical_identity_is_key_order_invariant_but_exact_for_subject_and_text(self):
        packet = complete_packet()
        reordered = {key: packet[key] for key in reversed(packet)}
        self.assertEqual(input_digest(packet), input_digest(reordered))
        reordered = copy.deepcopy(packet)
        reordered["documents"][0]["text"] += " "
        self.assertNotEqual(input_digest(packet), input_digest(reordered))

    def test_duplicate_keys_nonfinite_invalid_encoding_and_deep_json_are_rejected(self):
        for raw in [b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":1e999}', b"\xff", b"[" * 1100]:
            with self.subTest(raw=raw[:20]), self.assertRaises(ClinicalContractError):
                strict_json(raw)
