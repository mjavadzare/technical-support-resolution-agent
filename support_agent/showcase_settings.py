"""CLI-only, disposable reviewer demonstration. Never a server/runtime configuration."""

import os

# This profile is deliberately independent of application credentials, .env and services.
os.environ.update(
    {
        "DJANGO_DEBUG": "true",
        "DJANGO_SECRET_KEY": "isolated-in-memory-showcase-not-a-server",
        "DJANGO_ALLOWED_HOSTS": "testserver",
        "DATABASE_URL": "sqlite:///:memory:",
        "CELERY_BROKER_URL": "memory://",
        "CELERY_TASK_ALWAYS_EAGER": "true",
        "SIMULATOR_ENABLED": "true",
        "OPENAI_API_KEY": "",
        "OPENAI_MODEL": "",
        "INVESTIGATION_CONTEXT_PROFILE": "legacy-json-v1",
        "RELEASE_ID": "development",
        "CSV_MAX_BYTES": "1048576",
        "CSV_MAX_ROWS": "10000",
        "RETRY_LIMIT": "1",
        "ACTION_LIFETIME_SECONDS": "300",
        "APPROVAL_LIFETIME_SECONDS": "300",
        "ACTION_EXECUTION_SECONDS": "120",
        "ACTION_REDISPATCH_SECONDS": "5",
        "REPLACEMENT_PROCESSING_SECONDS": "120",
    }
)

from .settings import *  # noqa: E402,F403

SHOWCASE_ISOLATED = True
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"discard_expected_http_errors": {"class": "logging.NullHandler"}},
    "loggers": {
        "django.request": {"handlers": ["discard_expected_http_errors"], "propagate": False}
    },
}
