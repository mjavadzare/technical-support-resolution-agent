import os
import sys
from datetime import timedelta
from pathlib import Path

import django

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "support_agent.production_settings")
try:
    django.setup()
    from django.conf import settings
    from django.utils import timezone

    from support.models import ServiceHeartbeat

    now = timezone.now()
    healthy = ServiceHeartbeat.objects.filter(
        name=sys.argv[1],
        healthy=True,
        release_id=settings.RELEASE_ID,
        observed_at__gte=now - timedelta(seconds=settings.OPERATIONS_MAX_AGE_SECONDS),
        observed_at__lte=now,
    ).exists()
except Exception:
    print("Service health unavailable; check database and release configuration.")
    sys.exit(1)
sys.exit(0 if healthy else 1)
