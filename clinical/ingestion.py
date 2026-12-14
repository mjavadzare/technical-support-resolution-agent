"""Version dispatch; the v1 schema/pipeline/checklist fingerprints remain unchanged."""

from pathlib import Path

from clinical.contracts import V2_SCHEMA_PATH, input_digest
from clinical.pipeline import inspect_packet as inspect_v1
from clinical.pipeline import source_digest


def inspect_packet(payload):
    assessment = inspect_v1(payload)
    if payload["schema_version"] == "clinical-referral-packet-v1":
        return assessment
    core = {key: value for key, value in assessment.items() if key != "assessment_sha256"}
    core["provenance"] = {
        **core["provenance"],
        "pipeline_version": "synthetic-referral-ingest-v2",
        "schema_sha256": source_digest(V2_SCHEMA_PATH),
        "pipeline_sha256": input_digest(
            {
                "v1_implementation": assessment["provenance"]["pipeline_sha256"],
                "v2_dispatch": source_digest(Path(__file__)),
            }
        ),
    }
    return {**core, "assessment_sha256": input_digest(core)}
