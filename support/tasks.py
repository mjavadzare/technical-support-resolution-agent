from celery import shared_task

from support.processing import process_attempt


@shared_task
def generate_report(attempt_id):
    process_attempt(attempt_id)
    from support.recovery import reconcile_attempt

    reconcile_attempt(attempt_id)


@shared_task(soft_time_limit=100, time_limit=120)
def investigate_ticket(run_id):
    from support.investigations import run_investigation

    run_investigation(run_id)
