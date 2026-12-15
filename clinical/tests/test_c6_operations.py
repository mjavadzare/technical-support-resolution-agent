import io
import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import httpx
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from clinical.fhir_r4 import FhirSandboxClient
from clinical.fixtures import traceable_example
from clinical.models import (
    ClinicalAuditEvent,
    ClinicalCredentialEvent,
    ClinicalOrganization,
    FhirExportDispatch,
    PacketExport,
)
from clinical.operations import (
    create_fhir_dispatch,
    dispatch_data,
    execute_fhir_dispatch,
    reconcile_fhir_dispatch,
    record_audit_event,
)
from clinical.services import ClinicalPolicyError
from clinical.tests import test_api as helpers
from clinical.tests.test_api import ROOT


@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class C6OperationsTests(TestCase):
    setUp = helpers.ClinicalAPITests.setUp
    login = helpers.ClinicalAPITests.login
    review_body = helpers.ClinicalAPITests.review_body

    def _approved_packet(self, language="fa"):
        self.login(self.coordinator)
        packet, evidence = traceable_example(language)
        created = self.client.post(
            ROOT + "workflows/",
            {"request_id": str(uuid.uuid4()), "packet": packet, "evidence": evidence},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        reviewed = self.client.post(
            ROOT + f"packets/{created.data['packet_id']}/source-review/",
            self.review_body(created.data),
            format="json",
        )
        self.assertEqual(reviewed.status_code, 201)
        self.login(self.clinician)
        completed = self.client.post(
            ROOT + f"packets/{created.data['packet_id']}/complete/",
            self.review_body(reviewed.data),
            format="json",
        )
        self.assertEqual(completed.status_code, 201)
        return completed.data

    def test_audit_metadata_rejects_secrets_unknown_keys_and_oversized_values(self):
        event = record_audit_event(
            organization=self.organization,
            actor=self.clinician,
            actor_role="clinician",
            event_type="fhir_export_mapped",
            metadata={"bundle_sha256": "a" * 64},
        )
        with self.assertRaises(ValidationError):
            event.event_type = "credential_revoked"
            event.save()

        for bad_type, bad_meta in (
            ("unknown_event", {}),
            ("fhir_export_mapped", {"raw_text": "secret"}),
            ("fhir_export_mapped", {"server_bundle_id": "Token abc123"}),
            ("fhir_export_mapped", {"server_bundle_id": "Bearer xyz"}),
            ("fhir_export_mapped", {"server_bundle_id": "x" * 129}),
            ("fhir_export_mapped", {"http_status": ["not-scalar"]}),
        ):
            with self.assertRaises(ValueError):
                record_audit_event(
                    organization=self.organization,
                    event_type=bad_type,
                    metadata=bad_meta,
                )

    def test_clinical_access_command_lifecycle_invalidates_cookies_and_preserves_history(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            coord_path = tmp / "coord.json"
            clin_path = tmp / "clin.json"
            rotated_path = tmp / "clin-rot.json"

            out = io.StringIO()
            call_command(
                "clinical_access",
                "create",
                "--username",
                "ops-coord",
                "--organization",
                "Fictional Ops Org",
                "--create-organization",
                "--role",
                "coordinator",
                "--credentials-file",
                str(coord_path),
                stdout=out,
            )
            coord_token = json.loads(coord_path.read_text("utf-8"))["clinical_token"]
            self.assertNotIn(coord_token, out.getvalue())

            # Refuses overwriting existing credentials file.
            with self.assertRaises(CommandError):
                call_command(
                    "clinical_access",
                    "create",
                    "--username",
                    "ops-coord-2",
                    "--organization",
                    "Fictional Ops Org",
                    "--role",
                    "coordinator",
                    "--credentials-file",
                    str(coord_path),
                    stdout=io.StringIO(),
                )

            out2 = io.StringIO()
            call_command(
                "clinical_access",
                "create",
                "--username",
                "ops-clin",
                "--organization",
                "Fictional Ops Org",
                "--role",
                "clinician",
                "--credentials-file",
                str(clin_path),
                stdout=out2,
            )
            clin_token_1 = json.loads(clin_path.read_text("utf-8"))["clinical_token"]
            self.assertNotIn(clin_token_1, out2.getvalue())

            # Complete a packet and issue a download cookie under clin_token_1.
            coord_client = APIClient()
            coord_client.credentials(HTTP_AUTHORIZATION="Token " + coord_token)
            clin_client = APIClient()
            clin_client.credentials(HTTP_AUTHORIZATION="Token " + clin_token_1)

            packet, evidence = traceable_example("en")
            created = coord_client.post(
                ROOT + "workflows/",
                {"request_id": str(uuid.uuid4()), "packet": packet, "evidence": evidence},
                format="json",
            )
            self.assertEqual(created.status_code, 201)
            reviewed = coord_client.post(
                ROOT + f"packets/{created.data['packet_id']}/source-review/",
                self.review_body(created.data),
                format="json",
            )
            self.assertEqual(reviewed.status_code, 201)
            completed = clin_client.post(
                ROOT + f"packets/{created.data['packet_id']}/complete/",
                self.review_body(reviewed.data),
                format="json",
            )
            self.assertEqual(completed.status_code, 201)
            export_ctx = self.review_body(completed.data)
            del export_ctx["comment"]
            exported = clin_client.post(
                ROOT + f"packets/{completed.data['packet_id']}/export/",
                export_ctx,
                format="json",
            )
            self.assertEqual(exported.status_code, 201)
            download_url = exported.data["download_url"]
            self.assertEqual(clin_client.get(download_url).status_code, 200)

            # Rotate token -> old API token and existing download cookie both fail with 401.
            rot_out = io.StringIO()
            call_command(
                "clinical_access",
                "rotate",
                "--username",
                "ops-clin",
                "--credentials-file",
                str(rotated_path),
                stdout=rot_out,
            )
            clin_token_2 = json.loads(rotated_path.read_text("utf-8"))["clinical_token"]
            self.assertNotEqual(clin_token_2, clin_token_1)
            self.assertNotIn(clin_token_2, rot_out.getvalue())
            self.assertEqual(clin_client.get(ROOT + "me/").status_code, 401)
            self.assertEqual(clin_client.get(download_url).status_code, 401)

            clin_client_2 = APIClient()
            clin_client_2.credentials(HTTP_AUTHORIZATION="Token " + clin_token_2)
            self.assertEqual(clin_client_2.get(ROOT + "me/").status_code, 200)

            # Revoke blocks access, prevents subsequent rotation, and preserves export history.
            call_command(
                "clinical_access", "revoke", "--username", "ops-clin", stdout=io.StringIO()
            )
            self.assertEqual(clin_client_2.get(ROOT + "me/").status_code, 401)
            with self.assertRaises(CommandError):
                call_command(
                    "clinical_access",
                    "rotate",
                    "--username",
                    "ops-clin",
                    "--credentials-file",
                    str(tmp / "after-revoke.json"),
                    stdout=io.StringIO(),
                )
            self.assertEqual(PacketExport.objects.count(), 1)

            # Credential events are append-only and never allow operating on support-only users.
            cred_event = ClinicalCredentialEvent.objects.first()
            with self.assertRaises(ValidationError):
                cred_event.operation = "revoked"
                cred_event.save()
            with self.assertRaises(CommandError):
                call_command(
                    "clinical_access",
                    "revoke",
                    "--username",
                    self.support_user.username,
                    stdout=io.StringIO(),
                )

    def test_durable_fhir_dispatch_reconciles_unknown_outcome_and_enforces_immutability(self):
        approved = self._approved_packet("ar")
        req_id = str(uuid.uuid4())
        target = "http://127.0.0.1:8080/fhir"
        dispatch, created = create_fhir_dispatch(
            self.clinician,
            approved["packet_id"],
            request_id=req_id,
            expected_version=approved["version"],
            input_sha256=approved["input_sha256"],
            assessment_sha256=approved["assessment"]["assessment_sha256"],
            target_base_url=target,
        )
        self.assertTrue(created)
        self.assertEqual(dispatch.state, FhirExportDispatch.State.PENDING)
        self.assertEqual(dispatch_data(dispatch)["state"], "pending")

        # Same context replays cleanly; altered target_base_url conflicts.
        replayed, created_again = create_fhir_dispatch(
            self.clinician,
            approved["packet_id"],
            request_id=req_id,
            expected_version=approved["version"],
            input_sha256=approved["input_sha256"],
            assessment_sha256=approved["assessment"]["assessment_sha256"],
            target_base_url=target,
        )
        self.assertFalse(created_again)
        self.assertEqual(replayed.pk, dispatch.pk)
        with self.assertRaises(ClinicalPolicyError):
            create_fhir_dispatch(
                self.clinician,
                approved["packet_id"],
                request_id=req_id,
                expected_version=approved["version"],
                input_sha256=approved["input_sha256"],
                assessment_sha256=approved["assessment"]["assessment_sha256"],
                target_base_url="https://other-sandbox.example.test/fhir",
            )

        # Post-commit timeout -> persisted unknown_outcome -> execute auto-reconciles without extra POST.
        stored = {}
        methods = []
        secret = "bearer-secret-never-in-audit"

        def handler(request):
            methods.append(request.method)
            if request.method == "POST":
                body = json.loads(request.content)
                ident = body["identifier"]["value"]
                stored[ident] = {
                    "resourceType": "Bundle",
                    "id": "srv-c6-1",
                    "identifier": body["identifier"],
                }
                raise httpx.ReadTimeout("timeout after server write")
            value = request.url.params["identifier"].split("|", 1)[-1]
            entries = [{"resource": stored[value]}] if value in stored else []
            return httpx.Response(
                200, json={"resourceType": "Bundle", "type": "searchset", "entry": entries}
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            sandbox = FhirSandboxClient(target, client=client, auth_token=secret)
            step1 = execute_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
            self.assertEqual(step1.state, FhirExportDispatch.State.UNKNOWN_OUTCOME)
            self.assertEqual(step1.attempts, 1)

            # Calling execute on unknown_outcome reconciles rather than blind-retrying POST.
            step2 = execute_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
            self.assertEqual(step2.state, FhirExportDispatch.State.RECONCILED_EXISTING)
            self.assertEqual(step2.server_bundle_id, "srv-c6-1")
            self.assertEqual(methods, ["POST", "GET"])

            # Terminal dispatch makes zero additional HTTP calls.
            step3 = reconcile_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
            self.assertEqual(step3.state, FhirExportDispatch.State.RECONCILED_EXISTING)
            self.assertEqual(methods, ["POST", "GET"])

        # Identity and terminal state are immutable on FhirExportDispatch.
        step2.target_base_url = "https://other.example/fhir"
        with self.assertRaises(ValidationError):
            step2.save()
        step2.refresh_from_db()
        step2.state = FhirExportDispatch.State.PENDING
        with self.assertRaises(ValidationError):
            step2.save()

        # Verify zero secret leakage into audit metadata.
        audit_dump = json.dumps(list(ClinicalAuditEvent.objects.values("event_type", "metadata")))
        self.assertNotIn(secret, audit_dump)

        # Separate packet hitting a 422 records FAILED cleanly without leaking tokens.
        approved_2 = self._approved_packet("de")
        dispatch_2, _ = create_fhir_dispatch(
            self.clinician,
            approved_2["packet_id"],
            request_id=str(uuid.uuid4()),
            expected_version=approved_2["version"],
            input_sha256=approved_2["input_sha256"],
            assessment_sha256=approved_2["assessment"]["assessment_sha256"],
            target_base_url=target,
        )
        with httpx.Client(
            transport=httpx.MockTransport(lambda _r: httpx.Response(422, text="rejected"))
        ) as client:
            sandbox = FhirSandboxClient(target, client=client, auth_token=secret)
            failed = execute_fhir_dispatch(dispatch_2.pk, sandbox_client=sandbox)
        self.assertEqual(failed.state, FhirExportDispatch.State.FAILED)
        self.assertEqual(failed.last_error_code, "FHIR_SANDBOX_REJECTED")

    def test_audit_api_is_org_scoped_no_store_and_hidden_when_sandbox_disabled(self):
        approved = self._approved_packet("ja")
        export_ctx = self.review_body(approved)
        del export_ctx["comment"]
        self.login(self.clinician)
        res = self.client.post(
            ROOT + f"packets/{approved['packet_id']}/export/fhir-r4/", export_ctx, format="json"
        )
        self.assertEqual(res.status_code, 201)

        audit = self.client.get(ROOT + "audit/")
        self.assertEqual(audit.status_code, 200)
        self.assertEqual(audit["Cache-Control"], "no-store")
        self.assertEqual(audit.data["total"], 1)
        self.assertEqual(audit.data["results"][0]["event_type"], "fhir_export_mapped")

        # Foreign organization sees zero events from this organization.
        self.login(self.foreign)
        foreign_audit = self.client.get(ROOT + "audit/")
        self.assertEqual(foreign_audit.status_code, 200)
        self.assertEqual(foreign_audit.data["total"], 0)

        # Support-only user gets 404.
        self.login(self.support_user)
        self.assertEqual(self.client.get(ROOT + "audit/").status_code, 404)

        # Disabled sandbox hides the audit endpoint.
        self.login(self.clinician)
        with override_settings(CLINICAL_SANDBOX_ENABLED=False):
            self.assertEqual(self.client.get(ROOT + "audit/").status_code, 404)

    def test_c6_drill_command_runs_isolated_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "c6-drill"
            env = {**os.environ, "PYTHONUTF8": "1"}
            args = [
                sys.executable,
                "manage.py",
                "clinical_c6_drill",
                "--settings=support_agent.clinical_demo_settings",
                "--output",
                str(output),
                "--allow-dirty",
            ]
            res = subprocess.run(
                args,
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            report = json.loads((output / "report.json").read_text("utf-8"))
            self.assertGreaterEqual(report["checks_passed"], 20)
            self.assertTrue(report["reconciliation"]["duplicate_prevented"])
            self.assertEqual(report["model_calls"], 0)
            self.assertEqual(report["external_network_calls"], 0)
            self.assertEqual(report["clinical_validity"], "not_assessed")
            self.assertTrue((output / "report.md").is_file())

            # Refuses overwriting an existing output directory.
            repeated = subprocess.run(
                args,
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
                check=False,
            )
            self.assertNotEqual(repeated.returncode, 0)
            self.assertEqual(
                ClinicalOrganization.objects.filter(name__startswith="Fictional C6").count(), 0
            )


@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class C6CrashRecoveryTransactionTests(TransactionTestCase):
    setUp = helpers.ClinicalAPITests.setUp
    login = helpers.ClinicalAPITests.login
    review_body = helpers.ClinicalAPITests.review_body

    def test_hard_crash_after_remote_post_commits_dispatching_and_recovers_without_duplicate(self):
        self.login(self.coordinator)
        packet, evidence = traceable_example("fa")
        created = self.client.post(
            ROOT + "workflows/",
            {"request_id": str(uuid.uuid4()), "packet": packet, "evidence": evidence},
            format="json",
        )
        self.assertEqual(created.status_code, 201)
        reviewed = self.client.post(
            ROOT + f"packets/{created.data['packet_id']}/source-review/",
            self.review_body(created.data),
            format="json",
        )
        self.assertEqual(reviewed.status_code, 201)
        self.login(self.clinician)
        completed = self.client.post(
            ROOT + f"packets/{created.data['packet_id']}/complete/",
            self.review_body(reviewed.data),
            format="json",
        )
        self.assertEqual(completed.status_code, 201)
        approved = completed.data

        target = "http://127.0.0.1:8080/fhir"
        dispatch, _ = create_fhir_dispatch(
            self.clinician,
            approved["packet_id"],
            request_id=str(uuid.uuid4()),
            expected_version=approved["version"],
            input_sha256=approved["input_sha256"],
            assessment_sha256=approved["assessment"]["assessment_sha256"],
            target_base_url=target,
        )

        stored = {}
        methods = []

        class SimulatedProcessCrash(BaseException):
            pass

        def crash_after_server_commit(request):
            methods.append(request.method)
            if request.method == "POST":
                body = json.loads(request.content)
                ident = body["identifier"]["value"]
                stored[ident] = {
                    "resourceType": "Bundle",
                    "id": "srv-crash-1",
                    "identifier": body["identifier"],
                }
                raise SimulatedProcessCrash("process died after remote server committed POST")
            value = request.url.params["identifier"].split("|", 1)[-1]
            entries = [{"resource": stored[value]}] if value in stored else []
            return httpx.Response(
                200, json={"resourceType": "Bundle", "type": "searchset", "entry": entries}
            )

        with httpx.Client(transport=httpx.MockTransport(crash_after_server_commit)) as client:
            sandbox = FhirSandboxClient(target, client=client, auth_token="crash-canary-token")
            with self.assertRaises(SimulatedProcessCrash):
                execute_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)

            # Phase 1 committed DISPATCHING outside the HTTP call, so the crash did NOT roll it back.
            dispatch.refresh_from_db()
            self.assertEqual(dispatch.state, FhirExportDispatch.State.DISPATCHING)
            self.assertEqual(dispatch.attempts, 1)

            # Recovery run sees DISPATCHING and reconciles via GET without issuing a second POST.
            recovered = execute_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
            self.assertEqual(recovered.state, FhirExportDispatch.State.RECONCILED_EXISTING)
            self.assertEqual(recovered.server_bundle_id, "srv-crash-1")
            self.assertEqual(recovered.attempts, 2)
            self.assertEqual(methods, ["POST", "GET"])
