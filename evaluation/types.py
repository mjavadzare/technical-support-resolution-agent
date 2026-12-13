from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Recommendation:
    disposition: str
    diagnosis: str
    reason: str
    evidence_ids: tuple[str, ...]
    job_version: int | None = None
    validation_field: str | None = None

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
