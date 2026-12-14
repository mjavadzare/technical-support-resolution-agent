"""Host-administrator provisioning only; never exposes a token on stdout."""

import json
import os
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from rest_framework.authtoken.models import Token

from support.models import CredentialEvent, Membership, Organization


class Command(BaseCommand):
    help = "Create a fresh scoped operator, or revoke its access while preserving business history."

    def add_arguments(self, parser):
        parser.add_argument("operation", choices=["create", "revoke"])
        parser.add_argument("--username", required=True)
        parser.add_argument("--organization")
        parser.add_argument("--create-organization", action="store_true")
        parser.add_argument("--credentials-file", type=Path)

    def handle(self, *args, **options):
        created_file = None
        try:
            with transaction.atomic():
                users = get_user_model().objects
                if options["operation"] == "revoke":
                    user = users.select_for_update().get(username=options["username"])
                    if not Membership.objects.filter(user=user, role="operator").exists():
                        raise CommandError("Only an operator can be revoked with this command.")
                    user.is_active = False
                    user.save(update_fields=["is_active"])
                    Token.objects.filter(user=user).delete()
                    CredentialEvent.objects.create(user=user, operation="revoked")
                else:
                    path = options["credentials_file"]
                    slug = options["organization"]
                    if not path or not slug:
                        raise CommandError("Create requires --organization and --credentials-file.")
                    if options["create_organization"]:
                        organization, _ = Organization.objects.get_or_create(
                            slug=slug, defaults={"name": slug}
                        )
                        organization.full_clean()
                    else:
                        organization = Organization.objects.get(slug=slug)
                    # Never promotes or reactivates an existing username.
                    user = get_user_model()(username=options["username"], is_active=True)
                    user.set_unusable_password()
                    user.full_clean()
                    user.save(force_insert=True)
                    Membership.objects.create(user=user, organization=organization, role="operator")
                    token = Token.objects.create(user=user)
                    CredentialEvent.objects.create(user=user, operation="created")
                    # Parent must already exist. O_EXCL prevents overwriting credentials/symlinks.
                    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    created_file = path
                    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                        json.dump({"operator_token": token.key}, output)
                        output.write("\n")
                        output.flush()
                        os.fsync(output.fileno())
        except Exception as exc:
            if created_file:
                created_file.unlink(missing_ok=True)
            if isinstance(exc, CommandError):
                raise
            if isinstance(
                exc,
                (
                    OSError,
                    ValidationError,
                    IntegrityError,
                    get_user_model().DoesNotExist,
                    Organization.DoesNotExist,
                ),
            ):
                raise CommandError(
                    "Access change rejected; check username, organization and private output path."
                ) from None
            raise CommandError(
                "Access change failed; inspect durable state without exposing credentials."
            ) from None
        self.stdout.write(json.dumps({"operation": options["operation"], "status": "ok"}))
