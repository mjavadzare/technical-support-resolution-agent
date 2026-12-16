import json
import os
import subprocess
import sys
import time
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import httpx
from django.conf import settings
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from clinical.fhir_r4 import FhirSandboxClient
from clinical.fhir_sandbox_server import FhirSandboxStore, LocalFhirSandboxServer
from clinical.fixtures import traceable_example
from clinical.models import ClinicalAuditEvent, FhirExportDispatch
from clinical.operations import (
    create_fhir_dispatch,
    execute_fhir_dispatch,
    reconcile_fhir_dispatch,
)
from clinical.services import ClinicalPolicyError
from clinical.tests import test_api as helpers
from clinical.tests.test_api import ROOT


@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class LiveLoopbackFhirSandboxTests(TransactionTestCase):
    """Real loopback TCP/HTTP integration tests for FhirSandboxClient & two-phase dispatch."""

    setUp = helpers.ClinicalAPITests.setUp
    login = helpers.ClinicalAPITests.login
    review_body = helpers.ClinicalAPITests.review_body

    def _approved_packet(self, language="fa"):
        self.login(self.coordinator)
        packet_payload, evidence = traceable_example(language)
        created = self.client.post(
            ROOT + "workflows/",
            {"request_id": str(uuid4()), "packet": packet_payload, "evidence": evidence},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        reviewed = self.client.post(
            ROOT + f"packets/{created.data['packet_id']}/source-review/",
            self.review_body(created.data),
            format="json",
        )
        self.assertEqual(reviewed.status_code, 201, reviewed.data)
        self.login(self.clinician)
        completed = self.client.post(
            ROOT + f"packets/{created.data['packet_id']}/complete/",
            self.review_body(reviewed.data),
            format="json",
        )
        self.assertEqual(completed.status_code, 201, completed.data)
        return completed.data, packet_payload

    def test_non_loopback_bind_host_is_rejected(self):
        for bad_host in ("0.0.0.0", "192.0.2.10", "example.com"):
            with self.assertRaises(ValueError):
                LocalFhirSandboxServer(host=bad_host, port=0)

    def test_sandbox_store_enforces_lru_bundle_cap_and_bounded_request_log(self):
        from clinical.fhir_r4 import _synthetic_reviewed_export, map_export_to_fhir_r4

        for bad in ({"max_bundles": 0}, {"max_request_log": 0}, {"max_bundles": -1}):
            with self.assertRaises(ValueError):
                FhirSandboxStore(**bad)

        store = FhirSandboxStore(max_bundles=3, max_request_log=4)
        langs = ("en", "fa", "nl", "de", "ja")
        stored_ids = []
        bundles = []
        for idx, lang in enumerate(langs, 1):
            env = map_export_to_fhir_r4(
                _synthetic_reviewed_export(lang), recorded="2026-12-16T00:00:00+00:00"
            )
            bundles.append(env["bundle"])
            status, body, dup = store.store_bundle(env["bundle"], idempotency_key=f"idem-{idx}")
            self.assertEqual((status, dup), (201, False))
            stored_ids.append(body["id"])
            store.record_log(method="POST", path="/fhir/Bundle", status=201)
            if idx == 3:
                # Touch bundle #2 (fa) via duplicate idempotency replay so bundle #1 & #3 evict first.
                dup_status, _, dup_flag = store.store_bundle(bundles[1], idempotency_key="idem-2")
                self.assertEqual((dup_status, dup_flag), (200, True))
                store.record_log(method="POST", path="/fhir/Bundle", status=200)

        stats = store.snapshot_stats()
        self.assertEqual(stats["stored_bundle_count"], 3)
        self.assertEqual(stats["evicted_bundles"], 2)
        self.assertEqual(stats["stored_bundle_ids"], [stored_ids[1], stored_ids[3], stored_ids[4]])
        self.assertEqual(len(stats["request_log"]), 4)
        self.assertEqual(stats["total_requests_logged"], 6)
        # Evicted bundles (#1 and #3) are cleanly purged from primary and identifier search maps.
        self.assertIsNone(store.get_bundle(stored_ids[0]))
        self.assertIsNone(store.get_bundle(stored_ids[2]))
        self.assertIsNotNone(store.get_bundle(stored_ids[1]))
        self.assertEqual(store.search_bundles(bundles[0]["identifier"]["value"]), [])
        self.assertEqual(len(store.search_bundles(bundles[1]["identifier"]["value"])), 1)

    def test_django_durable_dispatch_reconciles_real_tcp_drop_without_duplicates(self):
        approved, payload = self._approved_packet("fa")
        secret = "live-tcp-drop-bearer-never-logged"

        with LocalFhirSandboxServer(host="127.0.0.1", port=0, auth_token=secret) as server:
            dispatch, created = create_fhir_dispatch(
                self.clinician,
                approved["packet_id"],
                request_id=str(uuid4()),
                expected_version=approved["version"],
                input_sha256=approved["input_sha256"],
                assessment_sha256=approved["assessment"]["assessment_sha256"],
                target_base_url=server.base_url,
            )
            self.assertTrue(created)
            self.assertEqual(dispatch.state, FhirExportDispatch.State.PENDING)

            server.store.queue_fault("drop_after_commit")
            with httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False) as http_client:
                sandbox = FhirSandboxClient(
                    server.base_url, client=http_client, auth_token=secret, timeout=3.0
                )
                after_drop = execute_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
                self.assertEqual(after_drop.state, FhirExportDispatch.State.UNKNOWN_OUTCOME)
                self.assertEqual(after_drop.attempts, 1)
                self.assertIsNone(after_drop.last_http_status)
                self.assertEqual(server.store.snapshot_stats()["stored_bundle_count"], 1)

                reconciled = reconcile_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
                self.assertEqual(reconciled.state, FhirExportDispatch.State.RECONCILED_EXISTING)
                self.assertEqual(reconciled.attempts, 2)
                self.assertEqual(reconciled.server_bundle_id, "fhir-srv-bundle-1")

                # Repeating execute on a terminal dispatch performs zero extra HTTP calls.
                calls_before_repeat = len(server.store.snapshot_stats()["request_log"])
                repeated = execute_fhir_dispatch(dispatch.pk, sandbox_client=sandbox)
                self.assertEqual(repeated.state, FhirExportDispatch.State.RECONCILED_EXISTING)
                stats = server.store.snapshot_stats()
                self.assertEqual(len(stats["request_log"]), calls_before_repeat)
                self.assertEqual(stats["stored_bundle_count"], 1)
                post_count = sum(1 for r in stats["request_log"] if r["method"] == "POST")
                get_count = sum(1 for r in stats["request_log"] if r["method"] == "GET")
                self.assertEqual((post_count, get_count), (1, 1))

        events = list(
            ClinicalAuditEvent.objects.filter(organization=dispatch.organization).values(
                "event_type", "metadata"
            )
        )
        event_types = [e["event_type"] for e in events]
        self.assertIn("fhir_dispatch_created", event_types)
        self.assertIn("fhir_dispatch_started", event_types)
        self.assertIn("fhir_dispatch_unknown_outcome", event_types)
        self.assertIn("fhir_dispatch_reconciled", event_types)
        serialized = json.dumps(events, ensure_ascii=False)
        self.assertNotIn(secret, serialized)
        self.assertNotIn(payload["documents"][0]["text"][:25], serialized)

    def test_django_two_phase_crash_recovery_over_real_tcp_prevents_duplicates(self):
        approved, _ = self._approved_packet("en")
        secret = "live-crash-recovery-secret"

        with LocalFhirSandboxServer(host="127.0.0.1", port=0, auth_token=secret) as server:
            dispatch, _ = create_fhir_dispatch(
                self.clinician,
                approved["packet_id"],
                request_id=str(uuid4()),
                expected_version=approved["version"],
                input_sha256=approved["input_sha256"],
                assessment_sha256=approved["assessment"]["assessment_sha256"],
                target_base_url=server.base_url,
            )
            with httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False) as http_client:
                sandbox = FhirSandboxClient(
                    server.base_url, client=http_client, auth_token=secret, timeout=3.0
                )
                # Crash after real TCP POST committed on the remote FHIR server, before Phase 2 DB write.
                t0 = timezone.now()
                with patch(
                    "clinical.operations._finalize_dispatch_attempt",
                    side_effect=RuntimeError("simulated process crash after remote TCP commit"),
                ):
                    with self.assertRaises(RuntimeError):
                        execute_fhir_dispatch(
                            dispatch.pk,
                            sandbox_client=sandbox,
                            lease_seconds=30,
                            worker_id="live-worker-1",
                            now=t0,
                        )

                dispatch.refresh_from_db()
                self.assertEqual(dispatch.state, FhirExportDispatch.State.DISPATCHING)
                self.assertEqual(dispatch.attempts, 1)
                self.assertEqual(dispatch.lease_owner, "live-worker-1")
                self.assertEqual(server.store.snapshot_stats()["stored_bundle_count"], 1)

                # Before lease expiry, another worker is blocked fail-closed with 0 extra TCP calls.
                with self.assertRaises(ClinicalPolicyError) as lease_err:
                    execute_fhir_dispatch(
                        dispatch.pk,
                        sandbox_client=sandbox,
                        worker_id="live-worker-2",
                        now=t0 + timedelta(seconds=10),
                    )
                self.assertEqual(lease_err.exception.policy_code, "CLINICAL_DISPATCH_LEASE_ACTIVE")
                self.assertEqual(len(server.store.snapshot_stats()["request_log"]), 1)

                # After lease expiry, recovery worker sees persisted DISPATCHING and reconciles via GET.
                recovered = execute_fhir_dispatch(
                    dispatch.pk,
                    sandbox_client=sandbox,
                    worker_id="live-worker-recovery",
                    now=t0 + timedelta(seconds=31),
                )
                self.assertEqual(recovered.state, FhirExportDispatch.State.RECONCILED_EXISTING)
                self.assertEqual(recovered.attempts, 2)
                self.assertEqual(recovered.lease_owner, "")
                self.assertIsNone(recovered.lease_expires_at)
                self.assertEqual(recovered.server_bundle_id, "fhir-srv-bundle-1")

                stats = server.store.snapshot_stats()
                self.assertEqual(stats["stored_bundle_count"], 1)
                post_count = sum(1 for r in stats["request_log"] if r["method"] == "POST")
                get_count = sum(1 for r in stats["request_log"] if r["method"] == "GET")
                self.assertEqual((post_count, get_count), (1, 1))

    def test_django_pre_commit_500_and_post_commit_read_timeout_over_real_tcp(self):
        approved_ja, _ = self._approved_packet("ja")
        approved_ar, _ = self._approved_packet("ar")
        secret = "live-500-and-timeout-secret"

        with LocalFhirSandboxServer(host="127.0.0.1", port=0, auth_token=secret) as server:
            # 1. Pre-commit HTTP 500 -> reconcile finds 0 matches and retries POST once cleanly.
            d_ja, _ = create_fhir_dispatch(
                self.clinician,
                approved_ja["packet_id"],
                request_id=str(uuid4()),
                expected_version=approved_ja["version"],
                input_sha256=approved_ja["input_sha256"],
                assessment_sha256=approved_ja["assessment"]["assessment_sha256"],
                target_base_url=server.base_url,
            )
            server.store.queue_fault("status_500_before_commit")
            with httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False) as http_client:
                sandbox = FhirSandboxClient(
                    server.base_url, client=http_client, auth_token=secret, timeout=3.0
                )
                first_ja = execute_fhir_dispatch(d_ja.pk, sandbox_client=sandbox)
                self.assertEqual(first_ja.state, FhirExportDispatch.State.UNKNOWN_OUTCOME)
                self.assertEqual(first_ja.last_http_status, 500)
                self.assertEqual(server.store.snapshot_stats()["stored_bundle_count"], 0)

                retry_ja = reconcile_fhir_dispatch(d_ja.pk, sandbox_client=sandbox)
                self.assertEqual(retry_ja.state, FhirExportDispatch.State.DELIVERED)
                self.assertEqual(retry_ja.last_http_status, 201)
                self.assertEqual(server.store.snapshot_stats()["stored_bundle_count"], 1)

            # 2. Post-commit real OS socket ReadTimeout -> reconcile resolves persisted bundle.
            d_ar, _ = create_fhir_dispatch(
                self.clinician,
                approved_ar["packet_id"],
                request_id=str(uuid4()),
                expected_version=approved_ar["version"],
                input_sha256=approved_ar["input_sha256"],
                assessment_sha256=approved_ar["assessment"]["assessment_sha256"],
                target_base_url=server.base_url,
            )
            server.store.queue_fault("delay_after_commit", delay_seconds=0.25)
            with httpx.Client(
                timeout=0.08, follow_redirects=False, trust_env=False
            ) as short_client:
                short_sandbox = FhirSandboxClient(
                    server.base_url, client=short_client, auth_token=secret, timeout=0.08
                )
                timed_out = execute_fhir_dispatch(d_ar.pk, sandbox_client=short_sandbox)
                self.assertEqual(timed_out.state, FhirExportDispatch.State.UNKNOWN_OUTCOME)
                self.assertIsNone(timed_out.last_http_status)

            # Allow the server worker thread's post-commit delay to finish cleanly before reconciling.
            time.sleep(0.05)
            with httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False) as http_client:
                sandbox = FhirSandboxClient(
                    server.base_url, client=http_client, auth_token=secret, timeout=3.0
                )
                resolved_ar = reconcile_fhir_dispatch(d_ar.pk, sandbox_client=sandbox)
                self.assertEqual(resolved_ar.state, FhirExportDispatch.State.RECONCILED_EXISTING)
                self.assertEqual(server.store.snapshot_stats()["stored_bundle_count"], 2)

    def test_unauthorized_401_and_duplicate_search_anomaly_fail_closed_over_real_tcp(self):
        approved_a, _ = self._approved_packet("de")
        approved_b, _ = self._approved_packet("nl")
        secret = "live-auth-secret"
        wrong_secret = "wrong-bearer-never-logged"

        with LocalFhirSandboxServer(host="127.0.0.1", port=0, auth_token=secret) as server:
            d_unauth, _ = create_fhir_dispatch(
                self.clinician,
                approved_a["packet_id"],
                request_id=str(uuid4()),
                expected_version=approved_a["version"],
                input_sha256=approved_a["input_sha256"],
                assessment_sha256=approved_a["assessment"]["assessment_sha256"],
                target_base_url=server.base_url,
            )
            with httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False) as http_client:
                bad_sandbox = FhirSandboxClient(
                    server.base_url, client=http_client, auth_token=wrong_secret, timeout=3.0
                )
                failed = execute_fhir_dispatch(d_unauth.pk, sandbox_client=bad_sandbox)
                self.assertEqual(failed.state, FhirExportDispatch.State.FAILED)
                self.assertEqual(failed.last_error_code, "FHIR_SANDBOX_REJECTED")
                self.assertEqual(server.store.snapshot_stats()["stored_bundle_count"], 0)
                audit_dump = json.dumps(
                    list(
                        ClinicalAuditEvent.objects.filter(
                            organization=d_unauth.organization
                        ).values("metadata")
                    )
                )
                self.assertNotIn(wrong_secret, audit_dump)

                # Duplicate search anomaly during reconciliation must fail closed.
                d_dup, _ = create_fhir_dispatch(
                    self.clinician,
                    approved_b["packet_id"],
                    request_id=str(uuid4()),
                    expected_version=approved_b["version"],
                    input_sha256=approved_b["input_sha256"],
                    assessment_sha256=approved_b["assessment"]["assessment_sha256"],
                    target_base_url=server.base_url,
                )
                good_sandbox = FhirSandboxClient(
                    server.base_url, client=http_client, auth_token=secret, timeout=3.0
                )
                server.store.queue_fault("status_503_after_commit")
                unknown = execute_fhir_dispatch(d_dup.pk, sandbox_client=good_sandbox)
                self.assertEqual(unknown.state, FhirExportDispatch.State.UNKNOWN_OUTCOME)

                server.store.queue_fault("duplicate_search_anomaly")
                dup_failed = reconcile_fhir_dispatch(d_dup.pk, sandbox_client=good_sandbox)
                self.assertEqual(dup_failed.state, FhirExportDispatch.State.FAILED)
                self.assertEqual(dup_failed.last_error_code, "FHIR_RECONCILIATION_FAILED")

    def test_cli_drill_and_reject_non_loopback_serve_host(self):
        env = {**os.environ, "PYTHONUTF8": "1"}
        drill = subprocess.run(
            [sys.executable, "-m", "clinical.fhir_sandbox_server", "--drill"],
            cwd=settings.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        self.assertEqual(drill.returncode, 0, drill.stderr)
        report = json.loads(drill.stdout)
        self.assertEqual(report["transport"], "real_loopback_tcp_http")
        self.assertEqual(report["checks_passed"], 25)
        self.assertEqual(report["stored_bundle_count"], 6)
        self.assertEqual(report["external_network_calls"], 0)
        self.assertEqual(report["model_calls"], 0)

        bad_host = subprocess.run(
            [sys.executable, "-m", "clinical.fhir_sandbox_server", "--serve", "--host", "0.0.0.0"],
            cwd=settings.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        self.assertNotEqual(bad_host.returncode, 0)

        # --check-target works against a running loopback FHIR R4 server and rejects external hosts.
        with LocalFhirSandboxServer(host="127.0.0.1", port=0, auth_token="target-tok") as server:
            target_env = {**env, "RESOLVE_TEST_FHIR_TOKEN": "target-tok"}
            ok_target = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "clinical.fhir_sandbox_server",
                    "--check-target",
                    server.base_url,
                    "--auth-token-env",
                    "RESOLVE_TEST_FHIR_TOKEN",
                    "--language",
                    "ar",
                ],
                cwd=settings.BASE_DIR,
                env=target_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            self.assertEqual(ok_target.returncode, 0, ok_target.stderr)
            target_report = json.loads(ok_target.stdout)
            self.assertEqual(target_report["first_status"], "delivered")
            self.assertEqual(target_report["second_status"], "reconciled_existing")
            self.assertTrue(target_report["duplicate_prevented"])
            self.assertEqual(server.store.snapshot_stats()["stored_bundle_count"], 1)

        bad_target = subprocess.run(
            [
                sys.executable,
                "-m",
                "clinical.fhir_sandbox_server",
                "--check-target",
                "https://hapi.fhir.org/baseR4",
            ],
            cwd=settings.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        self.assertNotEqual(bad_target.returncode, 0)
