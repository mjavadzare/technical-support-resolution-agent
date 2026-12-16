"""C6 operational controls: clinical access lifecycle, durable FHIR dispatch and redacted audit."""

import hashlib
import json
import math
import os
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from clinical.contracts import input_digest
from clinical.fhir_r4 import (
    FhirContractError,
    FhirSandboxError,
    idempotency_key_for,
    map_export_to_fhir_r4,
    validate_sandbox_base_url,
)
from clinical.models import (
    AUDIT_CHAIN_VERSION,
    GENESIS_AUDIT_SHA256,
    ClinicalAuditEvent,
    ClinicalCredentialEvent,
    ClinicalMembership,
    ClinicalOrganization,
    FhirExportDispatch,
    audit_event_digest,
    canonical_audit_timestamp,
)
from clinical.services import ClinicalPolicyError, membership_for
from clinical.workflow import export_packet

AUDIT_EVENT_TYPES = frozenset(
    {
        "credential_created",
        "credential_rotated",
        "credential_revoked",
        "fhir_export_mapped",
        "fhir_dispatch_created",
        "fhir_dispatch_started",
        "fhir_dispatch_delivered",
        "fhir_dispatch_unknown_outcome",
        "fhir_dispatch_reconciled",
        "fhir_dispatch_failed",
        "fhir_dispatch_stale_attempt_ignored",
    }
)
ALLOWED_AUDIT_METADATA_KEYS = frozenset(
    {
        "attempt",
        "bundle_sha256",
        "current_attempt",
        "duplicate_prevented",
        "error_code",
        "http_status",
        "idempotency_key",
        "lease_reclaimed",
        "operation",
        "role",
        "server_bundle_id",
        "state",
        "token_sha256_prefix",
    }
)
FORBIDDEN_AUDIT_SUBSTRINGS = ("token ", "bearer ", "authorization")
DEFAULT_DISPATCH_LEASE_SECONDS = 30.0
MAX_DISPATCH_LEASE_SECONDS = 3600.0


def _token_prefix(token_key):
    return hashlib.sha256(token_key.encode("ascii")).hexdigest()[:12]


def _sanitize_audit_metadata(metadata):
    if metadata is None:
        return {}
    if not isinstance(metadata, dict):
        raise ValueError("Audit metadata must be a dictionary.")
    unknown = set(metadata) - ALLOWED_AUDIT_METADATA_KEYS
    if unknown:
        raise ValueError("Unsupported clinical audit metadata key.")
    cleaned = {}
    for key, value in metadata.items():
        if value is None or type(value) in (bool, int):
            cleaned[key] = value
        elif isinstance(value, str) and len(value) <= 128:
            lowered = value.lower()
            if any(marker in lowered for marker in FORBIDDEN_AUDIT_SUBSTRINGS):
                raise ValueError("Credentials or auth headers are forbidden in audit metadata.")
            cleaned[key] = value
        else:
            raise ValueError("Audit metadata values must be bounded scalars.")
    return cleaned


def record_audit_event(
    *,
    organization,
    event_type,
    actor=None,
    actor_role="",
    packet=None,
    export=None,
    metadata=None,
):
    if event_type not in AUDIT_EVENT_TYPES:
        raise ValueError("Unsupported clinical audit event type.")
    cleaned = _sanitize_audit_metadata(metadata)
    with transaction.atomic():
        # Acquire sink lock on ClinicalOrganization to serialize per-org hash-chain appends
        # without ever locking back onto packet/user/dispatch rows (deadlock-free lock DAG).
        ClinicalOrganization.objects.select_for_update().get(pk=organization.pk)
        previous = (
            ClinicalAuditEvent.objects.filter(organization=organization)
            .order_by("-sequence")
            .only("sequence", "event_sha256")
            .first()
        )
        sequence = (previous.sequence + 1) if previous is not None else 1
        prev_hash = previous.event_sha256 if previous is not None else GENESIS_AUDIT_SHA256
        event_id = uuid4()
        created_at = timezone.now()
        event_hash = audit_event_digest(
            event_id=event_id,
            organization_id=organization.pk,
            sequence=sequence,
            prev_event_sha256=prev_hash,
            actor_role=actor_role,
            event_type=event_type,
            packet_id=packet.pk if packet is not None else None,
            export_id=export.pk if export is not None else None,
            metadata=cleaned,
            created_at=created_at,
        )
        return ClinicalAuditEvent.objects.create(
            id=event_id,
            organization=organization,
            sequence=sequence,
            prev_event_sha256=prev_hash,
            event_sha256=event_hash,
            actor=actor,
            actor_role=actor_role,
            event_type=event_type,
            packet=packet,
            export=export,
            metadata=cleaned,
            created_at=created_at,
        )


def verify_clinical_audit_chain(*, organization_id=None):
    """Independently verify every per-organization SHA-256 clinical audit hash chain."""
    orgs = ClinicalOrganization.objects.order_by("id")
    if organization_id is not None:
        orgs = orgs.filter(pk=organization_id)
    org_reports = []
    failures = []
    total_events = 0

    for org in orgs:
        rows = list(ClinicalAuditEvent.objects.filter(organization=org).order_by("sequence", "id"))
        expected_seq = 1
        expected_prev = GENESIS_AUDIT_SHA256
        org_ok = True
        head_seq = 0
        head_hash = GENESIS_AUDIT_SHA256

        for row in rows:
            total_events += 1
            if row.sequence != expected_seq:
                org_ok = False
                failures.append(
                    {
                        "organization_id": str(org.pk),
                        "event_id": str(row.pk),
                        "code": "SEQUENCE_GAP_OR_MISMATCH",
                        "expected_sequence": expected_seq,
                        "actual_sequence": row.sequence,
                    }
                )
            if row.prev_event_sha256 != expected_prev:
                org_ok = False
                failures.append(
                    {
                        "organization_id": str(org.pk),
                        "event_id": str(row.pk),
                        "code": "PREV_HASH_MISMATCH",
                        "sequence": row.sequence,
                    }
                )
            recomputed = audit_event_digest(
                event_id=row.pk,
                organization_id=row.organization_id,
                sequence=row.sequence,
                prev_event_sha256=row.prev_event_sha256,
                actor_role=row.actor_role,
                event_type=row.event_type,
                packet_id=row.packet_id,
                export_id=row.export_id,
                metadata=row.metadata,
                created_at=row.created_at,
            )
            if row.event_sha256 != recomputed:
                org_ok = False
                failures.append(
                    {
                        "organization_id": str(org.pk),
                        "event_id": str(row.pk),
                        "code": "EVENT_HASH_MISMATCH",
                        "sequence": row.sequence,
                    }
                )
            expected_seq = row.sequence + 1
            expected_prev = row.event_sha256
            head_seq = row.sequence
            head_hash = row.event_sha256

        org_reports.append(
            {
                "organization_id": str(org.pk),
                "event_count": len(rows),
                "head_sequence": head_seq,
                "head_sha256": head_hash if rows else None,
                "verified": org_ok,
            }
        )

    return {
        "chain_version": AUDIT_CHAIN_VERSION,
        "verified": not failures,
        "organizations_checked": len(org_reports),
        "events_checked": total_events,
        "failures": failures,
        "organizations": org_reports,
    }


def _write_private_credentials(path, payload):
    path = Path(path)
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(payload, output)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
    return path


def create_clinical_principal(*, username, organization, role, credentials_file):
    if role not in ClinicalMembership.Role.values:
        raise ValidationError("Invalid clinical role.")
    created_file = None
    try:
        with transaction.atomic():
            user = get_user_model()(username=username, is_active=True)
            user.set_unusable_password()
            user.full_clean()
            user.save(force_insert=True)
            ClinicalMembership.objects.create(user=user, organization=organization, role=role)
            token = Token.objects.create(user=user)
            prefix = _token_prefix(token.key)
            ClinicalCredentialEvent.objects.create(
                organization=organization,
                user=user,
                role=role,
                operation=ClinicalCredentialEvent.Operation.CREATED,
                token_sha256_prefix=prefix,
            )
            record_audit_event(
                organization=organization,
                actor=user,
                actor_role=role,
                event_type="credential_created",
                metadata={
                    "operation": "created",
                    "role": role,
                    "token_sha256_prefix": prefix,
                },
            )
            created_file = _write_private_credentials(
                credentials_file,
                {
                    "username": username,
                    "organization_id": str(organization.pk),
                    "role": role,
                    "clinical_token": token.key,
                },
            )
            return user, prefix
    except Exception:
        if created_file:
            created_file.unlink(missing_ok=True)
        raise


def rotate_clinical_token(*, username, credentials_file):
    created_file = None
    try:
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().get(username=username)
            membership = ClinicalMembership.objects.select_related("organization").get(user=user)
            if not user.is_active:
                raise ValidationError("Revoked clinical principals cannot rotate tokens.")
            # Deleting the old DRF token immediately invalidates both API tokens and
            # signed export download cookies bound to SHA-256(token.key).
            Token.objects.filter(user=user).delete()
            token = Token.objects.create(user=user)
            prefix = _token_prefix(token.key)
            ClinicalCredentialEvent.objects.create(
                organization=membership.organization,
                user=user,
                role=membership.role,
                operation=ClinicalCredentialEvent.Operation.ROTATED,
                token_sha256_prefix=prefix,
            )
            record_audit_event(
                organization=membership.organization,
                actor=user,
                actor_role=membership.role,
                event_type="credential_rotated",
                metadata={
                    "operation": "rotated",
                    "role": membership.role,
                    "token_sha256_prefix": prefix,
                },
            )
            created_file = _write_private_credentials(
                credentials_file,
                {
                    "username": username,
                    "organization_id": str(membership.organization_id),
                    "role": membership.role,
                    "clinical_token": token.key,
                },
            )
            return user, prefix
    except Exception:
        if created_file:
            created_file.unlink(missing_ok=True)
        raise


def revoke_clinical_principal(*, username):
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(username=username)
        membership = ClinicalMembership.objects.select_related("organization").get(user=user)
        user.is_active = False
        user.save(update_fields=["is_active"])
        Token.objects.filter(user=user).delete()
        ClinicalCredentialEvent.objects.create(
            organization=membership.organization,
            user=user,
            role=membership.role,
            operation=ClinicalCredentialEvent.Operation.REVOKED,
            token_sha256_prefix="",
        )
        record_audit_event(
            organization=membership.organization,
            actor=user,
            actor_role=membership.role,
            event_type="credential_revoked",
            metadata={"operation": "revoked", "role": membership.role},
        )
        return user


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
):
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
        return _finalize_dispatch_attempt(
            dispatch_id,
            expected_attempt=attempt,
            lease_owner=owner,
            error_code="FHIR_RECONCILIATION_FAILED"
            if mode == "reconcile"
            else "FHIR_SANDBOX_REJECTED",
            now=now,
        )
    return _finalize_dispatch_attempt(
        dispatch_id, expected_attempt=attempt, lease_owner=owner, outcome=outcome, now=now
    )


def reconcile_fhir_dispatch(
    dispatch_id,
    *,
    sandbox_client,
    lease_seconds=DEFAULT_DISPATCH_LEASE_SECONDS,
    worker_id=None,
    now=None,
):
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
        return _finalize_dispatch_attempt(
            dispatch_id,
            expected_attempt=attempt,
            lease_owner=owner,
            error_code="FHIR_RECONCILIATION_FAILED",
            now=now,
        )
    return _finalize_dispatch_attempt(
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


def audit_event_data(event):
    return {
        "event_id": str(event.pk),
        "organization_id": str(event.organization_id),
        "sequence": event.sequence,
        "prev_event_sha256": event.prev_event_sha256,
        "event_sha256": event.event_sha256,
        "actor_role": event.actor_role,
        "event_type": event.event_type,
        "packet_id": str(event.packet_id) if event.packet_id else None,
        "export_id": str(event.export_id) if event.export_id else None,
        "metadata": event.metadata,
        "created_at": canonical_audit_timestamp(event.created_at),
    }
