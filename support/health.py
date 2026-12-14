from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from redis import Redis


@never_cache
@require_GET
def live(request):
    return JsonResponse({"status": "ok"})


@never_cache
@require_GET
def ready(request):
    dependencies = {}
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        dependencies["database"] = "ok"
    except Exception:
        dependencies["database"] = "unavailable"
    if settings.CELERY_TASK_ALWAYS_EAGER:
        dependencies["broker"] = "inline-mode"
    else:
        try:
            with Redis.from_url(
                settings.CELERY_BROKER_URL, socket_connect_timeout=1, socket_timeout=1
            ) as broker:
                broker.ping()
            dependencies["broker"] = "ok"
        except Exception:
            dependencies["broker"] = "unavailable"
    healthy = "unavailable" not in dependencies.values()
    return JsonResponse(
        {"status": "ok" if healthy else "unavailable", "dependencies": dependencies},
        status=200 if healthy else 503,
    )


@never_cache
@require_GET
def operations(request):
    from support.operations import services_healthy

    healthy = False
    try:
        healthy = ready(request).status_code == 200 and services_healthy()
    except Exception:
        pass
    # Public probe reveals no tenant counts, identifiers, release IDs or exception strings.
    return JsonResponse(
        {"status": "ok" if healthy else "unavailable"}, status=200 if healthy else 503
    )
