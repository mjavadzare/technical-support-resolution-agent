"""Clinical principal access lifecycle: creation, token rotation and revocation."""

import hashlib
import json
import os
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from rest_framework.authtoken.models import Token

from clinical.audit_chain import record_audit_event
from clinical.models import ClinicalCredentialEvent, ClinicalMembership


def _token_prefix(token_key):
    return hashlib.sha256(token_key.encode("ascii")).hexdigest()[:12]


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
