"""Verify tamper-evident per-organization SHA-256 hash chains on ClinicalAuditEvent."""

import json
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from clinical.operations import verify_clinical_audit_chain


class Command(BaseCommand):
    help = "Verify SHA-256 hash chains and sequence continuity on ClinicalAuditEvent."

    def add_arguments(self, parser):
        parser.add_argument(
            "--organization-id",
            default=None,
            help="Optional clinical organization UUID to verify.",
        )

    def handle(self, *args, **options):
        org_id = options["organization_id"]
        if org_id is not None:
            try:
                org_id = str(UUID(org_id))
            except ValueError:
                raise CommandError("Invalid --organization-id UUID.") from None
        report = verify_clinical_audit_chain(organization_id=org_id)
        self.stdout.write(json.dumps(report, sort_keys=True))
        if not report["verified"]:
            raise CommandError(
                f"Clinical audit hash chain verification failed ({len(report['failures'])} issue(s))."
            )
