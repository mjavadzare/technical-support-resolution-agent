"""Real container acceptance, using only synthetic customer data and no model API."""

import http.client
import json
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

COMPOSE = [
    "docker",
    "compose",
    "--env-file",
    "deploy/production.env",
    "-f",
    "compose.production.yaml",
]
values = dict(line.split("=", 1) for line in Path("deploy/production.env").read_text().splitlines())
report = {"release": values["RELEASE_ID"], "model_requests": 0, "checks": []}


def compose(*arguments):
    result = subprocess.run(  # noqa: S603  # fixed docker compose CLI invocation
        [*COMPOSE, *arguments], capture_output=True, text=True, check=False
    )
    if result.returncode:
        # Do not echo command/output: provisioning and database commands can contain secrets.
        raise RuntimeError("Container command failed; inspect private service state.")
    return result.stdout.strip()


def command(*arguments):
    return compose("exec", "-T", "web", "python", "manage.py", *arguments)


def check(condition, name):
    if not condition:
        raise AssertionError(name)
    report["checks"].append(name)
    print("Passed:", name, flush=True)


def wait(predicate, seconds=45):
    deadline = time.monotonic() + seconds
    while True:
        try:
            if predicate():
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            # A stopped/restarting proxy may close TLS before it can return a health status.
            pass
        if time.monotonic() >= deadline:
            raise RuntimeError("Acceptance wait timed out.")
        time.sleep(1)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


compose(
    "cp", "proxy:/data/caddy/pki/authorities/local/root.crt", "artifacts/production-local-ca.crt"
)
context = ssl.create_default_context(cafile="artifacts/production-local-ca.crt")
opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=context))


def request(path, *, token=None, data=None, headers=None, method=None, http=False):
    if not path.startswith("/"):
        raise ValueError("Request path must start with '/'.")
    request_headers = dict(headers or {})
    if token:
        request_headers["Authorization"] = "Token " + token
    base = "http://localhost:8080" if http else "https://localhost:8443"
    req = urllib.request.Request(  # noqa: S310  # fixed localhost http/https base
        base + path, data=data, headers=request_headers, method=method
    )
    try:
        response = opener.open(req, timeout=10)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, response.headers, response.read()


check(
    "no issues" in command("check", "--deploy", "--fail-level", "WARNING").lower(),
    "deployment checks",
)
status, headers, _ = request("/", http=True)
check(
    status == 308 and headers["Location"].startswith("https://localhost:8443/"),
    "HTTP redirects to TLS",
)
status, headers, shell = request("/")
check(
    status == 200
    and "no-store" in headers["Cache-Control"]
    and "max-age=3600" in headers["Strict-Transport-Security"],
    "trusted TLS and secure shell headers",
)
assets = re.findall(rb'(?:src|href)="(/static/[^\"]+)"', shell)
check(
    len(assets) == 2
    and all(
        re.search(rb"\.[a-f0-9]{12}\.", asset) and request(asset.decode())[0] == 200
        for asset in assets
    ),
    "manifest assets served by WhiteNoise",
)
language_smoke = json.loads(command("smoke_languages", "--broker", "--isolated-production"))
check(
    language_smoke["model_requests"] == 0
    and language_smoke["execution"] == "worker"
    and {row["language"] for row in language_smoke["languages"]}
    == {"en", "fa", "nl", "de", "ja", "ar"}
    and all(row["verified"] for row in language_smoke["languages"]),
    "all six CSV language profiles verified by the real worker",
)
for language in ("en", "fa", "nl", "de", "ja", "ar"):
    status, localized_headers, localized_shell = request("/", headers={"Accept-Language": language})
    check(
        status == 200
        and localized_headers["Content-Language"] == language
        and f'lang="{language}"'.encode() in localized_shell
        and request(f"/api/samples/{language}/")[0] == 200,
        f"localized shell and sample served over TLS ({language})",
    )
check(
    request("/", headers={"X-Forwarded-Proto": "http", "X-Forwarded-Host": "attacker.invalid"})[0]
    == 200,
    "proxy overwrites untrusted forwarded headers",
)
check(request("/", headers={"Host": "attacker.invalid"})[0] >= 400, "unknown Host rejected")
check(request("/api/operator/me/")[0] == 401, "anonymous operator rejected")
check(request("/api/clinical/v1/me/")[0] == 404, "clinical sandbox unavailable in production")
check(request("/clinical/")[0] == 404, "clinical browser unavailable in production")
check(
    request(
        "/api/clinical/v1/packets/00000000-0000-4000-8000-000000000000/extractions/",
        method="POST",
        data=b"{}",
        headers={"Content-Type": "application/json"},
    )[0]
    == 404,
    "clinical extraction unavailable in production",
)
check(
    request(
        "/api/clinical/v1/packets/00000000-0000-4000-8000-000000000000/export/fhir-r4/",
        method="POST",
        data=b"{}",
        headers={"Content-Type": "application/json"},
    )[0]
    == 404,
    "clinical FHIR R4 export unavailable in production",
)
check(request("/api/clinical/v1/audit/")[0] == 404, "clinical audit unavailable in production")
check(
    request("/api/clinical/v1/governance/")[0] == 404,
    "clinical governance unavailable in production",
)
connection = http.client.HTTPSConnection("localhost", 8443, context=context, timeout=10)
connection.putrequest("POST", "/api/uploads/")
connection.putheader("Content-Length", str(2 * 1024 * 1024 + 1))
connection.endheaders()
response = connection.getresponse()
response.read()
connection.close()
check(response.status == 413, "oversize body rejected before transfer")
check(request("/health/operations/")[0] == 200, "maintenance and real worker healthy")
role = compose(
    "exec",
    "-T",
    "web",
    "python",
    "-c",
    "import os, django; django.setup(); from django.db import connection; assert 'POSTGRES_PASSWORD' not in os.environ; cursor=connection.cursor(); cursor.execute('SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname=current_user'); assert cursor.fetchone() == (False, False, False); print('restricted')",
)
check(role == "restricted", "application database role has no cluster privileges")
compose("stop", "worker")
wait(lambda: request("/health/operations/")[0] == 503, seconds=140)
check(
    request("/health/ready/")[0] == 200,
    "stale worker fails operations while dependencies remain ready",
)
compose("up", "-d", "worker")
wait(lambda: request("/health/operations/")[0] == 200)
check(True, "worker health recovers through a new queue round trip")


def provision(username, organization):
    path = f"/app/artifacts/{username}.json"
    command(
        "operator_access",
        "create",
        "--username",
        username,
        "--organization",
        organization,
        "--create-organization",
        "--credentials-file",
        path,
    )
    return json.loads(
        compose(
            "exec",
            "-T",
            "web",
            "python",
            "-c",
            f"from pathlib import Path; print(Path('{path}').read_text())",
        )
    )["operator_token"]


token = provision("ci-operator", "ci-primary")
other_token = provision("ci-other", "ci-other")
op_status, op_headers, _ = request("/api/operator/me/", token=token)
check(
    op_status == 200
    and bool(op_headers.get("X-Request-ID"))
    and op_headers.get("X-Content-Type-Options") == "nosniff"
    and op_headers.get("Referrer-Policy") == "no-referrer"
    and "no-store" in op_headers.get("Cache-Control", ""),
    "provisioned operator authenticated with security and correlation headers",
)
boundary = "resolve-ci-upload"
csv = "record_id,category,amount\nr-001,books,20.00\nr-002,tools,10.00\n"
body = (
    f'--{boundary}\r\nContent-Disposition: form-data; name="message"\r\n\r\nProduction CI report\r\n--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="report.csv"\r\nContent-Type: text/csv\r\n\r\n{csv}\r\n--{boundary}--\r\n'
).encode()
status, _, result = request(
    "/api/uploads/",
    token=token,
    data=body,
    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
)
check(status == 201, "production upload accepted")
uploaded = json.loads(result)
job_path = f"/api/jobs/{uploaded['job_id']}/"
report_path = job_path + "report/"
wait(lambda: request(report_path, token=token)[0] == 200)
payload = json.loads(request(report_path, token=token)[2])
check(
    payload["content"]["total_amount"] == "30.00" and payload["content"]["row_count"] == 2,
    "real worker generated independently checked report",
)
check(request(job_path, token=other_token)[0] == 404, "cross-organization read rejected")
request("/api/operator/me/?token=ci-log-canary", token=token)
logs = compose("logs", "--no-color", "web", "worker", "maintenance")
check(
    all(
        secret not in logs
        for secret in [
            token,
            other_token,
            "ci-log-canary",
            values["APP_DB_PASSWORD"],
            values["REDIS_PASSWORD"],
        ]
    ),
    "application logs omit credentials and query strings",
)
# An unknown-length POST is rejected before a WSGI parser consumes a streaming body.
connection = http.client.HTTPSConnection("localhost", 8443, context=context, timeout=10)
connection.putrequest("POST", "/api/uploads/")
connection.putheader("Transfer-Encoding", "chunked")
connection.putheader("Authorization", "Token " + token)
connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
connection.endheaders()
connection.send(b"1\r\nx\r\n0\r\n\r\n")
response = connection.getresponse()
response.read()
connection.close()
check(response.status == 411, "unknown-length POST rejected")

recovery = json.loads(
    command(
        "smoke_recovery", "--broker", "--maintenance", "--isolated-production", "--timeout", "60"
    )
)
check(
    recovery["scheduled_recovery"]
    and recovery["verified_resolutions"] == 1
    and recovery["attempts"] == 2
    and recovery["replay_created_attempts"] == 0,
    "scheduled approved retry verified once",
)

# A declared automated fixture exercises the self-test UI's API contract through TLS/real worker.
# It must never be reported as a human participant result.
pilot_file = "/app/artifacts/ci-self-pilot.json"
command("prepare_self_pilot", "--automated-fixture", "--credentials-file", pilot_file)
pilot_access = json.loads(
    compose(
        "exec",
        "-T",
        "web",
        "python",
        "-c",
        f"from pathlib import Path; print(Path('{pilot_file}').read_text())",
    )
)
pilot_token = pilot_access["operator_token"]
pilot_case = f"/api/operator/tickets/{pilot_access['ticket_id']}/"
pilot_path = f"/api/operator/pilots/{pilot_access['session_id']}/"
current = json.loads(request(pilot_case, token=pilot_token)[2])
fields = {
    "request_id": str(uuid.uuid4()),
    "expected_job_id": current["job"]["job_id"],
    "expected_ticket_version": current["ticket"]["version"],
    "expected_job_version": current["job"]["version"],
}
parts = [
    f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
    for key, value in fields.items()
]
parts.append(
    f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="corrected.csv"\r\nContent-Type: text/csv\r\n\r\nrecord_id,category,amount\nr-001,books,12.50\nr-002,books,7.50\nr-003,tools,10.00\n\r\n--{boundary}--\r\n'
)
corrected_body = "".join(parts).encode()
replacement_path = f"/api/tickets/{pilot_access['ticket_id']}/replacements/"


def correct_upload():
    return request(
        replacement_path,
        token=pilot_token,
        data=corrected_body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )


check(correct_upload()[0] == 201, "corrected upload accepted through trusted TLS")
wait(lambda: json.loads(request(pilot_case, token=pilot_token)[2])["ticket"]["state"] == "resolved")
current = json.loads(request(pilot_case, token=pilot_token)[2])
check(
    current["verification"]["passed"]
    and len(current["replacements"]) == 1
    and current["replacements"][0]["previous_job_id"] == fields["expected_job_id"]
    and current["job"]["job_id"] != fields["expected_job_id"],
    "worker verifies corrected report and preserves previous input lineage",
)
replayed = correct_upload()
check(
    replayed[0] == 200 and json.loads(replayed[2])["job_id"] == current["job"]["job_id"],
    "corrected upload response replay reuses one job",
)
check(
    request(pilot_path, token=token)[0] == 404, "self-test feedback private to declared participant"
)
review = {
    "request_id": str(uuid.uuid4()),
    "expected_ticket_version": current["ticket"]["version"],
    "expected_job_version": current["job"]["version"],
    "run_id": None,
    "verdict": "correct",
    "disposition": "keep",
    "summary": "Automated acceptance checked the three-row report.",
    "reason": "Fixture values sum to 30.00; this is not participant feedback.",
}
check(
    request(
        pilot_case + "feedback/",
        token=pilot_token,
        data=json.dumps(review).encode(),
        headers={"Content-Type": "application/json"},
    )[0]
    == 201,
    "current-input operator review accepted",
)
current = json.loads(request(pilot_case, token=pilot_token)[2])
feedback = {
    "request_id": str(uuid.uuid4()),
    "expected_job_id": current["job"]["job_id"],
    "expected_ticket_version": current["ticket"]["version"],
    "expected_job_version": current["job"]["version"],
    "outcome": "completed",
    "clarity_rating": 3,
    "notes": "Automated API contract exercise; not a usability rating.",
}
status, _, result = request(
    pilot_path,
    token=pilot_token,
    data=json.dumps(feedback).encode(),
    headers={"Content-Type": "application/json"},
)
automated_result = json.loads(result)
check(
    status == 201
    and automated_result["collection_method"] == "automated_acceptance"
    and automated_result["measurements"]["model_calls"] == 0,
    "automated self-test exercise labeled separately with zero model calls",
)
summary_file = "/app/artifacts/ci-self-pilot-summary.json"
command("export_self_pilot", pilot_access["session_id"], "--output", summary_file)
summary = json.loads(
    compose(
        "exec",
        "-T",
        "web",
        "python",
        "-c",
        f"from pathlib import Path; print(Path('{summary_file}').read_text())",
    )
)
check(
    not summary["participant_evidence"]
    and "feedback_notes" not in summary
    and "operator_token" not in summary
    and not summary["external_user_pilot"],
    "shareable summary excludes private notes and claims no participant evidence",
)
command("operator_access", "revoke", "--username", "ci-other")
check(request("/api/operator/me/", token=other_token)[0] == 401, "revoked token rejected")

# Stop writers, preserve web for trusted administration, and compare the complete persistent state.
compose("stop", "maintenance", "worker", "proxy")
before = json.loads(command("database_snapshot"))
backup = compose("run", "--rm", "backup")
directory = re.search(r"Backup ready: (/backups/backup-[a-zA-Z0-9]+)", backup).group(1)
compose(
    "run",
    "--rm",
    "-e",
    f"BACKUP_DIRECTORY={directory}",
    "-e",
    "RESTORE_DATABASE=restore_ci_candidate",
    "restore",
)
restored = json.loads(
    compose(
        "exec",
        "-T",
        "web",
        "sh",
        "-c",
        'DATABASE_URL="${DATABASE_URL%/*}/restore_ci_candidate" python manage.py database_snapshot',
    )
)
check(before == restored, "fresh-database restore preserves business/auth state digest and counts")
# Independently check the known report after restore through the real ORM verifier.
proof = compose(
    "exec",
    "-T",
    "web",
    "sh",
    "-c",
    'DATABASE_URL="${DATABASE_URL%/*}/restore_ci_candidate" python -c \'import django; django.setup(); from support.models import Ticket, ServiceHeartbeat; from support.processing import verify_report; assert not ServiceHeartbeat.objects.exists(); ticket=Ticket.objects.get(message="Production CI report"); proof=verify_report(ticket); assert proof.passed; assert proof.artifact.payload["content"]["total_amount"] == "30.00"; print("verified")\'',
)
check(proof == "verified", "restored report verified without stale health rows")
check(before["counts"]["support.ModelCall"] == 0, "zero persisted model calls")
# The guarded restore refuses an active database name before making any change.
refused = subprocess.run(  # noqa: S603  # fixed docker compose restore check
    [
        *COMPOSE,
        "run",
        "--rm",
        "-e",
        f"BACKUP_DIRECTORY={directory}",
        "-e",
        "RESTORE_DATABASE=resolve_ci_candidate",
        "restore",
    ],
    capture_output=True,
    text=True,
)
check(refused.returncode != 0, "restore refuses active database target")
compose(
    "run",
    "--rm",
    "--entrypoint",
    "sh",
    "backup",
    "-c",
    'printf x >> "$1/database.dump"',
    "sh",
    directory,
)
corrupt = subprocess.run(  # noqa: S603  # fixed docker compose corruption check
    [
        *COMPOSE,
        "run",
        "--rm",
        "-e",
        f"BACKUP_DIRECTORY={directory}",
        "-e",
        "RESTORE_DATABASE=restore_ci_corrupt",
        "restore",
    ],
    capture_output=True,
    text=True,
)
check(corrupt.returncode != 0, "checksum mismatch rejects corrupted dump")
compose("up", "-d", "worker", "maintenance", "proxy")
wait(lambda: request("/health/operations/")[0] == 200)
check(
    request(report_path, token=token)[0] == 200,
    "original candidate remains usable after restore drill",
)
Path("artifacts/production-smoke.json").write_text(json.dumps(report, indent=2) + "\n")
print(
    json.dumps(
        {
            "production_checks": len(report["checks"]),
            "model_requests": 0,
            "backup_restore": "passed",
        }
    )
)
