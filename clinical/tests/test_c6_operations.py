import importlib
import io
import json
import os
import random
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from clinical.fhir_r4 import FhirSandboxClient
from clinical.fixtures import traceable_example
from clinical.models import (
    GENESIS_AUDIT_SHA256,
    ClinicalAuditEvent,
    ClinicalCredentialEvent,
    ClinicalOrganization,
    FhirExportDispatch,
    PacketExport,
)
from clinical.operations import (
    _claim_dispatch_attempt,
    _finalize_dispatch_attempt,
    create_fhir_dispatch,
    dispatch_data,
    execute_fhir_dispatch,
    reconcile_fhir_dispatch,
    record_audit_event,
    verify_clinical_audit_chain,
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

    def test_audit_hash_chain_triggers_tamper_detection_and_cli_verifier(self):
        e1 = record_audit_event(
            organization=self.organization,
            actor=self.clinician,
            actor_role="clinician",
            event_type="fhir_export_mapped",
            metadata={"bundle_sha256": "a" * 64},
        )
        e2 = record_audit_event(
            organization=self.organization,
            actor=self.clinician,
            actor_role="clinician",
            event_type="fhir_dispatch_created",
            metadata={"state": "pending"},
        )
        e3 = record_audit_event(
            organization=self.organization,
            actor=self.clinician,
            actor_role="clinician",
            event_type="fhir_dispatch_delivered",
            metadata={"state": "delivered", "http_status": 201},
        )
        other_org = ClinicalOrganization.objects.create(name="Independent Chain Org")
        other_e1 = record_audit_event(
            organization=other_org,
            actor_role="clinician",
            event_type="credential_created",
            metadata={"operation": "created", "role": "clinician"},
        )

        # Per-organization sequence and hash links.
        self.assertEqual((e1.sequence, e2.sequence, e3.sequence), (1, 2, 3))
        self.assertEqual(e1.prev_event_sha256, GENESIS_AUDIT_SHA256)
        self.assertEqual(e2.prev_event_sha256, e1.event_sha256)
        self.assertEqual(e3.prev_event_sha256, e2.event_sha256)
        self.assertEqual(other_e1.sequence, 1)
        self.assertEqual(other_e1.prev_event_sha256, GENESIS_AUDIT_SHA256)

        # CLI verifier passes cleanly for all orgs and filtered org, and rejects bad UUID.
        out = io.StringIO()
        call_command("verify_clinical_audit_chain", stdout=out)
        cli_report = json.loads(out.getvalue())
        self.assertTrue(cli_report["verified"])
        self.assertEqual(cli_report["events_checked"], 4)
        self.assertEqual(cli_report["failures"], [])

        scoped_out = io.StringIO()
        call_command(
            "verify_clinical_audit_chain",
            "--organization-id",
            str(self.organization.pk),
            stdout=scoped_out,
        )
        scoped_report = json.loads(scoped_out.getvalue())
        self.assertTrue(scoped_report["verified"])
        self.assertEqual(scoped_report["organizations_checked"], 1)
        self.assertEqual(scoped_report["events_checked"], 3)

        with self.assertRaises(CommandError):
            call_command("verify_clinical_audit_chain", "--organization-id", "not-a-uuid")

        # Layer 1 Prevention: ORM save/update/delete AND raw SQL trigger block tampering.
        with self.assertRaises(ValidationError):
            e2.delete()
        with self.assertRaises(ValidationError):
            ClinicalAuditEvent.objects.filter(pk=e2.pk).update(event_type="credential_revoked")
        with self.assertRaises(ValidationError):
            ClinicalAuditEvent.objects.filter(pk=e2.pk).delete()

        raw_id = e2.pk.hex if connection.vendor == "sqlite" else str(e2.pk)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE clinical_clinicalauditevent SET event_type = %s WHERE id = %s",
                        ["credential_revoked", raw_id],
                    )
        if connection.vendor == "postgresql":
            with self.assertRaises(DatabaseError):
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "DELETE FROM clinical_clinicalauditevent WHERE id = %s",
                            [raw_id],
                        )

        # Layer 2 Detection: simulate a compromised DB superuser temporarily dropping triggers.
        mig0007 = importlib.import_module(
            "clinical.migrations.0007_clinicalauditevent_hash_chain_and_triggers"
        )

        with connection.cursor() as cursor:
            if connection.vendor == "postgresql":
                cursor.execute(mig0007.PG_DROP_TRIGGER_SQL)
            else:
                cursor.execute(mig0007.SQLITE_DROP_TRIGGER_SQL)
        try:
            # 2a) Content tampering breaks EVENT_HASH_MISMATCH.
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE clinical_clinicalauditevent SET event_type = %s WHERE id = %s",
                    ["credential_revoked", raw_id],
                )
            tampered = verify_clinical_audit_chain(organization_id=self.organization.pk)
            self.assertFalse(tampered["verified"])
            self.assertEqual(tampered["failures"][0]["code"], "EVENT_HASH_MISMATCH")
            self.assertEqual(tampered["failures"][0]["sequence"], 2)
            with self.assertRaises(CommandError):
                call_command("verify_clinical_audit_chain", stdout=io.StringIO())

            # 2b) Deleting middle row (seq=2) breaks BOTH sequence continuity AND prev_hash link.
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM clinical_clinicalauditevent WHERE id = %s",
                    [raw_id],
                )
            gapped = verify_clinical_audit_chain(organization_id=self.organization.pk)
            self.assertFalse(gapped["verified"])
            codes = {f["code"] for f in gapped["failures"]}
            self.assertIn("SEQUENCE_GAP_OR_MISMATCH", codes)
            self.assertIn("PREV_HASH_MISMATCH", codes)
        finally:
            with connection.cursor() as cursor:
                if connection.vendor == "postgresql":
                    cursor.execute(mig0007.PG_CREATE_FUNCTION_SQL)
                    cursor.execute(mig0007.PG_CREATE_TRIGGER_SQL)
                else:
                    cursor.execute(mig0007.SQLITE_CREATE_TRIGGER_SQL)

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
            t0 = timezone.now()
            with self.assertRaises(SimulatedProcessCrash):
                execute_fhir_dispatch(
                    dispatch.pk,
                    sandbox_client=sandbox,
                    lease_seconds=30,
                    worker_id="worker-crash-1",
                    now=t0,
                )

            # Phase 1 committed DISPATCHING with an active lease outside HTTP, so crash kept it.
            dispatch.refresh_from_db()
            self.assertEqual(dispatch.state, FhirExportDispatch.State.DISPATCHING)
            self.assertEqual(dispatch.attempts, 1)
            self.assertEqual(dispatch.lease_owner, "worker-crash-1")
            self.assertEqual(dispatch.lease_expires_at, t0 + timedelta(seconds=30))

            # While the lease is still active, a concurrent worker is blocked fail-closed (0 HTTP).
            with self.assertRaises(ClinicalPolicyError) as ctx_err:
                execute_fhir_dispatch(
                    dispatch.pk,
                    sandbox_client=sandbox,
                    worker_id="worker-concurrent-2",
                    now=t0 + timedelta(seconds=10),
                )
            self.assertEqual(ctx_err.exception.policy_code, "CLINICAL_DISPATCH_LEASE_ACTIVE")
            self.assertEqual(ctx_err.exception.status_code, 409)
            self.assertEqual(methods, ["POST"])

            # After lease expiry, recovery run reclaims the lease and reconciles via GET only.
            recovered = execute_fhir_dispatch(
                dispatch.pk,
                sandbox_client=sandbox,
                worker_id="worker-recovery-2",
                now=t0 + timedelta(seconds=31),
            )
            self.assertEqual(recovered.state, FhirExportDispatch.State.RECONCILED_EXISTING)
            self.assertEqual(recovered.server_bundle_id, "srv-crash-1")
            self.assertEqual(recovered.attempts, 2)
            self.assertEqual(recovered.lease_owner, "")
            self.assertIsNone(recovered.lease_expires_at)
            self.assertEqual(methods, ["POST", "GET"])

    def _create_dispatch_for_interleaving(self, language="en"):
        self.login(self.coordinator)
        packet, evidence = traceable_example(language)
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
        return dispatch, target

    def test_concurrent_worker_blocked_by_active_lease_and_stale_zombie_fenced_out(self):
        dispatch, target = self._create_dispatch_for_interleaving("fa")
        t0 = datetime(2026, 12, 16, 10, 0, 0, tzinfo=UTC)

        # Invalid lease arguments fail closed before any DB mutation.
        for bad_kwargs in (
            {"lease_seconds": 0},
            {"lease_seconds": -5},
            {"lease_seconds": 9999},
            {"lease_seconds": float("nan")},
            {"worker_id": ""},
            {"worker_id": "Bearer leaked"},
            {"now": datetime(2026, 12, 16, 10, 0, 0)},
        ):
            with self.assertRaises(ClinicalPolicyError) as bad_err:
                _claim_dispatch_attempt(dispatch.pk, target, **bad_kwargs)
            self.assertEqual(bad_err.exception.policy_code, "CLINICAL_INVALID_ARGUMENT")

        # 1) Worker A claims attempt=1 with a 30s lease.
        d1, _, _, mode1, attempt1, owner1 = _claim_dispatch_attempt(
            dispatch.pk, target, lease_seconds=30, worker_id="worker-slow", now=t0
        )
        self.assertEqual((mode1, attempt1, owner1), ("deliver", 1, "worker-slow"))
        self.assertEqual(d1.state, FhirExportDispatch.State.DISPATCHING)

        # 2) While Worker A's lease is active, Worker B is rejected on both execute & reconcile.
        for force_rec in (False, True):
            with self.assertRaises(ClinicalPolicyError) as active_err:
                _claim_dispatch_attempt(
                    dispatch.pk,
                    target,
                    force_reconcile=force_rec,
                    worker_id="worker-fast",
                    now=t0 + timedelta(seconds=15),
                )
            self.assertEqual(active_err.exception.policy_code, "CLINICAL_DISPATCH_LEASE_ACTIVE")
            self.assertEqual(active_err.exception.status_code, 409)

        # 3) Worker A stalls past t0+30s; Worker B reclaims the expired lease with attempt=2.
        d2, _, _, mode2, attempt2, owner2 = _claim_dispatch_attempt(
            dispatch.pk,
            target,
            lease_seconds=30,
            worker_id="worker-fast",
            now=t0 + timedelta(seconds=35),
        )
        self.assertEqual((mode2, attempt2, owner2), ("reconcile", 2, "worker-fast"))
        self.assertEqual(d2.lease_owner, "worker-fast")

        # 4) Stale zombie Worker A wakes up while Worker B is mid-flight and tries to write FAILED.
        #    Phase-2 fencing-token CAS MUST reject attempt=1 without disturbing Worker B's lease.
        after_zombie = _finalize_dispatch_attempt(
            dispatch.pk,
            expected_attempt=attempt1,
            lease_owner=owner1,
            error_code="FHIR_SANDBOX_REJECTED",
            now=t0 + timedelta(seconds=36),
        )
        self.assertEqual(after_zombie.state, FhirExportDispatch.State.DISPATCHING)
        self.assertEqual(after_zombie.attempts, 2)
        self.assertEqual(after_zombie.lease_owner, "worker-fast")
        self.assertEqual(after_zombie.last_error_code, "")

        # 5) Worker B finishes cleanly with attempt=2 -> RECONCILED_EXISTING and cleared lease.
        finalized = _finalize_dispatch_attempt(
            dispatch.pk,
            expected_attempt=attempt2,
            lease_owner=owner2,
            outcome={
                "status": "reconciled_existing",
                "http_status": 200,
                "server_bundle_id": "srv-fenced-2",
                "duplicate_prevented": True,
            },
            now=t0 + timedelta(seconds=37),
        )
        self.assertEqual(finalized.state, FhirExportDispatch.State.RECONCILED_EXISTING)
        self.assertEqual(finalized.server_bundle_id, "srv-fenced-2")
        self.assertEqual(finalized.lease_owner, "")
        self.assertIsNone(finalized.lease_expires_at)

        # 6) Another late stale zombie callback from Worker A (attempt=1) is ignored & audited.
        after_late_zombie = _finalize_dispatch_attempt(
            dispatch.pk,
            expected_attempt=attempt1,
            lease_owner=owner1,
            outcome={"status": "unknown_outcome", "http_status": 503},
            now=t0 + timedelta(seconds=38),
        )
        self.assertEqual(after_late_zombie.state, FhirExportDispatch.State.RECONCILED_EXISTING)
        self.assertEqual(after_late_zombie.server_bundle_id, "srv-fenced-2")

        stale_events = list(
            ClinicalAuditEvent.objects.filter(
                organization=dispatch.organization,
                event_type="fhir_dispatch_stale_attempt_ignored",
            ).values_list("metadata", flat=True)
        )
        self.assertEqual(len(stale_events), 2)
        self.assertEqual(stale_events[0]["attempt"], 1)
        self.assertEqual(stale_events[0]["current_attempt"], 2)

        # 7) Attempting to decrement fencing token on model save fails closed.
        finalized.attempts = 1
        with self.assertRaises(ValidationError):
            finalized.save()

    def test_stateful_random_worker_interleavings_preserve_outbox_invariants(self):
        """Seeded property test across 30 random multi-worker interleavings of leases & CAS."""
        rng = random.Random(20261216)
        workers = ("w-alpha", "w-beta", "w-gamma")

        for trial in range(5):
            dispatch, target = self._create_dispatch_for_interleaving(
                ("en", "fa", "nl", "de", "ja")[trial]
            )
            clock = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
            in_flight = []  # list of (attempt, owner) tokens held by simulated workers
            prev_attempts = 0
            terminal_snapshot = None

            for _step in range(25):
                clock += timedelta(seconds=rng.choice((1, 5, 12, 35)))
                action = rng.choice(
                    ("claim", "claim", "finalize_unknown", "finalize_fail", "finalize_terminal")
                )
                if action == "claim":
                    worker = rng.choice(workers)
                    try:
                        d, _, _, mode, attempt, owner = _claim_dispatch_attempt(
                            dispatch.pk,
                            target,
                            force_reconcile=rng.choice((False, True)),
                            lease_seconds=20,
                            worker_id=worker,
                            now=clock,
                        )
                    except ClinicalPolicyError as err:
                        self.assertEqual(err.policy_code, "CLINICAL_DISPATCH_LEASE_ACTIVE")
                        dispatch.refresh_from_db()
                        self.assertEqual(dispatch.state, FhirExportDispatch.State.DISPATCHING)
                        self.assertGreater(dispatch.lease_expires_at, clock)
                    else:
                        if mode is not None:
                            self.assertGreater(attempt, prev_attempts)
                            in_flight.append((attempt, owner))
                elif in_flight:
                    attempt, owner = rng.choice(in_flight)
                    before = FhirExportDispatch.objects.get(pk=dispatch.pk)
                    is_stale = (
                        before.state != FhirExportDispatch.State.DISPATCHING
                        or before.attempts != attempt
                        or before.lease_owner != owner
                    )
                    if action == "finalize_fail":
                        after = _finalize_dispatch_attempt(
                            dispatch.pk,
                            expected_attempt=attempt,
                            lease_owner=owner,
                            error_code="FHIR_SANDBOX_REJECTED",
                            now=clock,
                        )
                    elif action == "finalize_unknown":
                        after = _finalize_dispatch_attempt(
                            dispatch.pk,
                            expected_attempt=attempt,
                            lease_owner=owner,
                            outcome={"status": "unknown_outcome", "http_status": 503},
                            now=clock,
                        )
                    else:
                        after = _finalize_dispatch_attempt(
                            dispatch.pk,
                            expected_attempt=attempt,
                            lease_owner=owner,
                            outcome={
                                "status": "reconciled_existing",
                                "http_status": 200,
                                "server_bundle_id": f"srv-prop-{trial}-{attempt}",
                                "duplicate_prevented": True,
                            },
                            now=clock,
                        )
                    if is_stale:
                        self.assertEqual(after.state, before.state)
                        self.assertEqual(after.attempts, before.attempts)
                        self.assertEqual(after.lease_owner, before.lease_owner)
                        self.assertEqual(after.server_bundle_id, before.server_bundle_id)

                current = FhirExportDispatch.objects.get(pk=dispatch.pk)
                self.assertGreaterEqual(current.attempts, prev_attempts)
                prev_attempts = current.attempts
                if current.state in FhirExportDispatch.TERMINAL_STATES:
                    self.assertEqual(current.lease_owner, "")
                    self.assertIsNone(current.lease_expires_at)
                    snap = (current.state, current.attempts, current.server_bundle_id)
                    if terminal_snapshot is None:
                        terminal_snapshot = snap
                    else:
                        self.assertEqual(snap, terminal_snapshot)
