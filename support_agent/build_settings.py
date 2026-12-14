"""Static asset collection only. Never use as a runtime configuration."""

import os

os.environ["DJANGO_DEBUG"] = "true"

from .settings import *  # noqa: E402,F403

DEBUG = False
STORAGES = {"staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"}}
WHITENOISE_KEEP_ONLY_HASHED_FILES = True
