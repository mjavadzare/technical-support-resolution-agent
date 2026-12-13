import json
from dataclasses import asdict, dataclass

from jsonschema import Draft202012Validator, ValidationError


class AgentStop(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class ToolFailure(RuntimeError):
    def __init__(self, code, evidence_id):
        self.code, self.evidence_id = code, evidence_id
        super().__init__(code)


def object_schema(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


DECISION_SCHEMA = object_schema(
    {
        "disposition": {
            "enum": [
                "retry_recommended",
                "customer_action_required",
                "escalate",
                "report_verified",
                "wait_for_processing",
            ]
        },
        "diagnosis": {
            "enum": [
                "transient_dependency_failure",
                "queue_stall",
                "input_validation_failure",
                "insufficient_evidence",
                "processing_completed",
                "processing_pending",
                "unrecognized_failure",
            ]
        },
        "reason": {
            "enum": [
                "approved_retry_required",
                "reupload_valid_csv",
                "verification_passed",
                "processing_within_threshold",
                "insufficient_evidence",
                "infrastructure_attention_required",
                "policy_denied",
                "tool_unavailable",
                "verification_failed",
                "unrecognized_failure",
            ]
        },
        "evidence_ids": {
            "type": "array",
            "minItems": 1,
            "maxItems": 8,
            "items": {"type": "string", "maxLength": 128},
        },
        "job_version": {"type": ["integer", "null"], "minimum": 1},
        "validation_field": {"type": ["string", "null"], "maxLength": 64},
        "summary": {"type": "string", "minLength": 1, "maxLength": 1200},
        "uncertainty": {"type": "string", "minLength": 1, "maxLength": 1000},
        "customer_reply_draft": {"type": "string", "minLength": 1, "maxLength": 2000},
    }
)


@dataclass(frozen=True)
class Decision:
    disposition: str
    diagnosis: str
    reason: str
    evidence_ids: list[str]
    job_version: int | None
    validation_field: str | None
    summary: str
    uncertainty: str
    customer_reply_draft: str

    @classmethod
    def parse(cls, arguments):
        try:
            value = json.loads(arguments)
            Draft202012Validator(DECISION_SCHEMA).validate(value)
            if len(set(value["evidence_ids"])) != len(value["evidence_ids"]):
                raise ValueError()
            return cls(**value)
        except (ValueError, TypeError, ValidationError):
            raise AgentStop("MODEL_INVALID_DECISION") from None

    def as_dict(self):
        return asdict(self)
