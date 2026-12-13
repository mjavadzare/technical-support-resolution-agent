from celery import shared_task

from support.processing import process_attempt


@shared_task
def generate_report(attempt_id):
    process_attempt(attempt_id)
