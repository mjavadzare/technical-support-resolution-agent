import os
import sys
from datetime import timedelta

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "support_agent.production_settings")
django.setup()

from django.conf import settings  # noqa: E402
from django.utils import timezone  # noqa: E402

from support.models import ServiceHeartbeat  # noqa: E402

now = timezone.now()
healthy = ServiceHeartbeat.objects.filter(
    name=sys.argv[1],
    healthy=True,
    release_id=settings.RELEASE_ID,
    observed_at__gte=now - timedelta(seconds=settings.OPERATIONS_MAX_AGE_SECONDS),
    observed_at__lte=now,
).exists()
sys.exit(0 if healthy else 1)
