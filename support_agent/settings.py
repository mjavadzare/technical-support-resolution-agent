import os
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env()
if os.environ.get("DJANGO_SETTINGS_MODULE") not in {
    "support_agent.production_settings",
    "support_agent.build_settings",
    "support_agent.showcase_settings",
    "support_agent.clinical_demo_settings",
    "support_agent.clinical_browser_settings",
}:
    environ.Env.read_env(BASE_DIR / ".env", overwrite=False)
DEBUG = env.bool("DJANGO_DEBUG", default=True)
SECRET_KEY = env("DJANGO_SECRET_KEY", default="development-only-not-for-deployment")
if not DEBUG and SECRET_KEY in {
    "development-only-not-for-deployment",
    "replace-with-a-random-local-development-key",
}:
    raise ImproperlyConfigured("Set a unique DJANGO_SECRET_KEY when DEBUG is disabled.")
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "support.apps.SupportConfig",
    "clinical.apps.ClinicalConfig",
]
CLINICAL_SANDBOX_ENABLED = False
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "support.i18n.ProductLocaleMiddleware",
]
ROOT_URLCONF = "support_agent.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    }
]
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
WSGI_APPLICATION = "support_agent.wsgi.application"
DATABASES = {"default": env.db(default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en-us"
API_THROTTLE_ANON_RATE = env("API_THROTTLE_ANON_RATE", default="")
API_THROTTLE_USER_RATE = env("API_THROTTLE_USER_RATE", default="")
API_NUM_PROXIES = env.int("API_NUM_PROXIES", default=0)
REQUEST_MAX_BYTES = env.int("REQUEST_MAX_BYTES", default=2 * 1024 * 1024)
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.TokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_THROTTLE_CLASSES": [
        "support.throttling.DynamicAnonRateThrottle",
        "support.throttling.DynamicUserRateThrottle",
    ],
    "NUM_PROXIES": API_NUM_PROXIES,
    "EXCEPTION_HANDLER": "support.errors.api_exception_handler",
}
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://localhost:6379/0")
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=False)
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BROKER_CONNECTION_TIMEOUT = 2
CELERY_BROKER_TRANSPORT_OPTIONS = {"socket_connect_timeout": 2, "socket_timeout": 2}
SIMULATOR_ENABLED = env.bool("SIMULATOR_ENABLED", default=False)
EVALUATION_MODE = False
CSV_MAX_BYTES = env.int("CSV_MAX_BYTES", default=1_048_576)
CSV_MAX_ROWS = env.int("CSV_MAX_ROWS", default=10_000)
DATA_UPLOAD_MAX_MEMORY_SIZE = CSV_MAX_BYTES + 65_536
FILE_UPLOAD_MAX_MEMORY_SIZE = CSV_MAX_BYTES
QUEUE_DELAY_SECONDS = env.int("QUEUE_DELAY_SECONDS", default=120)
WORKER_OBSERVATION_SECONDS = env.int("WORKER_OBSERVATION_SECONDS", default=30)
RETRY_LIMIT = env.int("RETRY_LIMIT", default=1)
ACTION_LIFETIME_SECONDS = env.int("ACTION_LIFETIME_SECONDS", default=300)
APPROVAL_LIFETIME_SECONDS = env.int("APPROVAL_LIFETIME_SECONDS", default=300)
ACTION_EXECUTION_SECONDS = env.int("ACTION_EXECUTION_SECONDS", default=120)
ACTION_REDISPATCH_SECONDS = env.int("ACTION_REDISPATCH_SECONDS", default=5)
REPLACEMENT_PROCESSING_SECONDS = env.int("REPLACEMENT_PROCESSING_SECONDS", default=120)
RELEASE_ID = env("RELEASE_ID", default="development")
OPERATIONS_MAX_AGE_SECONDS = env.int("OPERATIONS_MAX_AGE_SECONDS", default=120)
OPENAI_API_KEY = env("OPENAI_API_KEY", default="")
OPENAI_MODEL = env("OPENAI_MODEL", default="")
INVESTIGATION_CONTEXT_PROFILE = env("INVESTIGATION_CONTEXT_PROFILE", default="legacy-json-v1")
if INVESTIGATION_CONTEXT_PROFILE not in {"legacy-json-v1", "compact-json-v1"}:
    raise ImproperlyConfigured("Unknown INVESTIGATION_CONTEXT_PROFILE.")
INVESTIGATION_BUDGET = {
    "max_tool_calls": 8,
    "max_model_calls": 10,
    "max_total_tokens": 30_000,
    "max_output_tokens": 1500,
    "max_context_bytes": 60_000,
    "wall_seconds": 90,
    "request_timeout_seconds": 20,
}
