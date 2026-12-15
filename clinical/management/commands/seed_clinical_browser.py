import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import BaseCommand, CommandError, call_command
from rest_framework.authtoken.models import Token

from clinical.extraction_fixtures import seed_extraction_examples
from clinical.models import ClinicalMembership, ClinicalOrganization
from clinical.seeding import seed_examples


class Command(BaseCommand):
    help = "Seed a separate local synthetic browser database. No model or network requests."

    def handle(self, *args, **options):
        expected = settings.BASE_DIR / "artifacts" / "clinical-browser.sqlite3"
        if (
            not getattr(settings, "CLINICAL_BROWSER_ISOLATED", False)
            or Path(settings.DATABASES["default"]["NAME"]) != expected
            or settings.OPENAI_API_KEY
            or settings.OPENAI_MODEL
            or settings.CELERY_BROKER_URL != "memory://"
            or settings.ROOT_URLCONF != "clinical.browser_urls"
        ):
            raise CommandError("Use only --settings=support_agent.clinical_browser_settings.")
        expected.parent.mkdir(parents=True, exist_ok=True)
        call_command("migrate", interactive=False, verbosity=0)
        organization, _ = ClinicalOrganization.objects.get_or_create(name="Fictional local clinic")
        credentials = {}
        for role in ["coordinator", "clinician"]:
            user, created = get_user_model().objects.get_or_create(username="synthetic-" + role)
            if created:
                user.set_unusable_password()
                user.save(update_fields=["password"])
            member, _ = ClinicalMembership.objects.get_or_create(
                user=user,
                defaults={"organization": organization, "role": role},
            )
            if member.organization_id != organization.pk or member.role != role:
                raise CommandError("An existing sandbox principal has unexpected membership.")
            credentials[role] = Token.objects.get_or_create(user=user)[0].key
            if role == "coordinator":
                seed_examples(user, organization)
                seed_extraction_examples(user, organization)
        target = expected.parent / "clinical-browser-credentials.json"
        target.write_text(json.dumps(credentials, indent=2) + "\n", "utf-8")
        self.stdout.write(
            "Synthetic sandbox ready. Tokens are in the ignored local credentials file."
        )
        self.stdout.write(
            "Run: python manage.py runserver 127.0.0.1:8002 --noreload --settings=support_agent.clinical_browser_settings"
        )
