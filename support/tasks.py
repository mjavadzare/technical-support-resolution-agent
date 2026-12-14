from celery import shared_task

from support.processing import process_attempt


@shared_task
def generate_report(attempt_id):
    process_attempt(attempt_id)
    from support.recovery import reconcile_attempt

    reconcile_attempt(attempt_id)
    from support.replacements import reconcile_replacement

    reconcile_replacement(attempt_id)


@shared_task(soft_time_limit=100, time_limit=120)
def investigate_ticket(run_id):
    from support.investigations import run_investigation

    run_investigation(run_id)


@shared_task
def worker_heartbeat(enqueued_at):
    from datetime import datetime

    from support.operations import record_heartbeat

    # Use enqueue time: a delayed/replayed task must not manufacture fresh health.
    record_heartbeat("worker", datetime.fromisoformat(enqueued_at))
