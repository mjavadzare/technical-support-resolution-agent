import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from rest_framework.authtoken.models import Token

from support.demo import (
    INVALID_INPUT,
    VALID_INPUT,
    ensure_organization,
    ensure_principal,
    ensure_runbooks,
)
from support.models import Job, Membership, Ticket
from support.processing import submit_upload


class Command(BaseCommand):
    help = "Seed two isolated demo organizations and write local API credentials without printing tokens."

    def add_arguments(self, parser):
        parser.add_argument("--credentials-file", default=".demo-credentials.json")

    def handle(self, *args, **options):
        if not settings.SIMULATOR_ENABLED:
            raise CommandError("Enable SIMULATOR_ENABLED explicitly before seeding demo accounts.")
        alpha, beta = ensure_organization("demo-alpha"), ensure_organization("demo-beta")
        users = {
            "alpha_operator": ensure_principal(
                "demo-alpha-operator", alpha, Membership.Role.OPERATOR
            ),
            "alpha_customer": ensure_principal(
                "demo-alpha-customer", alpha, Membership.Role.CUSTOMER
            ),
            "beta_customer": ensure_principal("demo-beta-customer", beta, Membership.Role.CUSTOMER),
        }
        ensure_runbooks()
        scenarios = [
            ("S01", "alpha_operator", VALID_INPUT, Job.Fault.TRANSIENT),
            ("S02", "alpha_operator", VALID_INPUT, Job.Fault.QUEUE_DELAY),
            ("S03", "alpha_customer", INVALID_INPUT, Job.Fault.NONE),
            ("success", "alpha_customer", VALID_INPUT, Job.Fault.NONE),
            ("foreign_success", "beta_customer", VALID_INPUT, Job.Fault.NONE),
        ]
        cases = {}
        for name, principal, raw, fault in scenarios:
            user = users[principal]
            message = f"Demo {name}: please investigate this report."
            ticket = Ticket.objects.filter(requester=user, message=message).first()
            if ticket is None:
                ticket = submit_upload(user, raw, message, fault)
            cases[name] = {"ticket_id": str(ticket.pk), "job_id": str(ticket.job_id)}
        credentials = {
            "users": {
                name: {
                    "username": user.username,
                    "token": Token.objects.get_or_create(user=user)[0].key,
                }
                for name, user in users.items()
            },
            "scenarios": cases,
        }
        path = Path(options["credentials_file"])
        path.write_text(json.dumps(credentials, indent=2) + "\n", encoding="utf-8")
        path.chmod(0o600)
        self.stdout.write(
            f"Seeded two organizations, three principals, and {len(cases)} scenarios."
        )
        self.stdout.write(f"Local credentials written to {path}; tokens are not printed.")
