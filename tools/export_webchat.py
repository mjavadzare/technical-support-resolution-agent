"""Export a committed, partial source snapshot for manual web-chat attachment."""

import fnmatch
import hashlib
import io
import json
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OMITTED_PREFIXES = ("evaluation/datasets/v1/", "evaluation/reports/")
BLOCKED_PARTS = {".git", ".venv", "node_modules", "artifacts", "uploads", "logs"}
BLOCKED_NAMES = (
    "*.sqlite3*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    ".demo-credentials.json",
    "production.env",
)


def git(*args: str) -> bytes:
    git_bin = shutil.which("git") or "git"
    return subprocess.check_output([git_bin, "-C", str(ROOT), *args])  # noqa: S603  # fixed args


def export() -> Path:
    if git("status", "--porcelain=v1").strip():
        raise SystemExit("Commit intended changes first; this export reads only clean HEAD.")
    revision = git("rev-parse", "HEAD").decode("ascii").strip()
    files: dict[str, bytes] = {}
    omitted = []
    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", revision))) as archive:
        for member in archive.getmembers():
            if member.isdir():
                continue
            path = Path(member.name)
            if (
                not member.isfile()
                or path.is_absolute()
                or ".." in path.parts
                or BLOCKED_PARTS.intersection(path.parts)
                or (path.name.startswith(".env") and path.name != ".env.example")
                or any(fnmatch.fnmatch(path.name.lower(), name) for name in BLOCKED_NAMES)
            ):
                raise SystemExit(f"Export refused: unexpected or local-runtime path {member.name}")
            if member.name.startswith(OMITTED_PREFIXES):
                omitted.append({"path": member.name, "reason": "support holdout boundary"})
                continue
            stream = archive.extractfile(member)
            if stream is None:
                raise SystemExit(f"Export refused: unreadable archive member {member.name}")
            files[member.name] = stream.read()

    manifest = {
        "source_commit": revision,
        "kind": "partial committed source snapshot; not a runnable replacement clone",
        "files": [
            {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in sorted(files.items())
        ],
        "omitted": omitted,
        "tests_executed_by_exporter": False,
    }
    context = (
        f"Resolve web-chat handoff\nSource commit: {revision}\n\n"
        "This is a partial committed snapshot. Support evaluation inputs/generators and\n"
        "historical support reports are omitted to protect the support holdout boundary.\n"
        "Do not reconstruct them or infer deletions. No local execution is granted.\n"
        "Return reviewable patches against the source commit, not claimed local edits.\n\n"
    )
    for name in ("GEMINI.md", "docs/agent-handoff.md", "docs/gemini-webchat.md"):
        context += f"===== BEGIN {name} =====\n"
        context += files[name].decode("utf-8")
        context += f"\n===== END {name} =====\n\n"

    output = ROOT / "artifacts" / f"gemini-webchat-{revision[:12]}"
    output.mkdir(parents=True, exist_ok=False)
    source = output / "source"
    source.mkdir()
    for name, data in files.items():
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (source / "WEBCHAT-MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output / "00-START-HERE.txt").write_bytes(files["docs/gemini-webchat-prompt-fa.txt"])
    (output / "01-CONTEXT.txt").write_bytes(context.encode("utf-8"))
    with zipfile.ZipFile(output / "source.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(output).as_posix())
    print(f"Created {output}: {len(files)} source files; {len(omitted)} intentionally omitted.")
    print("Extract source.zip before folder import. Nothing was uploaded; no app tests ran.")
    return output


if __name__ == "__main__":
    export()
