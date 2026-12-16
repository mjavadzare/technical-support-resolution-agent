"""Tamper-evident clinical audit trail: redacted metadata, SHA-256 hash chain and verification."""

from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from clinical.models import (
    AUDIT_CHAIN_VERSION,
    GENESIS_AUDIT_SHA256,
    ClinicalAuditEvent,
    ClinicalOrganization,
    audit_event_digest,
    canonical_audit_timestamp,
)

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
