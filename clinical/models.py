import uuid
from datetime import UTC

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from clinical.contracts import input_digest

AUDIT_CHAIN_VERSION = "clinical-audit-chain-v1"
GENESIS_AUDIT_SHA256 = "0" * 64


def canonical_audit_timestamp(dt):
    return dt.astimezone(UTC).isoformat(timespec="microseconds")


def audit_event_digest(
    *,
    event_id,
    organization_id,
    sequence,
    prev_event_sha256,
    actor_role,
    event_type,
    packet_id,
    export_id,
    metadata,
    created_at,
):
    timestamp = created_at if isinstance(created_at, str) else canonical_audit_timestamp(created_at)
    return input_digest(
        {
            "chain_version": AUDIT_CHAIN_VERSION,
            "event_id": str(event_id),
            "organization_id": str(organization_id),
            "sequence": int(sequence),
            "prev_event_sha256": prev_event_sha256,
            "actor_role": actor_role,
            "event_type": event_type,
            "packet_id": str(packet_id) if packet_id else None,
            "export_id": str(export_id) if export_id else None,
            "metadata": metadata,
            "created_at": timestamp,
        }
    )


class ClinicalOrganization(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    created_at = models.DateTimeField(default=timezone.now, editable=False)


class ClinicalMembership(models.Model):
    class Role(models.TextChoices):
        COORDINATOR = "coordinator"
        CLINICIAN = "clinician"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    organization = models.ForeignKey(ClinicalOrganization, on_delete=models.PROTECT)
    role = models.CharField(max_length=16, choices=Role.choices)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(role__in=["coordinator", "clinician"]), name="clinical_valid_role"
            )
        ]


class ReferralPacket(models.Model):
    class State(models.TextChoices):
        NEEDS_CLARIFICATION = "needs_clarification"
        READY = "ready_for_clinician_review"
        COMPLETE = "administratively_complete"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(ClinicalOrganization, on_delete=models.PROTECT)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    import_request_id = models.UUIDField()
    input_sha256 = models.CharField(max_length=64)
    payload = models.JSONField()
    version = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=32, choices=State.choices)
    synthetic_only = models.BooleanField(default=True)
    traceable = models.BooleanField(default=False)
    parent = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="successor"
    )
    revision = models.PositiveIntegerField(default=1)
    evidence = models.JSONField(default=dict)
    revision_request_sha256 = models.CharField(max_length=64, default="")
    correction_comment = models.CharField(max_length=2000, default="")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        indexes = [models.Index(fields=["organization", "created_at"])]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "submitted_by", "import_request_id"],
                name="clinical_unique_import_request",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="clinical_positive_version"),
            models.CheckConstraint(
                condition=Q(synthetic_only=True), name="clinical_synthetic_only"
            ),
            models.CheckConstraint(
                condition=Q(
                    state__in=[
                        "needs_clarification",
                        "ready_for_clinician_review",
                        "administratively_complete",
                    ]
                ),
                name="clinical_valid_packet_state",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            original = type(self).objects.get(pk=self.pk)
            frozen = (
                "organization_id",
                "submitted_by_id",
                "import_request_id",
                "payload",
                "input_sha256",
                "synthetic_only",
                "traceable",
                "parent_id",
                "revision",
                "evidence",
                "revision_request_sha256",
                "correction_comment",
            )
            if any(getattr(original, field) != getattr(self, field) for field in frozen):
                raise ValidationError("A clinical packet input is immutable.")
        return super().save(*args, **kwargs)


class AdministrativeReview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    packet = models.OneToOneField(
        ReferralPacket, on_delete=models.PROTECT, related_name="administrative_review"
    )
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    request_sha256 = models.CharField(max_length=64)
    input_sha256 = models.CharField(max_length=64)
    expected_version = models.PositiveIntegerField()
    assessment = models.JSONField()
    comment = models.CharField(max_length=2000)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("An administrative review is append-only.")
        return super().save(*args, **kwargs)


class CoordinatorReview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    packet = models.OneToOneField(ReferralPacket, on_delete=models.PROTECT)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    request_sha256 = models.CharField(max_length=64)
    assessment_sha256 = models.CharField(max_length=64)
    expected_version = models.PositiveIntegerField()
    comment = models.CharField(max_length=2000)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("A coordinator review is append-only.")
        return super().save(*args, **kwargs)


class PacketExport(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    packet = models.ForeignKey(ReferralPacket, on_delete=models.PROTECT)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    request_sha256 = models.CharField(max_length=64)
    body = models.JSONField()
    body_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["packet", "requested_by", "request_id"],
                name="clinical_unique_export_request",
            )
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("A packet export is immutable.")
        return super().save(*args, **kwargs)


class ExtractionRun(models.Model):
    """An immutable proposal; it confers no source-review or export permission."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    packet = models.ForeignKey(ReferralPacket, on_delete=models.PROTECT)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    request_sha256 = models.CharField(max_length=64)
    expected_version = models.PositiveIntegerField()
    assessment_sha256 = models.CharField(max_length=64)
    result = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["packet", "requested_by", "request_id"],
                name="clinical_unique_extraction_request",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("An extraction proposal is immutable.")
        return super().save(*args, **kwargs)


class ClinicalCredentialEvent(models.Model):
    class Operation(models.TextChoices):
        CREATED = "created"
        ROTATED = "rotated"
        REVOKED = "revoked"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(ClinicalOrganization, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    role = models.CharField(max_length=16, choices=ClinicalMembership.Role.choices)
    operation = models.CharField(max_length=16, choices=Operation.choices)
    token_sha256_prefix = models.CharField(max_length=12, default="")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        indexes = [models.Index(fields=["organization", "created_at"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(role__in=["coordinator", "clinician"]),
                name="clinical_credential_valid_role",
            ),
            models.CheckConstraint(
                condition=Q(operation__in=["created", "rotated", "revoked"]),
                name="clinical_credential_valid_op",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("A clinical credential event is append-only.")
        return super().save(*args, **kwargs)


class FhirExportDispatch(models.Model):
    class State(models.TextChoices):
        PENDING = "pending"
        DISPATCHING = "dispatching"
        UNKNOWN_OUTCOME = "unknown_outcome"
        DELIVERED = "delivered"
        RECONCILED_EXISTING = "reconciled_existing"
        FAILED = "failed"

    TERMINAL_STATES = frozenset({"delivered", "reconciled_existing"})

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(ClinicalOrganization, on_delete=models.PROTECT)
    export = models.OneToOneField(
        PacketExport, on_delete=models.PROTECT, related_name="fhir_dispatch"
    )
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    target_base_url = models.CharField(max_length=255)
    bundle_sha256 = models.CharField(max_length=64)
    idempotency_key = models.CharField(max_length=64, unique=True)
    state = models.CharField(max_length=24, choices=State.choices, default=State.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    lease_owner = models.CharField(max_length=64, blank=True, default="")
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    last_http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    server_bundle_id = models.CharField(max_length=120, blank=True)
    last_error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [
            models.Index(fields=["organization", "state", "created_at"]),
            models.Index(fields=["state", "lease_expires_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    state__in=[
                        "pending",
                        "dispatching",
                        "unknown_outcome",
                        "delivered",
                        "reconciled_existing",
                        "failed",
                    ]
                ),
                name="clinical_fhir_dispatch_valid_state",
            ),
            models.CheckConstraint(
                condition=~Q(state__in=["delivered", "reconciled_existing"])
                | (Q(lease_expires_at__isnull=True) & Q(lease_owner="")),
                name="clinical_fhir_dispatch_terminal_no_lease",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            original = type(self).objects.get(pk=self.pk)
            frozen = (
                "organization_id",
                "export_id",
                "requested_by_id",
                "target_base_url",
                "bundle_sha256",
                "idempotency_key",
            )
            if any(getattr(original, field) != getattr(self, field) for field in frozen):
                raise ValidationError("A FHIR export dispatch identity is immutable.")
            if self.attempts < original.attempts:
                raise ValidationError(
                    "A FHIR export dispatch attempt fencing token cannot decrease."
                )
            if original.state in self.TERMINAL_STATES and (
                self.state != original.state
                or self.server_bundle_id != original.server_bundle_id
                or self.attempts != original.attempts
                or self.lease_owner != original.lease_owner
                or self.lease_expires_at != original.lease_expires_at
            ):
                raise ValidationError("A completed FHIR export dispatch is immutable.")
        return super().save(*args, **kwargs)


class AppendOnlyAuditQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("A clinical audit event is append-only.")

    def delete(self):
        raise ValidationError("A clinical audit event is append-only.")


class ClinicalAuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(ClinicalOrganization, on_delete=models.PROTECT)
    sequence = models.PositiveBigIntegerField()
    prev_event_sha256 = models.CharField(max_length=64)
    event_sha256 = models.CharField(max_length=64)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT
    )
    actor_role = models.CharField(max_length=16, blank=True)
    event_type = models.CharField(max_length=48)
    packet = models.ForeignKey(ReferralPacket, null=True, blank=True, on_delete=models.PROTECT)
    export = models.ForeignKey(PacketExport, null=True, blank=True, on_delete=models.PROTECT)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    objects = AppendOnlyAuditQuerySet.as_manager()

    class Meta:
        indexes = [
            models.Index(fields=["organization", "created_at"]),
            models.Index(fields=["organization", "sequence"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "sequence"],
                name="clinical_audit_org_sequence_unique",
            ),
            models.CheckConstraint(
                condition=Q(sequence__gte=1),
                name="clinical_audit_positive_sequence",
            ),
            models.CheckConstraint(
                condition=~Q(sequence=1) | Q(prev_event_sha256=GENESIS_AUDIT_SHA256),
                name="clinical_audit_genesis_prev_hash",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("A clinical audit event is append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("A clinical audit event is append-only.")
