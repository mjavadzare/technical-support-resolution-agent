"""Bounded recovery runs independently of the broker it is repairing."""

import io
from contextlib import contextmanager
from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.db import connection, transaction
from django.utils import timezone

from support.models import ServiceHeartbeat


@contextmanager
def maintenance_lock():
    # Session lock covers network calls and multiple transactions; a crashed process releases it.
    if connection.vendor != "postgresql":
        yield True  # Local tests only; production settings require PostgreSQL.
        return
    key = 724113908271
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
        acquired = cursor.fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [key])


def record_heartbeat(name, observed_at, *, healthy=True):
    now = timezone.now()
    if observed_at > now or observed_at < now - timedelta(
        seconds=settings.OPERATIONS_MAX_AGE_SECONDS
    ):
        return
    with transaction.atomic():
        # get_or_create handles the initial unique-key race, then serialize updates.
        ServiceHeartbeat.objects.get_or_create(
            name=name,
            defaults={
                "observed_at": observed_at,
                "healthy": healthy,
                "release_id": settings.RELEASE_ID,
            },
        )
        heartbeat = ServiceHeartbeat.objects.select_for_update().get(name=name)
        if heartbeat.observed_at <= observed_at:
            heartbeat.observed_at = observed_at
            heartbeat.healthy = healthy
            heartbeat.release_id = settings.RELEASE_ID
            heartbeat.save()


def services_healthy():
    cutoff = timezone.now() - timedelta(seconds=settings.OPERATIONS_MAX_AGE_SECONDS)
    return (
        ServiceHeartbeat.objects.filter(
            name__in=["maintenance", "worker"],
            observed_at__gte=cutoff,
            observed_at__lte=timezone.now(),
            healthy=True,
            release_id=settings.RELEASE_ID,
        ).count()
        == 2
    )


def maintenance_cycle(limit):
    from support.tasks import worker_heartbeat

    failures = []
    with maintenance_lock() as acquired:
        if not acquired:
            return {"status": "skipped", "failed_steps": []}
        for command in (
            "recover_actions",
            "recover_replacements",
            "dispatch_pending",
            "dispatch_investigations",
        ):
            try:
                call_command(command, limit=limit, stdout=io.StringIO(), stderr=io.StringIO())
            except Exception:
                failures.append(command)
        try:
            worker_heartbeat.apply_async(
                args=[timezone.now().isoformat()],
                expires=settings.OPERATIONS_MAX_AGE_SECONDS,
                retry=False,
            )
        except Exception:
            failures.append("worker_heartbeat")
        record_heartbeat("maintenance", timezone.now(), healthy=not failures)
    return {"status": "degraded" if failures else "ok", "failed_steps": failures}
