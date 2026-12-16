"""Fail-closed runtime for the Docker candidate. TLS terminates at the private socket proxy."""

import re

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403
from .settings import (
    ALLOWED_HOSTS,
    CELERY_BROKER_URL,
    CELERY_TASK_ALWAYS_EAGER,
    DATABASES,
    DEBUG,
    MIDDLEWARE,
    OPERATIONS_MAX_AGE_SECONDS,
    REST_FRAMEWORK,
    SECRET_KEY,
    SIMULATOR_ENABLED,
    env,
)

RELEASE_ID = env("RELEASE_ID", default="")
API_THROTTLE_ANON_RATE = env("API_THROTTLE_ANON_RATE", default="60/minute")
API_THROTTLE_USER_RATE = env("API_THROTTLE_USER_RATE", default="300/minute")
API_NUM_PROXIES = env.int("API_NUM_PROXIES", default=1)
_THROTTLE_RATE_RE = re.compile(r"^[1-9][0-9]*/(s|sec|second|m|min|minute|h|hour|d|day)$")
if (
    DEBUG
    or len(SECRET_KEY) < 50
    or len(set(SECRET_KEY)) < 5
    or SECRET_KEY.startswith("django-insecure-")
    or not ALLOWED_HOSTS
    or any("*" in host for host in ALLOWED_HOSTS)
    or DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql"
    or CELERY_TASK_ALWAYS_EAGER
    or SIMULATOR_ENABLED
    or not 20 <= OPERATIONS_MAX_AGE_SECONDS <= 600
    or not CELERY_BROKER_URL.startswith(("redis://", "rediss://"))
    or not re.fullmatch(r"[a-f0-9]{40}", RELEASE_ID)
    or not _THROTTLE_RATE_RE.fullmatch(API_THROTTLE_ANON_RATE)
    or not _THROTTLE_RATE_RE.fullmatch(API_THROTTLE_USER_RATE)
    or API_NUM_PROXIES < 0
):
    raise ImproperlyConfigured(
        "Production requires explicit secure settings; see deployment guide."
    )

REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    "NUM_PROXIES": API_NUM_PROXIES,
}
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": env("CACHE_URL", default=CELERY_BROKER_URL),
        "KEY_PREFIX": "resolve-cache",
        "OPTIONS": {
            "socket_connect_timeout": 2,
            "socket_timeout": 2,
        },
    }
}

MIDDLEWARE = [
    MIDDLEWARE[0],
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "support.runtime.RequestBoundaryMiddleware",
    *MIDDLEWARE[1:],
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
STORAGES = {"staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"}}
WHITENOISE_KEEP_ONLY_HASHED_FILES = True
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^health/(live|ready|operations)/$"]
# Only Gunicorn interprets forwarded proto, over the private Unix socket.
SECURE_PROXY_SSL_HEADER = None
SECURE_HSTS_SECONDS = 3600
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
# No domain has been selected; do not make a subdomain/preload commitment.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
X_FRAME_OPTIONS = "DENY"
REQUEST_MAX_BYTES = 2 * 1024 * 1024
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"safe": {"()": "support.runtime.SafeJSONFormatter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "safe"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        name: {"handlers": ["console"], "level": "INFO", "propagate": False}
        for name in ("django", "celery", "celery.task", "gunicorn.error", "multiprocessing")
    },
}
CELERY_WORKER_HIJACK_ROOT_LOGGER = False
