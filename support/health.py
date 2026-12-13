from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET
from redis import Redis


@require_GET
def live(request):
    return JsonResponse({"status": "ok"})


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
