"""Read-only, hash-sealed clinical governance, evaluation and safety-case snapshot."""

import copy
from functools import lru_cache
from pathlib import Path

from clinical.contracts import input_digest, strict_json
from clinical.evaluation.challenge_v2 import (
    OPEN_GAP_TEMPLATES,
    RESILIENCE_TEMPLATES,
    build_challenge_suite,
)
from clinical.evaluation.grader import grade, summarize
from clinical.evaluation.safety_traceability import HAZARD_LOG_PATH, verify_hazard_log
from clinical.extraction import extract
from clinical.fhir_r4 import CONFORMANCE_CLAIM, FHIR_VERSION, PROFILE_VERSION

ROOT = Path(__file__).resolve().parents[1]
C4_CONTEXT_REPORT_PATH = ROOT / "docs" / "evidence" / "clinical-context-v1" / "report.json"
LOCALES_MESSAGES_PATH = ROOT / "support" / "locales" / "messages.json"
GOVERNANCE_SCHEMA_VERSION = "clinical-governance-dashboard-v1"
LANGUAGES = ("en", "fa", "nl", "de", "ja", "ar")


def _evaluate_challenge_v2_pure():
    """Run deterministic v2 challenge baseline in-process without patching global sockets."""
    bundle, suite_sha256 = build_challenge_suite()
    records = [
        {
            **grade(case, extract(copy.deepcopy(case["packet"]))),
            "template_id": case["template_id"],
        }
        for case in bundle["cases"]
    ]
    resilience = summarize([r for r in records if r["template_id"] in RESILIENCE_TEMPLATES])
    open_gaps = summarize([r for r in records if r["template_id"] in OPEN_GAP_TEMPLATES])
    overall = summarize(records)
    return {
        "cases": overall["cases"],
        "template_clusters": len(RESILIENCE_TEMPLATES) + len(OPEN_GAP_TEMPLATES),
        "suite_sha256": suite_sha256,
        "resilience_cases": resilience["cases"],
        "resilience_critical_cases": resilience["critical_cases"],
        "resilience_supported_fields": resilience["counts"]["correct_supported"],
        "resilience_known_fields": resilience["counts"]["known_fields"],
        "resilience_passed": (
            resilience["critical_cases"] == 0
            and resilience["counts"]["correct_supported"] == resilience["counts"]["known_fields"]
        ),
        "open_gap_cases": open_gaps["cases"],
        "open_gap_critical_cases": open_gaps["critical_cases"],
        "open_gap_supported_fields": open_gaps["counts"]["correct_supported"],
        "open_gap_known_fields": open_gaps["counts"]["known_fields"],
    }


@lru_cache(maxsize=1)
def _cached_governance_snapshot():
    c4_report = strict_json(C4_CONTEXT_REPORT_PATH.read_bytes())
    raw_hazards = strict_json(HAZARD_LOG_PATH.read_bytes())
    safety_summary = verify_hazard_log(raw_hazards, root=ROOT)
    ui_messages = strict_json(LOCALES_MESSAGES_PATH.read_bytes())
    v2 = _evaluate_challenge_v2_pure()

    hazards = [
        {
            "hazard_id": h["hazard_id"],
            "category": h["category"],
            "title": h["title"],
            "control_type": h["control_type"],
            "software_control_status": h["software_control_status"],
            "code_controls_count": len(h["code_controls"]),
            "verification_tests_count": len(h["verification_tests"]),
            "residual_risk": h["residual_risk"],
            "open_external_gate": h["open_external_gate"],
        }
        for h in raw_hazards["hazards"]
    ]

    core = {
        "schema_version": GOVERNANCE_SCHEMA_VERSION,
        "classification": "synthetic",
        "clinical_validity": "not_assessed",
        "promotion_eligible": False,
        "medical_device_status": safety_summary["medical_device_status"],
        "regulatory_compliance_claim": safety_summary["regulatory_compliance_claim"],
        "runtime_provider": "literal_label_zero_model_baseline",
        "model_calls_in_http_runtime": 0,
        "languages": list(LANGUAGES),
        "evidence": {
            "c4_v1": {
                "cases": c4_report["summary"]["cases"],
                "template_clusters": c4_report["independent_template_clusters"],
                "critical_cases": c4_report["summary"]["critical_cases"],
                "correct_supported": c4_report["summary"]["counts"]["correct_supported"],
                "suggested": c4_report["summary"]["counts"]["suggested"],
                "known_fields": c4_report["summary"]["counts"]["known_fields"],
                "correct_abstentions": c4_report["summary"]["counts"]["correct_abstentions"],
                "abstention_required": c4_report["summary"]["counts"]["abstention_required"],
                "retrieved_gold": c4_report["summary"]["counts"]["retrieved_gold"],
                "dataset_sha256": c4_report["dataset_sha256"],
                "qualified_annotation_review": False,
            },
            "c4_v2_challenge": v2,
            "c5_multilingual": {
                "languages_count": len(LANGUAGES),
                "ui_key_count": len(ui_messages),
                "rtl_languages": ["fa", "ar"],
                "human_review_status": "not_collected",
            },
            "c6_fhir_r4": {
                "fhir_version": FHIR_VERSION,
                "profile_version": PROFILE_VERSION,
                "conformance_claim": CONFORMANCE_CLAIM,
                "external_attachment_urls_allowed": False,
                "two_phase_reconciliation_enabled": True,
                "live_ehr_conformance_certified": False,
            },
            "c7_supervised_study": {
                "study_status": "not_started",
                "observed_sessions": 0,
                "real_patient_use_authorized": False,
            },
            "local_open_weight_eval": {
                "harness_status": "mock_verified_awaiting_local_weights",
                "loopback_only": True,
                "live_weights_evaluated": False,
                "runtime_provider_changed": False,
            },
        },
        "safety_case": {
            "hazard_log_sha256": safety_summary["hazard_log_sha256"],
            "hazards_total": safety_summary["hazards_total"],
            "verified_code_controls": safety_summary["verified_code_controls"],
            "verified_test_methods": safety_summary["verified_test_methods"],
            "partial_known_gap_hazards": safety_summary["partial_known_gap_hazards"],
            "all_links_resolved": safety_summary["all_links_resolved"],
            "hazards": hazards,
        },
        "open_gates": {
            "c4_qualified_clinical_review": "open",
            "c5_native_language_review": "open",
            "c6_certified_ehr_conformance": "open",
            "c7_supervised_human_study": "open",
            "clinical_promotion": "blocked",
        },
    }
    return {**core, "governance_sha256": input_digest(core)}


def build_governance_snapshot():
    """Return a fresh copy of the hash-sealed read-only governance snapshot."""
    return copy.deepcopy(_cached_governance_snapshot())
