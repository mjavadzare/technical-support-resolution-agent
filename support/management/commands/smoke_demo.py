import json
import time
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from support.demo import INVALID_INPUT, VALID_INPUT, ensure_organization, ensure_principal
from support.models import Dispatch, Job, JobState, Membership
from support.processing import submit_upload, verify_report


class Command(BaseCommand):
    help = "Exercise normal, transient, queue-delay, and validation scenarios with inline tasks or a real worker."

    def add_arguments(self, parser):
        parser.add_argument("--broker", action="store_true")
        parser.add_argument("--timeout", type=int, default=30)

    def handle(self, *args, **options):
        if not settings.SIMULATOR_ENABLED:
            raise CommandError("Smoke scenarios require SIMULATOR_ENABLED=true.")
        if options["broker"] == settings.CELERY_TASK_ALWAYS_EAGER:
            raise CommandError(
                "Use --broker only with eager execution disabled; otherwise enable eager execution."
            )
        suffix = uuid.uuid4().hex[:12]
        organization = ensure_organization(f"smoke-{suffix}")
        user = ensure_principal(f"smoke-{suffix}", organization, Membership.Role.OPERATOR)
        cases = {
            "success": submit_upload(user, VALID_INPUT, "Smoke: valid input"),
            "transient": submit_upload(
                user, VALID_INPUT, "Smoke: transient dependency", Job.Fault.TRANSIENT
            ),
            "invalid": submit_upload(user, INVALID_INPUT, "Smoke: invalid input"),
            "queued": submit_upload(user, VALID_INPUT, "Smoke: queue delay", Job.Fault.QUEUE_DELAY),
        }
        deadline = time.monotonic() + max(1, min(options["timeout"], 60))
        expected = [cases[name].job_id for name in ["success", "transient", "invalid"]]
        while Job.objects.filter(
            pk__in=expected, state__in=[JobState.QUEUED, JobState.RUNNING]
        ).exists():
            if time.monotonic() >= deadline:
                raise CommandError(
                    "Timed out waiting for real task completion; check worker logs and pending dispatches."
                )
            time.sleep(0.1)
        success = cases["success"]
        if not verify_report(success).passed:
            raise CommandError("The valid report did not pass independent verification.")
        for name, code in [
            ("transient", "DEPENDENCY_UNAVAILABLE"),
            ("invalid", "INPUT_VALIDATION_FAILED"),
        ]:
            job = Job.objects.select_related("current_attempt").get(pk=cases[name].job_id)
            if job.state != JobState.FAILED or job.current_attempt.failure_code != code:
                raise CommandError(f"Unexpected terminal state for {name}.")
        queued = Job.objects.get(pk=cases["queued"].job_id)
        if (
            queued.state != JobState.QUEUED
            or queued.current_attempt.dispatch.state != Dispatch.State.HELD
        ):
            raise CommandError("The queue-delay scenario was not held as specified.")
        self.stdout.write(
            json.dumps(
                {
                    "mode": "broker" if options["broker"] else "inline",
                    "verified_reports": 1,
                    "typed_failures": 2,
                    "held_jobs": 1,
                }
            )
        )
