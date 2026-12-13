"""An explicit, separate database for reproducible simulator evaluation."""

from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403
from .settings import BASE_DIR, DATABASES, env

evaluation_database = env.db_url(
    "EVALUATION_DATABASE_URL", default=f"sqlite:///{BASE_DIR / '.evaluation.sqlite3'}"
)
application_database = DATABASES["default"]
same_engine = evaluation_database["ENGINE"] == application_database["ENGINE"]
same_name = str(evaluation_database["NAME"]) == str(application_database["NAME"])
if same_engine and evaluation_database["ENGINE"].endswith("sqlite3"):
    same_name = (
        Path(evaluation_database["NAME"]).resolve() == Path(application_database["NAME"]).resolve()
    )
if same_engine and same_name:
    raise ImproperlyConfigured("Evaluation must use a different database from the application.")
DATABASES = {"default": evaluation_database}
EVALUATION_MODE = True
CELERY_TASK_ALWAYS_EAGER = True
SIMULATOR_ENABLED = True
