"""Durable two-phase FHIR R4 export dispatch with bounded leases and fencing-token CAS."""

import math
from datetime import datetime, timedelta
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from clinical.audit_chain import FORBIDDEN_AUDIT_SUBSTRINGS, record_audit_event
from clinical.contracts import input_digest
from clinical.fhir_r4 import (
    FhirContractError,
    FhirSandboxError,
    idempotency_key_for,
    map_export_to_fhir_r4,
    validate_sandbox_base_url,
)
from clinical.models import ClinicalMembership, FhirExportDispatch
from clinical.services import ClinicalPolicyError, membership_for
from clinical.workflow import export_packet

DEFAULT_DISPATCH_LEASE_SECONDS = 30.0
MAX_DISPATCH_LEASE_SECONDS = 3600.0


@transaction.atomic
def create_fhir_dispatch(
    user,
    packet_id,
    *,
    request_id,
    expected_version,
    input_sha256,
    assessment_sha256,
    target_base_url,
):
    member = membership_for(user, ClinicalMembership.Role.CLINICIAN)
    try:
        normalized_url = validate_sandbox_base_url(target_base_url)
    except FhirSandboxError:
        raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400) from None

    artifact, _ = export_packet(
        user,
        packet_id,
        request_id=request_id,
        expected_version=expected_version,
        input_sha256=input_sha256,
        assessment_sha256=assessment_sha256,
    )
    try:
        envelope = map_export_to_fhir_r4(artifact.body, recorded=artifact.created_at.isoformat())
    except FhirContractError:
        raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE") from None

    idem_key = idempotency_key_for(envelope, str(artifact.request_id))
    dispatch, created = FhirExportDispatch.objects.get_or_create(
        export=artifact,
        defaults={
            "organization": member.organization,
            "requested_by": user,
            "target_base_url": normalized_url,
            "bundle_sha256": envelope["bundle_sha256"],
            "idempotency_key": idem_key,
            "state": FhirExportDispatch.State.PENDING,
        },
    )
    if not created:
        if (
            dispatch.target_base_url != normalized_url
            or dispatch.bundle_sha256 != envelope["bundle_sha256"]
            or dispatch.idempotency_key != idem_key
        ):
            raise ClinicalPolicyError("CLINICAL_IDEMPOTENCY_CONFLICT")
        return dispatch, False

    record_audit_event(
        organization=member.organization,
        actor=user,
        actor_role=member.role,
        event_type="fhir_dispatch_created",
        packet=artifact.packet,
        export=artifact,
        metadata={
            "bundle_sha256": dispatch.bundle_sha256,
            "idempotency_key": dispatch.idempotency_key,
            "state": dispatch.state,
        },
    )
    return dispatch, True


def _validate_lease_args(*, lease_seconds, worker_id, now):
    if (
        type(lease_seconds) not in (int, float)
        or not math.isfinite(lease_seconds)
        or not 0.0 < float(lease_seconds) <= MAX_DISPATCH_LEASE_SECONDS
    ):
        raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
    if worker_id is None:
        owner = f"worker-{uuid4().hex[:16]}"
    else:
        if (
            not isinstance(worker_id, str)
            or not worker_id.strip()
            or worker_id != worker_id.strip()
            or len(worker_id) > 64
            or any(marker in worker_id.lower() for marker in FORBIDDEN_AUDIT_SUBSTRINGS)
        ):
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
        owner = worker_id
    if now is None:
        current_time = timezone.now()
    else:
        if not isinstance(now, datetime) or not timezone.is_aware(now):
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
        current_time = now
    return float(lease_seconds), owner, current_time


def _apply_sandbox_outcome(dispatch, outcome, *, now=None):
    status = outcome["status"]
    state_map = {
        "delivered": (FhirExportDispatch.State.DELIVERED, "fhir_dispatch_delivered"),
        "reconciled_existing": (
            FhirExportDispatch.State.RECONCILED_EXISTING,
            "fhir_dispatch_reconciled",
        ),
        "unknown_outcome": (
            FhirExportDispatch.State.UNKNOWN_OUTCOME,
            "fhir_dispatch_unknown_outcome",
        ),
    }
    new_state, event_type = state_map[status]
    dispatch.state = new_state
    dispatch.lease_owner = ""
    dispatch.lease_expires_at = None
    dispatch.last_http_status = outcome.get("http_status")
    dispatch.server_bundle_id = outcome.get("server_bundle_id") or ""
    dispatch.last_error_code = ""
    dispatch.updated_at = now if now is not None else timezone.now()
    dispatch.save(
        update_fields=[
            "state",
            "lease_owner",
            "lease_expires_at",
            "last_http_status",
            "server_bundle_id",
            "last_error_code",
            "updated_at",
        ]
    )
    record_audit_event(
        organization=dispatch.organization,
        actor=dispatch.requested_by,
        actor_role=ClinicalMembership.Role.CLINICIAN,
        event_type=event_type,
        packet=dispatch.export.packet,
        export=dispatch.export,
        metadata={
            "attempt": dispatch.attempts,
            "bundle_sha256": dispatch.bundle_sha256,
            "idempotency_key": dispatch.idempotency_key,
            "state": dispatch.state,
            "http_status": dispatch.last_http_status,
            "server_bundle_id": dispatch.server_bundle_id,
            "duplicate_prevented": bool(outcome.get("duplicate_prevented", False)),
        },
    )
    return dispatch


def _record_sandbox_failure(dispatch, error_code, *, now=None):
    dispatch.state = FhirExportDispatch.State.FAILED
    dispatch.lease_owner = ""
    dispatch.lease_expires_at = None
    dispatch.last_error_code = error_code
    dispatch.updated_at = now if now is not None else timezone.now()
    dispatch.save(
        update_fields=[
            "state",
            "lease_owner",
            "lease_expires_at",
            "last_error_code",
            "updated_at",
        ]
    )
    record_audit_event(
        organization=dispatch.organization,
        actor=dispatch.requested_by,
        actor_role=ClinicalMembership.Role.CLINICIAN,
        event_type="fhir_dispatch_failed",
        packet=dispatch.export.packet,
        export=dispatch.export,
        metadata={
            "attempt": dispatch.attempts,
            "bundle_sha256": dispatch.bundle_sha256,
            "idempotency_key": dispatch.idempotency_key,
            "state": dispatch.state,
            "error_code": error_code,
        },
    )
    return dispatch


def _verified_envelope(dispatch):
    artifact = dispatch.export
    if artifact.body_sha256 != input_digest(artifact.body):
        raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE")
    envelope = map_export_to_fhir_r4(artifact.body, recorded=artifact.created_at.isoformat())
    if envelope["bundle_sha256"] != dispatch.bundle_sha256:
        raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE")
    return envelope


def _claim_dispatch_attempt(
    dispatch_id,
    target_base_url,
    *,
    force_reconcile=False,
    lease_seconds=DEFAULT_DISPATCH_LEASE_SECONDS,
    worker_id=None,
    now=None,
):
    """Phase 1: durably commit DISPATCHING with a bounded lease and monotone fencing token."""
    lease_secs, owner, current_time = _validate_lease_args(
        lease_seconds=lease_seconds, worker_id=worker_id, now=now
    )
    with transaction.atomic():
        dispatch = (
            FhirExportDispatch.objects.select_for_update()
            .select_related("export", "export__packet", "organization", "requested_by")
            .get(pk=dispatch_id)
        )
        if dispatch.state in FhirExportDispatch.TERMINAL_STATES:
            return dispatch, None, None, None, None, None
        if target_base_url != dispatch.target_base_url:
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
        if (
            dispatch.state == FhirExportDispatch.State.DISPATCHING
            and dispatch.lease_expires_at is not None
            and dispatch.lease_expires_at > current_time
        ):
            raise ClinicalPolicyError("CLINICAL_DISPATCH_LEASE_ACTIVE", 409)
        envelope = _verified_envelope(dispatch)
        lease_reclaimed = dispatch.state == FhirExportDispatch.State.DISPATCHING
        # Any previous in-flight crash (expired DISPATCHING lease) or UNKNOWN_OUTCOME must reconcile first.
        reconcile_required = force_reconcile or dispatch.state in (
            FhirExportDispatch.State.UNKNOWN_OUTCOME,
            FhirExportDispatch.State.DISPATCHING,
        )
        dispatch.state = FhirExportDispatch.State.DISPATCHING
        dispatch.attempts += 1
        dispatch.lease_owner = owner
        dispatch.lease_expires_at = current_time + timedelta(seconds=lease_secs)
        dispatch.updated_at = current_time
        dispatch.save(
            update_fields=[
                "state",
                "attempts",
                "lease_owner",
                "lease_expires_at",
                "updated_at",
            ]
        )
        record_audit_event(
            organization=dispatch.organization,
            actor=dispatch.requested_by,
            actor_role=ClinicalMembership.Role.CLINICIAN,
            event_type="fhir_dispatch_started",
            packet=dispatch.export.packet,
            export=dispatch.export,
            metadata={
                "attempt": dispatch.attempts,
                "bundle_sha256": dispatch.bundle_sha256,
                "idempotency_key": dispatch.idempotency_key,
                "lease_reclaimed": lease_reclaimed,
                "state": dispatch.state,
            },
        )
        return (
            dispatch,
            envelope,
            str(dispatch.export.request_id),
            "reconcile" if reconcile_required else "deliver",
            dispatch.attempts,
            owner,
        )


def _finalize_dispatch_attempt(
    dispatch_id,
    *,
    expected_attempt,
    lease_owner,
    outcome=None,
    error_code=None,
    now=None,
):
    """Phase 2: persist final outcome only if the monotone fencing token and lease owner match."""
    with transaction.atomic():
        dispatch = (
            FhirExportDispatch.objects.select_for_update()
            .select_related("export", "export__packet", "organization", "requested_by")
            .get(pk=dispatch_id)
        )
        if (
            dispatch.state != FhirExportDispatch.State.DISPATCHING
            or dispatch.attempts != expected_attempt
            or dispatch.lease_owner != lease_owner
        ):
            record_audit_event(
                organization=dispatch.organization,
                actor=dispatch.requested_by,
                actor_role=ClinicalMembership.Role.CLINICIAN,
                event_type="fhir_dispatch_stale_attempt_ignored",
                packet=dispatch.export.packet,
                export=dispatch.export,
                metadata={
                    "attempt": expected_attempt,
                    "bundle_sha256": dispatch.bundle_sha256,
                    "current_attempt": dispatch.attempts,
                    "idempotency_key": dispatch.idempotency_key,
                    "state": dispatch.state,
                },
            )
            return dispatch
        if error_code is not None:
            return _record_sandbox_failure(dispatch, error_code, now=now)
        return _apply_sandbox_outcome(dispatch, outcome, now=now)


def execute_fhir_dispatch(
    dispatch_id,
    *,
    sandbox_client,
    lease_seconds=DEFAULT_DISPATCH_LEASE_SECONDS,
    worker_id=None,
    now=None,
    _finalize=None,
):
    finalize_fn = _finalize if _finalize is not None else _finalize_dispatch_attempt
    dispatch, envelope, request_id, mode, attempt, owner = _claim_dispatch_attempt(
        dispatch_id,
        sandbox_client.base_url,
        force_reconcile=False,
        lease_seconds=lease_seconds,
        worker_id=worker_id,
        now=now,
    )
    if mode is None:
        return dispatch
    try:
        if mode == "reconcile":
            outcome = sandbox_client.reconcile(envelope, request_id=request_id)
        else:
            outcome = sandbox_client.deliver(envelope, request_id=request_id)
    except FhirSandboxError:
        return finalize_fn(
            dispatch_id,
            expected_attempt=attempt,
            lease_owner=owner,
            error_code="FHIR_RECONCILIATION_FAILED"
            if mode == "reconcile"
            else "FHIR_SANDBOX_REJECTED",
            now=now,
        )
    return finalize_fn(
        dispatch_id, expected_attempt=attempt, lease_owner=owner, outcome=outcome, now=now
    )


def reconcile_fhir_dispatch(
    dispatch_id,
    *,
    sandbox_client,
    lease_seconds=DEFAULT_DISPATCH_LEASE_SECONDS,
    worker_id=None,
    now=None,
    _finalize=None,
):
    finalize_fn = _finalize if _finalize is not None else _finalize_dispatch_attempt
    dispatch, envelope, request_id, mode, attempt, owner = _claim_dispatch_attempt(
        dispatch_id,
        sandbox_client.base_url,
        force_reconcile=True,
        lease_seconds=lease_seconds,
        worker_id=worker_id,
        now=now,
    )
    if mode is None:
        return dispatch
    try:
        outcome = sandbox_client.reconcile(envelope, request_id=request_id)
    except FhirSandboxError:
        return finalize_fn(
            dispatch_id,
            expected_attempt=attempt,
            lease_owner=owner,
            error_code="FHIR_RECONCILIATION_FAILED",
            now=now,
        )
    return finalize_fn(
        dispatch_id, expected_attempt=attempt, lease_owner=owner, outcome=outcome, now=now
    )


def dispatch_data(dispatch):
    return {
        "dispatch_id": str(dispatch.pk),
        "export_id": str(dispatch.export_id),
        "packet_id": str(dispatch.export.packet_id),
        "target_base_url": dispatch.target_base_url,
        "bundle_sha256": dispatch.bundle_sha256,
        "idempotency_key": dispatch.idempotency_key,
        "state": dispatch.state,
        "attempts": dispatch.attempts,
        "lease_owner": dispatch.lease_owner or None,
        "lease_expires_at": dispatch.lease_expires_at.isoformat()
        if dispatch.lease_expires_at
        else None,
        "last_http_status": dispatch.last_http_status,
        "server_bundle_id": dispatch.server_bundle_id or None,
        "last_error_code": dispatch.last_error_code or None,
        "created_at": dispatch.created_at.isoformat(),
        "updated_at": dispatch.updated_at.isoformat(),
    }
