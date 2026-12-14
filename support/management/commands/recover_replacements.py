import json

from django.core.management.base import BaseCommand, CommandError
from django.db.models import F

from support.models import ReplacementUpload
from support.processing import publish_dispatch
from support.replacements import reconcile_replacement


class Command(BaseCommand):
    help = "Reconcile or republish the same bounded corrected-upload attempt."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=20)

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 1000:
            raise CommandError("Limit must be 1..1000.")
        rows = list(
            ReplacementUpload.objects.filter(finished_at__isnull=True)
            .select_related("job")
            .order_by(F("last_reconciled_at").asc(nulls_first=True), "created_at", "id")[
                : options["limit"]
            ]
        )
        errors, published = 0, 0
        for row in rows:
            try:
                replacement = reconcile_replacement(row.attempt_id)
                if replacement.outcome == "processing":
                    published += publish_dispatch(row.attempt.dispatch.pk, republish=True)
            except Exception:
                errors += 1
        self.stdout.write(
            json.dumps({"considered": len(rows), "published": published, "errors": errors})
        )
        if errors:
            raise CommandError("Replacement reconciliation incomplete; inspect durable state.")
