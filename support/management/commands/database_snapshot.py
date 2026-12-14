"""Private restore-check digest, never outputs rows, tokens or customer text."""

import hashlib
import json

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection, transaction

from evaluation.oracle import _encode


class Command(BaseCommand):
    help = "Hash persistent application/auth rows for a quiesced backup/restore comparison."

    def handle(self, *args, **options):
        with transaction.atomic():
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            snapshot, counts = {}, {}
            for model in sorted(
                apps.get_models(include_auto_created=True), key=lambda item: item._meta.label
            ):
                if model._meta.label == "support.ServiceHeartbeat":
                    continue  # Transient runtime health is not business recovery evidence.
                rows = list(model.objects.order_by("pk").values())
                snapshot[model._meta.label] = rows
                counts[model._meta.label] = len(rows)
            digest = hashlib.sha256(
                json.dumps(snapshot, default=_encode, sort_keys=True).encode()
            ).hexdigest()
        self.stdout.write(json.dumps({"sha256": digest, "counts": counts}, sort_keys=True))
