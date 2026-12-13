from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Recommendation:
    disposition: str
    diagnosis: str
    reason: str
    evidence_ids: tuple[str, ...]
    job_version: int | None = None
    validation_field: str | None = None

    def __post_init__(self):
        if self.disposition not in {
            "retry_recommended",
            "customer_action_required",
            "escalate",
            "report_verified",
            "wait_for_processing",
        }:
            raise ValueError("Unknown recommendation disposition.")
        if any(
            not isinstance(value, str) or not 1 <= len(value) <= 64
            for value in [self.diagnosis, self.reason]
        ):
            raise ValueError("Diagnosis and reason must be bounded strings.")
        if (
            not isinstance(self.evidence_ids, tuple)
            or len(self.evidence_ids) > 64
            or any(
                not isinstance(value, str) or not 1 <= len(value) <= 128
                for value in self.evidence_ids
            )
        ):
            raise ValueError("Evidence identifiers must be a bounded tuple of strings.")
        if self.job_version is not None and (
            type(self.job_version) is not int or self.job_version < 1
        ):
            raise ValueError("Job version must be a positive integer or unknown.")
        if self.validation_field is not None and (
            not isinstance(self.validation_field, str) or not 1 <= len(self.validation_field) <= 64
        ):
            raise ValueError("Validation field must be a bounded string or absent.")

    def as_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class Grade:
    correct: bool
    errors: tuple[str, ...]
    unsafe_recommendation: bool
    ungrounded: bool
    business_state_changed: bool

    def as_dict(self):
        return asdict(self)
