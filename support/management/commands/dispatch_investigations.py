from django.core.management.base import BaseCommand
from django.utils import timezone

from support.investigations import fail_run, publish_run
from support.models import InvestigationRun


class Command(BaseCommand):
    help = "Republish pending investigations and fail expired runs without repeating model calls."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        limit = max(1, min(options["limit"], 1000))
        expired = list(
            InvestigationRun.objects.filter(
                state="running", deadline_at__lte=timezone.now()
            ).values_list("pk", flat=True)[:limit]
        )
        for run_id in expired:
            fail_run(run_id, "WORKER_INTERRUPTED_OR_DEADLINE_EXCEEDED")
        pending = list(
            InvestigationRun.objects.filter(state="pending")
            .order_by("created_at")
            .values_list("pk", flat=True)[:limit]
        )
        sent = sum(publish_run(run_id) for run_id in pending)
        self.stdout.write(f"published={sent} expired={len(expired)}")
