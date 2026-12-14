"""CLI-only synthetic C1 profile. No application DB, .env, network or real patient records."""

from .showcase_settings import *  # noqa: F403

CLINICAL_SANDBOX_ENABLED = True
CLINICAL_DEMO_ISOLATED = True
SIMULATOR_ENABLED = False
