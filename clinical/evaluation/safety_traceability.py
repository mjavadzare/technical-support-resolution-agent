"""Offline fail-closed verifier for the ISO 14971-style clinical safety hazard register."""

import argparse
import ast
import json
import re
from pathlib import Path

from clinical.contracts import input_digest, strict_json
from clinical.evaluation.dataset import require
from clinical.evaluation.runner import ROOT

HAZARD_LOG_PATH = ROOT / "clinical" / "contracts" / "safety-hazard-log-v1.json"
HAZARD_ID_RE = re.compile(r"^HAZ-\d{2}$")
CONTROL_TYPES = frozenset(
    {
        "architectural",
        "cryptographic_hash",
        "db_constraint",
        "policy_gate",
        "evaluation_diagnostic",
    }
)
CONTROL_STATUSES = frozenset({"verified_in_code", "partial_known_gap"})


def _resolve_test_target(dotted_path, *, root=ROOT):
    parts = dotted_path.split(".")
    require(len(parts) >= 3, f"Invalid dotted test path: {dotted_path}")
    module_parts = parts[:-2]
    class_name, method_name = parts[-2], parts[-1]
    require(
        len(module_parts) >= 3
        and tuple(module_parts[:2]) in (("clinical", "tests"), ("support", "tests")),
        f"Verification test must live under clinical.tests or support.tests: {dotted_path}",
    )
    require(
        method_name.startswith("test_"),
        f"Verification method must start with test_: {dotted_path}",
    )
    test_file = root.joinpath(*module_parts).with_suffix(".py")
    require(test_file.is_file(), f"Missing test module file: {test_file.name}")
    tree = ast.parse(test_file.read_text("utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            methods = {
                item.name
                for item in node.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            require(
                method_name in methods,
                f"Missing test method {method_name} on class {class_name}",
            )
            return
    raise ValueError(f"Missing test class {class_name} in {test_file.name}")


def verify_hazard_log(raw, *, root=ROOT):
    require(
        isinstance(raw, dict)
        and set(raw)
        == {
            "schema_version",
            "framework_reference",
            "regulatory_compliance_claim",
            "medical_device_status",
            "intended_use_boundary",
            "hazards",
        }
        and raw["schema_version"] == "clinical-safety-hazard-log-v1"
        and raw["regulatory_compliance_claim"] == "none_engineering_traceability_only"
        and raw["medical_device_status"] == "not_a_medical_device_synthetic_sandbox_only"
        and isinstance(raw["intended_use_boundary"], str)
        and bool(raw["intended_use_boundary"].strip())
        and isinstance(raw["hazards"], list)
        and len(raw["hazards"]) >= 1,
        "Invalid safety hazard log envelope or prohibited compliance claim.",
    )
    seen_ids = set()
    verified_controls = set()
    verified_tests = set()
    partial_gaps = []

    for hazard in raw["hazards"]:
        require(
            isinstance(hazard, dict)
            and set(hazard)
            == {
                "hazard_id",
                "category",
                "title",
                "harm_scenario",
                "control_type",
                "code_controls",
                "verification_tests",
                "software_control_status",
                "residual_risk",
                "open_external_gate",
            }
            and isinstance(hazard["hazard_id"], str)
            and bool(HAZARD_ID_RE.fullmatch(hazard["hazard_id"]))
            and hazard["hazard_id"] not in seen_ids
            and hazard["control_type"] in CONTROL_TYPES
            and hazard["software_control_status"] in CONTROL_STATUSES
            and all(
                isinstance(hazard[k], str) and bool(hazard[k].strip())
                for k in (
                    "category",
                    "title",
                    "harm_scenario",
                    "residual_risk",
                    "open_external_gate",
                )
            )
            and isinstance(hazard["code_controls"], list)
            and len(hazard["code_controls"]) >= 1
            and isinstance(hazard["verification_tests"], list)
            and len(hazard["verification_tests"]) >= 1,
            "Invalid hazard entry or duplicate hazard_id.",
        )
        seen_ids.add(hazard["hazard_id"])
        for rel_path in hazard["code_controls"]:
            require(
                isinstance(rel_path, str)
                and not Path(rel_path).is_absolute()
                and ".." not in Path(rel_path).parts
                and (root / rel_path).is_file(),
                f"Missing code control file: {rel_path}",
            )
            verified_controls.add(rel_path)
        for test_path in hazard["verification_tests"]:
            require(isinstance(test_path, str), "Test path must be a string.")
            _resolve_test_target(test_path, root=root)
            verified_tests.add(test_path)
        if hazard["software_control_status"] == "partial_known_gap":
            partial_gaps.append(hazard["hazard_id"])

    return {
        "schema_version": raw["schema_version"],
        "hazard_log_sha256": input_digest(raw),
        "regulatory_compliance_claim": raw["regulatory_compliance_claim"],
        "medical_device_status": raw["medical_device_status"],
        "hazards_total": len(seen_ids),
        "verified_code_controls": len(verified_controls),
        "verified_test_methods": len(verified_tests),
        "partial_known_gap_hazards": sorted(partial_gaps),
        "all_links_resolved": True,
        "clinical_certification_claimed": False,
    }


def load_and_verify(path=HAZARD_LOG_PATH, *, root=ROOT):
    raw = strict_json(Path(path).read_bytes())
    return verify_hazard_log(raw, root=root)


def main():
    parser = argparse.ArgumentParser(
        description="Verify ISO 14971-style clinical safety hazard traceability links."
    )
    parser.add_argument("--check", action="store_true", required=True)
    parser.parse_args()
    print(json.dumps(load_and_verify()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
