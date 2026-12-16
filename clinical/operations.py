"""Backward-compatible facade for C6 clinical operations.

Focused implementations live in:
- ``clinical.audit_chain``: redacted audit metadata, per-org SHA-256 hash chain and verification.
- ``clinical.access_lifecycle``: clinical principal creation, token rotation and revocation.
- ``clinical.fhir_dispatch``: durable two-phase FHIR R4 outbox dispatch, bounded leases and CAS.
"""

from clinical.access_lifecycle import (
    _token_prefix,
    _write_private_credentials,
    create_clinical_principal,
    revoke_clinical_principal,
    rotate_clinical_token,
)
from clinical.audit_chain import (
    ALLOWED_AUDIT_METADATA_KEYS,
    AUDIT_EVENT_TYPES,
    FORBIDDEN_AUDIT_SUBSTRINGS,
    _sanitize_audit_metadata,
    audit_event_data,
    record_audit_event,
    verify_clinical_audit_chain,
)
from clinical.fhir_dispatch import (
    DEFAULT_DISPATCH_LEASE_SECONDS,
    MAX_DISPATCH_LEASE_SECONDS,
    _apply_sandbox_outcome,
    _claim_dispatch_attempt,
    _finalize_dispatch_attempt,
    _record_sandbox_failure,
    _validate_lease_args,
    _verified_envelope,
    create_fhir_dispatch,
    dispatch_data,
)
from clinical.fhir_dispatch import (
    execute_fhir_dispatch as _execute_fhir_dispatch,
)
from clinical.fhir_dispatch import (
    reconcile_fhir_dispatch as _reconcile_fhir_dispatch,
)


def execute_fhir_dispatch(
    dispatch_id,
    *,
    sandbox_client,
    lease_seconds=DEFAULT_DISPATCH_LEASE_SECONDS,
    worker_id=None,
    now=None,
):
    return _execute_fhir_dispatch(
        dispatch_id,
        sandbox_client=sandbox_client,
        lease_seconds=lease_seconds,
        worker_id=worker_id,
        now=now,
        _finalize=_finalize_dispatch_attempt,
    )


def reconcile_fhir_dispatch(
    dispatch_id,
    *,
    sandbox_client,
    lease_seconds=DEFAULT_DISPATCH_LEASE_SECONDS,
    worker_id=None,
    now=None,
):
    return _reconcile_fhir_dispatch(
        dispatch_id,
        sandbox_client=sandbox_client,
        lease_seconds=lease_seconds,
        worker_id=worker_id,
        now=now,
        _finalize=_finalize_dispatch_attempt,
    )


__all__ = [
    "ALLOWED_AUDIT_METADATA_KEYS",
    "AUDIT_EVENT_TYPES",
    "DEFAULT_DISPATCH_LEASE_SECONDS",
    "FORBIDDEN_AUDIT_SUBSTRINGS",
    "MAX_DISPATCH_LEASE_SECONDS",
    "_apply_sandbox_outcome",
    "_claim_dispatch_attempt",
    "_finalize_dispatch_attempt",
    "_record_sandbox_failure",
    "_sanitize_audit_metadata",
    "_token_prefix",
    "_validate_lease_args",
    "_verified_envelope",
    "_write_private_credentials",
    "audit_event_data",
    "create_clinical_principal",
    "create_fhir_dispatch",
    "dispatch_data",
    "execute_fhir_dispatch",
    "reconcile_fhir_dispatch",
    "record_audit_event",
    "revoke_clinical_principal",
    "rotate_clinical_token",
    "verify_clinical_audit_chain",
]
