"""Explicit local-only synthetic browser profile; never a production configuration."""

import secrets

from .showcase_settings import *  # noqa: F403
from .showcase_settings import BASE_DIR

CLINICAL_SANDBOX_ENABLED = True
CLINICAL_BROWSER_ISOLATED = True
SECRET_KEY = secrets.token_urlsafe(48)
SIMULATOR_ENABLED = False
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "artifacts" / "clinical-browser.sqlite3",
        "OPTIONS": {"timeout": 20},
    }
}
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]
ROOT_URLCONF = "clinical.browser_urls"
MIDDLEWARE = ["clinical.browser.LoopbackOnlyMiddleware", *MIDDLEWARE]  # noqa: F405
TEMPLATES[0]["OPTIONS"]["loaders"] = [  # noqa: F405
    "django.template.loaders.filesystem.Loader",
    "django.template.loaders.app_directories.Loader",
]
TEMPLATES[0]["APP_DIRS"] = False  # noqa: F405
