"""Generate private, disposable CI configuration without logging credentials."""

import os
import re
import secrets
from pathlib import Path

revision = os.environ["GITHUB_SHA"]
if not re.fullmatch(r"[a-f0-9]{40}", revision):
    raise SystemExit("A full release SHA is required.")
values = {
    "RELEASE_ID": revision,
    "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
    "POSTGRES_PASSWORD": secrets.token_hex(24),
    "APP_DB_PASSWORD": secrets.token_hex(24),
    "REDIS_PASSWORD": secrets.token_hex(24),
    "APP_DB_NAME": "resolve_ci_candidate",
    "OPERATIONS_MAX_AGE_SECONDS": "20",
}
path = Path("deploy/production.env")
with path.open("x", encoding="utf-8") as output:
    path.chmod(0o600)
    output.write("".join(f"{key}={value}\n" for key, value in values.items()))
Path("artifacts/backups").mkdir(parents=True, exist_ok=True)
print("Disposable production candidate configured; model access disabled.")
