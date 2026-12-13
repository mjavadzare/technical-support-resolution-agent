from django.core.management.base import BaseCommand

from support.models import Dispatch
from support.processing import publish_dispatch


class Command(BaseCommand):
    help = "Republish bounded pending dispatches after a broker or web-process interruption."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        limit = max(1, min(options["limit"], 1000))
        ids = list(
            Dispatch.objects.filter(state=Dispatch.State.PENDING)
            .order_by("created_at")
            .values_list("pk", flat=True)[:limit]
        )
        sent = sum(publish_dispatch(value) for value in ids)
        self.stdout.write(f"Published {sent}/{len(ids)} pending dispatches.")
