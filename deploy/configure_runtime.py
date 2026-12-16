"""Create a fresh local candidate configuration from a clean committed checkout."""

import re
import secrets
import shutil
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parent.parent
git_bin = shutil.which("git") or "git"
status = subprocess.check_output(  # noqa: S603  # resolved git binary, fixed args
    [git_bin, "status", "--porcelain"], cwd=root, text=True
)
if status.strip():
    raise SystemExit(
        "Commit or set aside checkout changes before creating a release configuration."
    )
revision = subprocess.check_output(  # noqa: S603  # resolved git binary, fixed args
    [git_bin, "rev-parse", "HEAD"], cwd=root, text=True
).strip()
if not re.fullmatch(r"[a-f0-9]{40}", revision):
    raise SystemExit("A full Git revision is required.")
values = {
    "RELEASE_ID": revision,
    "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
    "POSTGRES_PASSWORD": secrets.token_hex(24),
    "APP_DB_PASSWORD": secrets.token_hex(24),
    "REDIS_PASSWORD": secrets.token_hex(24),
    "APP_DB_NAME": "support_agent",
}
path = root / "deploy/production.env"
with path.open("x", encoding="utf-8") as output:
    path.chmod(0o600)
    output.write("".join(f"{key}={value}\n" for key, value in values.items()))
(root / "artifacts/backups").mkdir(parents=True, exist_ok=True)
print("Private local runtime configuration created. No model access configured.")
