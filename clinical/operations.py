"""C6 operational controls: clinical access lifecycle, durable FHIR dispatch and redacted audit."""

import hashlib
import json
import os
from pathlib import Path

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
    ClinicalAuditEvent,
    ClinicalCredentialEvent,
    ClinicalMembership,
    FhirExportDispatch,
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
    }
)
ALLOWED_AUDIT_METADATA_KEYS = frozenset(
    {
        "bundle_sha256",
        "duplicate_prevented",
        "error_code",
        "http_status",
        "idempotency_key",
        "operation",
        "role",
        "server_bundle_id",
        "state",
        "token_sha256_prefix",
    }
)
FORBIDDEN_AUDIT_SUBSTRINGS = ("token ", "bearer ", "authorization")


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
    return ClinicalAuditEvent.objects.create(
        organization=organization,
        actor=actor,
        actor_role=actor_role,
        event_type=event_type,
        packet=packet,
        export=export,
        metadata=_sanitize_audit_metadata(metadata),
    )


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


def _apply_sandbox_outcome(dispatch, outcome):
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
    dispatch.last_http_status = outcome.get("http_status")
    dispatch.server_bundle_id = outcome.get("server_bundle_id") or ""
    dispatch.last_error_code = ""
    dispatch.updated_at = timezone.now()
    dispatch.save(
        update_fields=[
            "state",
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
            "bundle_sha256": dispatch.bundle_sha256,
            "idempotency_key": dispatch.idempotency_key,
            "state": dispatch.state,
            "http_status": dispatch.last_http_status,
            "server_bundle_id": dispatch.server_bundle_id,
            "duplicate_prevented": bool(outcome.get("duplicate_prevented", False)),
        },
    )
    return dispatch


def _record_sandbox_failure(dispatch, error_code):
    dispatch.state = FhirExportDispatch.State.FAILED
    dispatch.last_error_code = error_code
    dispatch.updated_at = timezone.now()
    dispatch.save(update_fields=["state", "last_error_code", "updated_at"])
    record_audit_event(
        organization=dispatch.organization,
        actor=dispatch.requested_by,
        actor_role=ClinicalMembership.Role.CLINICIAN,
        event_type="fhir_dispatch_failed",
        packet=dispatch.export.packet,
        export=dispatch.export,
        metadata={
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


def _claim_dispatch_attempt(dispatch_id, target_base_url, *, force_reconcile=False):
    """Phase 1: durably commit DISPATCHING before any network I/O so crashes reconcile safely."""
    with transaction.atomic():
        dispatch = (
            FhirExportDispatch.objects.select_for_update()
            .select_related("export", "export__packet", "organization", "requested_by")
            .get(pk=dispatch_id)
        )
        if dispatch.state in FhirExportDispatch.TERMINAL_STATES:
            return dispatch, None, None, None
        if target_base_url != dispatch.target_base_url:
            raise ClinicalPolicyError("CLINICAL_INVALID_ARGUMENT", 400)
        envelope = _verified_envelope(dispatch)
        # Any previous in-flight crash (DISPATCHING) or UNKNOWN_OUTCOME must reconcile first.
        reconcile_required = force_reconcile or dispatch.state in (
            FhirExportDispatch.State.UNKNOWN_OUTCOME,
            FhirExportDispatch.State.DISPATCHING,
        )
        dispatch.state = FhirExportDispatch.State.DISPATCHING
        dispatch.attempts += 1
        dispatch.updated_at = timezone.now()
        dispatch.save(update_fields=["state", "attempts", "updated_at"])
        record_audit_event(
            organization=dispatch.organization,
            actor=dispatch.requested_by,
            actor_role=ClinicalMembership.Role.CLINICIAN,
            event_type="fhir_dispatch_started",
            packet=dispatch.export.packet,
            export=dispatch.export,
            metadata={
                "bundle_sha256": dispatch.bundle_sha256,
                "idempotency_key": dispatch.idempotency_key,
                "state": dispatch.state,
            },
        )
        return (
            dispatch,
            envelope,
            str(dispatch.export.request_id),
            "reconcile" if reconcile_required else "deliver",
        )


def _finalize_dispatch_attempt(dispatch_id, *, outcome=None, error_code=None):
    """Phase 2: persist final outcome in a separate transaction after network I/O completes."""
    with transaction.atomic():
        dispatch = (
            FhirExportDispatch.objects.select_for_update()
            .select_related("export", "export__packet", "organization", "requested_by")
            .get(pk=dispatch_id)
        )
        if dispatch.state in FhirExportDispatch.TERMINAL_STATES:
            return dispatch
        if error_code is not None:
            return _record_sandbox_failure(dispatch, error_code)
        return _apply_sandbox_outcome(dispatch, outcome)


def execute_fhir_dispatch(dispatch_id, *, sandbox_client):
    dispatch, envelope, request_id, mode = _claim_dispatch_attempt(
        dispatch_id, sandbox_client.base_url, force_reconcile=False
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
            error_code="FHIR_RECONCILIATION_FAILED"
            if mode == "reconcile"
            else "FHIR_SANDBOX_REJECTED",
        )
    return _finalize_dispatch_attempt(dispatch_id, outcome=outcome)


def reconcile_fhir_dispatch(dispatch_id, *, sandbox_client):
    dispatch, envelope, request_id, mode = _claim_dispatch_attempt(
        dispatch_id, sandbox_client.base_url, force_reconcile=True
    )
    if mode is None:
        return dispatch
    try:
        outcome = sandbox_client.reconcile(envelope, request_id=request_id)
    except FhirSandboxError:
        return _finalize_dispatch_attempt(dispatch_id, error_code="FHIR_RECONCILIATION_FAILED")
    return _finalize_dispatch_attempt(dispatch_id, outcome=outcome)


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
        "actor_role": event.actor_role,
        "event_type": event.event_type,
        "packet_id": str(event.packet_id) if event.packet_id else None,
        "export_id": str(event.export_id) if event.export_id else None,
        "metadata": event.metadata,
        "created_at": event.created_at.isoformat(),
    }
