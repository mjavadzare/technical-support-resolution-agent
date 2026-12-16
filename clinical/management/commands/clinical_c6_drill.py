"""Disposable C6 operational recovery, access-lifecycle and FHIR reconciliation drill."""

import io
import json
import secrets
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from rest_framework.test import APIClient

from clinical.contracts import strict_json
from clinical.fhir_r4 import FhirSandboxClient, validate_fhir_r4_bundle
from clinical.fixtures import traceable_example
from clinical.management.commands.clinical_demo import require_isolated_profile
from clinical.models import (
    ClinicalAuditEvent,
    ClinicalCredentialEvent,
    ClinicalOrganization,
    FhirExportDispatch,
    PacketExport,
    ReferralPacket,
)
from clinical.operations import (
    create_clinical_principal,
    create_fhir_dispatch,
    execute_fhir_dispatch,
    reconcile_fhir_dispatch,
    revoke_clinical_principal,
    rotate_clinical_token,
    verify_clinical_audit_chain,
)
from support.management.commands.showcase import source_identity
from support.models import ModelCall

ROOT = "/api/clinical/v1/"


def _client_for_token(token_key, language="fa"):
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION="Token " + token_key,
        HTTP_ACCEPT_LANGUAGE=language,
    )
    return client


def run_c6_operational_drill():
    checks = []

    def check(name, condition):
        if not condition:
            raise CommandError("C6 operational drill failed: " + name)
        checks.append(name)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)
        org = ClinicalOrganization.objects.create(name="Fictional C6 Operations Clinic")
        other_org = ClinicalOrganization.objects.create(name="Other Fictional C6 Clinic")

        coord_file = tmp / "coord.json"
        clin_file = tmp / "clin.json"
        clin_rotated_file = tmp / "clin-rotated.json"
        foreign_file = tmp / "foreign.json"

        _, coord_prefix = create_clinical_principal(
            username="c6-coord-" + uuid4().hex[:8],
            organization=org,
            role="coordinator",
            credentials_file=coord_file,
        )
        clin_user, clin_prefix_1 = create_clinical_principal(
            username="c6-clin-" + uuid4().hex[:8],
            organization=org,
            role="clinician",
            credentials_file=clin_file,
        )
        create_clinical_principal(
            username="c6-foreign-" + uuid4().hex[:8],
            organization=other_org,
            role="clinician",
            credentials_file=foreign_file,
        )
        coord_token = json.loads(coord_file.read_text("utf-8"))["clinical_token"]
        clin_token_1 = json.loads(clin_file.read_text("utf-8"))["clinical_token"]
        foreign_token = json.loads(foreign_file.read_text("utf-8"))["clinical_token"]
        check("distinct credential prefixes recorded", coord_prefix != clin_prefix_1)

        coord_client = _client_for_token(coord_token, "fa")
        clin_client = _client_for_token(clin_token_1, "fa")
        foreign_client = _client_for_token(foreign_token, "fa")

        # 1. Import Persian traceable packet and complete separate dual-role reviews.
        packet, evidence = traceable_example("fa")
        created = coord_client.post(
            ROOT + "workflows/",
            {"request_id": str(uuid4()), "packet": packet, "evidence": evidence},
            format="json",
        )
        check("persian traceable packet imported", created.status_code == 201)
        data = created.data

        def ctx(d, include_comment=True):
            body = {
                "request_id": str(uuid4()),
                "expected_version": d["version"],
                "input_sha256": d["input_sha256"],
                "assessment_sha256": d["assessment"]["assessment_sha256"],
            }
            if include_comment:
                body["comment"] = "Synthetic C6 operational drill review comment."
            return body

        reviewed = coord_client.post(
            ROOT + f"packets/{data['packet_id']}/source-review/", ctx(data), format="json"
        )
        check("coordinator source review recorded", reviewed.status_code == 201)
        completed = clin_client.post(
            ROOT + f"packets/{data['packet_id']}/complete/", ctx(reviewed.data), format="json"
        )
        check("clinician packet completion recorded", completed.status_code == 201)
        approved = completed.data

        # 2. Export C2 artifact (issuing signed download cookie) and FHIR R4 bundle.
        export_ctx = ctx(approved, include_comment=False)
        c2_export = clin_client.post(
            ROOT + f"packets/{approved['packet_id']}/export/", export_ctx, format="json"
        )
        check("c2 export issued signed download cookie", c2_export.status_code == 201)
        download_url = c2_export.data["download_url"]
        download_ok = clin_client.get(download_url)
        check("download works before token rotation", download_ok.status_code == 200)

        fhir_export = clin_client.post(
            ROOT + f"packets/{approved['packet_id']}/export/fhir-r4/", export_ctx, format="json"
        )
        check("fhir r4 export reuses immutable export cleanly", fhir_export.status_code == 200)
        validate_fhir_r4_bundle(fhir_export.data["bundle"])
        check("single immutable PacketExport row", PacketExport.objects.count() == 1)

        # 3. Durable FHIR dispatch + post-commit timeout -> crash-safe reconciliation.
        target_url = "http://127.0.0.1:8080/fhir"
        dispatch, created_flag = create_fhir_dispatch(
            clin_user,
            approved["packet_id"],
            request_id=export_ctx["request_id"],
            expected_version=export_ctx["expected_version"],
            input_sha256=export_ctx["input_sha256"],
            assessment_sha256=export_ctx["assessment_sha256"],
            target_base_url=target_url,
        )
        check("durable fhir dispatch created", created_flag and dispatch.state == "pending")

        stored = {}
        post_calls = 0
        get_calls = 0
        sandbox_secret = secrets.token_urlsafe(24)

        def handler(request):
            nonlocal post_calls, get_calls
            if request.method == "POST" and request.url.path == "/fhir/Bundle":
                post_calls += 1
                body = strict_json(request.content)
                ident = body["identifier"]["value"]
                stored[ident] = {
                    "resourceType": "Bundle",
                    "id": "drill-srv-1",
                    "identifier": body["identifier"],
                }
                if post_calls == 1:
                    raise httpx.ReadTimeout("simulated post-commit timeout")
                return httpx.Response(201, json=stored[ident])
            if request.method == "GET" and request.url.path == "/fhir/Bundle":
                get_calls += 1
                value = request.url.params.get("identifier", "").split("|", 1)[-1]
                entries = [{"resource": stored[value]}] if value in stored else []
                return httpx.Response(
                    200, json={"resourceType": "Bundle", "type": "searchset", "entry": entries}
                )
            return httpx.Response(404)

        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            sandbox = FhirSandboxClient(target_url, client=http_client, auth_token=sandbox_secret)
            after_timeout = execute_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
            check(
                "timeout persisted as unknown_outcome",
                after_timeout.state == FhirExportDispatch.State.UNKNOWN_OUTCOME
                and after_timeout.attempts == 1,
            )
            reconciled = reconcile_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
            check(
                "reconciliation resolved existing bundle without duplicate POST",
                reconciled.state == FhirExportDispatch.State.RECONCILED_EXISTING
                and reconciled.server_bundle_id == "drill-srv-1"
                and post_calls == 1
                and get_calls == 1,
            )
            repeated = execute_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
            check(
                "terminal dispatch repeat makes zero extra HTTP calls",
                repeated.state == FhirExportDispatch.State.RECONCILED_EXISTING
                and post_calls == 1
                and get_calls == 1,
            )

        # 4. Token rotation invalidates old API token AND old export download cookie.
        _, clin_prefix_2 = rotate_clinical_token(
            username=clin_user.username, credentials_file=clin_rotated_file
        )
        clin_token_2 = json.loads(clin_rotated_file.read_text("utf-8"))["clinical_token"]
        check("rotated token differs from old token", clin_token_2 != clin_token_1)
        check("rotated token prefix differs", clin_prefix_2 != clin_prefix_1)

        check(
            "old API token rejected after rotation",
            clin_client.get(ROOT + "me/").status_code == 401,
        )
        check(
            "old export download cookie rejected after token rotation",
            clin_client.get(download_url).status_code == 401,
        )
        rotated_client = _client_for_token(clin_token_2, "fa")
        check(
            "new API token succeeds after rotation",
            rotated_client.get(ROOT + "me/").status_code == 200,
        )

        # 5. Scoped audit API returns only same-organization redacted hash-chained events.
        own_audit = rotated_client.get(ROOT + "audit/")
        foreign_audit = foreign_client.get(ROOT + "audit/")
        check(
            "audit endpoint scoped by organization",
            own_audit.status_code == 200
            and foreign_audit.status_code == 200
            and own_audit.data["total"] >= 6
            and foreign_audit.data["total"] == 1,
        )
        chain_report = verify_clinical_audit_chain()
        check(
            "per-organization SHA-256 audit hash chain verified",
            chain_report["verified"]
            and chain_report["organizations_checked"] == 2
            and chain_report["events_checked"] >= 7,
        )

        # 6. Revocation blocks API access while preserving immutable business & audit history.
        revoke_clinical_principal(username=clin_user.username)
        check(
            "revoked principal rejected on API",
            rotated_client.get(ROOT + "me/").status_code == 401,
        )
        check(
            "immutable packet, export and dispatch preserved after revocation",
            ReferralPacket.objects.count() == 1
            and PacketExport.objects.count() == 1
            and FhirExportDispatch.objects.count() == 1,
        )

        # 7. Verify zero secrets or narrative document text leaked into audit/credential tables.
        serialized_audit = json.dumps(
            list(ClinicalAuditEvent.objects.values("event_type", "metadata")), ensure_ascii=False
        )
        serialized_creds = json.dumps(
            list(ClinicalCredentialEvent.objects.values("operation", "token_sha256_prefix")),
            ensure_ascii=False,
        )
        combined = serialized_audit + serialized_creds
        for forbidden in (
            coord_token,
            clin_token_1,
            clin_token_2,
            foreign_token,
            sandbox_secret,
            packet["documents"][0]["text"][:30],
        ):
            check("no secret or document text in audit logs", forbidden not in combined)

        check("zero model calls", ModelCall.objects.count() == 0)

    return {
        "drill_version": "clinical-c6-operational-drill-v1",
        "classification": "synthetic",
        "clinical_validity": "not_assessed",
        "checks_passed": len(checks),
        "checks": checks,
        "reconciliation": {
            "final_state": FhirExportDispatch.State.RECONCILED_EXISTING,
            "post_calls": 1,
            "get_calls": 1,
            "duplicate_prevented": True,
        },
        "audit_events_recorded": ClinicalAuditEvent.objects.count(),
        "credential_events_recorded": ClinicalCredentialEvent.objects.count(),
        "model_calls": 0,
        "external_network_calls": 0,
    }


class Command(BaseCommand):
    help = "Run the isolated C6 operational drill (access lifecycle, durable FHIR reconciliation, redacted audit)."

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--allow-dirty", action="store_true")

    def handle(self, *args, **options):
        require_isolated_profile()
        output = options["output"]
        if output.exists():
            raise CommandError(
                "Use a fresh --output directory; drill reports are never overwritten."
            )
        identity = source_identity(options["allow_dirty"])
        call_command("migrate", verbosity=0, interactive=False, stdout=io.StringIO())

        def block_network(*_args, **_kwargs):
            raise AssertionError("External network calls are forbidden in the C6 drill.")

        with ExitStack() as stack:
            for target in (
                "socket.create_connection",
                "socket.getaddrinfo",
                "socket.socket.connect",
                "socket.socket.connect_ex",
            ):
                stack.enter_context(patch(target, side_effect=block_network))
            report = run_c6_operational_drill()

        report.update(
            {
                "code_revision": identity["revision"],
                "working_tree_dirty": identity["working_tree_dirty"],
                "requirements_sha256": identity["requirements_sha256"],
            }
        )
        output.mkdir(parents=True, exist_ok=False)
        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        lines = [
            "# C6 operational drill report",
            "",
            f"Source: {report.get('code_revision', 'unknown')}; dirty: {report.get('working_tree_dirty')}",
            "",
            f"Checks passed: {report['checks_passed']}. Model calls: 0. External network calls: 0. Clinical validity: `not_assessed`.",
            "",
            "- Durable FHIR R4 dispatch reconciled post-commit timeout without duplicate POSTs (`post_calls: 1`, `get_calls: 1`).",
            "- Clinical token rotation immediately invalidated both old API token and existing export download cookie.",
            "- Principal revocation blocked access while preserving immutable packets, reviews, exports and audit logs.",
            "- Zero raw tokens, bearer headers or document text appeared in persisted audit/credential events.",
            "",
        ]
        (output / "report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
        self.stdout.write(
            json.dumps(
                {
                    "output": str(output),
                    "checks_passed": report["checks_passed"],
                    "model_calls": 0,
                    "external_network_calls": 0,
                    "clinical_validity": "not_assessed",
                }
            )
        )
