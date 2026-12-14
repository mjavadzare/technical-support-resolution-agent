import json
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import BaseCommand, CommandError, call_command
from rest_framework.authtoken.models import Token

from clinical.fixtures import traceable_example
from clinical.models import ClinicalMembership, ClinicalOrganization, ReferralPacket
from clinical.workflow import create_snapshot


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
            ClinicalMembership.objects.get_or_create(
                user=user,
                defaults={"organization": organization, "role": role},
            )
            credentials[role] = Token.objects.get_or_create(user=user)[0].key
            if (
                role == "coordinator"
                and not ReferralPacket.objects.filter(organization=organization).exists()
            ):
                for language in ["en", "fa", "nl", "de", "ja"]:
                    for missing in [False, True]:
                        packet, evidence = traceable_example(language, missing=missing)
                        create_snapshot(
                            user, request_id=str(uuid4()), packet=packet, evidence=evidence
                        )
        target = expected.parent / "clinical-browser-credentials.json"
        target.write_text(json.dumps(credentials, indent=2) + "\n", "utf-8")
        self.stdout.write(
            "Synthetic sandbox ready. Tokens are in the ignored local credentials file."
        )
        self.stdout.write(
            "Run: python manage.py runserver 127.0.0.1:8002 --noreload --settings=support_agent.clinical_browser_settings"
        )
