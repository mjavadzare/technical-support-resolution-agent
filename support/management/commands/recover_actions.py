import json

from django.core.management.base import BaseCommand, CommandError
from django.db.models import F, Q
from django.utils import timezone

from support.actions import PolicyError
from support.models import Action
from support.processing import publish_dispatch
from support.recovery import execute_retry, reconcile_action


class Command(BaseCommand):
    help = "Expire proposals, resume approvals and reconcile/republish existing retry attempts."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 1000:
            raise CommandError("Limit must be between 1 and 1000.")
        ids = list(
            Action.objects.filter(
                Q(state="authorized")
                | Q(state="pending_approval", expires_at__lte=timezone.now())
                | Q(execution__isnull=False, execution__finished_at__isnull=True)
            )
            .order_by(F("execution__last_reconciled_at").asc(nulls_first=True), "created_at", "id")
            .values_list("pk", flat=True)[: options["limit"]]
        )
        resumed, published, errors = 0, 0, 0
        for action_id in ids:
            try:
                action = reconcile_action(action_id)
                if action.state == Action.State.AUTHORIZED:
                    action = execute_retry(
                        action.approval.approver,
                        action.ticket_id,
                        action.pk,
                        request_hash=action.request_hash,
                    )
                    resumed += 1
                if action.state == Action.State.DISPATCHING:
                    published += publish_dispatch(
                        action.execution.attempt.dispatch.pk, republish=True
                    )
            except PolicyError:
                # Known pre-dispatch policy denials are already persisted by the service.
                continue
            except Exception as exc:
                errors += 1
                self.stderr.write(f"action_id={action_id} error={type(exc).__name__}")
        self.stdout.write(
            json.dumps(
                {
                    "considered": len(ids),
                    "resumed": resumed,
                    "published": published,
                    "errors": errors,
                }
            )
        )
        if errors:
            raise CommandError(
                "Some actions could not be reconciled; inspect their durable state and retry recovery."
            )
