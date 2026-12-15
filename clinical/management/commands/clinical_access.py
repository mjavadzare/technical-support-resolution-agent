"""Host-administrator clinical access lifecycle; never prints tokens to stdout."""

import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError

from clinical.models import ClinicalMembership, ClinicalOrganization
from clinical.operations import (
    create_clinical_principal,
    revoke_clinical_principal,
    rotate_clinical_token,
)


class Command(BaseCommand):
    help = (
        "Create, rotate, or revoke a scoped clinical principal while preserving immutable history."
    )

    def add_arguments(self, parser):
        parser.add_argument("operation", choices=["create", "rotate", "revoke"])
        parser.add_argument("--username", required=True)
        parser.add_argument("--organization")
        parser.add_argument("--create-organization", action="store_true")
        parser.add_argument("--role", choices=ClinicalMembership.Role.values)
        parser.add_argument("--credentials-file", type=Path)

    def handle(self, *args, **options):
        operation = options["operation"]
        username = options["username"]
        try:
            if operation == "create":
                org_name = options["organization"]
                role = options["role"]
                cred_path = options["credentials_file"]
                if not org_name or not role or not cred_path:
                    raise CommandError(
                        "Create requires --organization, --role and --credentials-file."
                    )
                if options["create_organization"]:
                    org, _ = ClinicalOrganization.objects.get_or_create(name=org_name)
                else:
                    org = ClinicalOrganization.objects.get(name=org_name)
                _, prefix = create_clinical_principal(
                    username=username,
                    organization=org,
                    role=role,
                    credentials_file=cred_path,
                )
            elif operation == "rotate":
                cred_path = options["credentials_file"]
                if not cred_path:
                    raise CommandError("Rotate requires --credentials-file.")
                _, prefix = rotate_clinical_token(username=username, credentials_file=cred_path)
            else:
                revoke_clinical_principal(username=username)
                prefix = ""
        except CommandError:
            raise
        except (
            OSError,
            ValidationError,
            IntegrityError,
            get_user_model().DoesNotExist,
            ClinicalMembership.DoesNotExist,
            ClinicalOrganization.DoesNotExist,
        ):
            raise CommandError(
                "Clinical access change rejected; check username, organization, role and private output path."
            ) from None
        except Exception:
            raise CommandError(
                "Clinical access change failed; inspect durable state without exposing credentials."
            ) from None
        self.stdout.write(
            json.dumps(
                {
                    "operation": operation,
                    "status": "ok",
                    "token_sha256_prefix": prefix or None,
                }
            )
        )
