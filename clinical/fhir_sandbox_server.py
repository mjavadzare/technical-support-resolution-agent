"""Loopback-only local FHIR R4 (4.0.1) synthetic sandbox server and live TCP/HTTP drill.

Provides a zero-dependency stdlib HTTP server speaking pinned FHIR R4 JSON endpoints
(`/fhir/metadata`, `POST /fhir/Bundle`, `GET /fhir/Bundle?identifier=...`,
`GET /fhir/Bundle/<id>`) strictly on loopback addresses (`127.0.0.1` / `::1`) so
`FhirSandboxClient` and durable two-phase `FhirExportDispatch` reconciliation can be
exercised over real TCP sockets without paid APIs, external networks or Docker.

Synthetic sandbox only: local contract validation is not HL7 certification or clinical
production EHR conformance.
"""

import argparse
import base64
import copy
import hmac
import json
import os
import secrets
import socket
import threading
import time
from collections import OrderedDict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import httpx

from clinical.contracts import ClinicalContractError, canonical_bytes, input_digest, strict_json
from clinical.fhir_r4 import (
    FHIR_VERSION,
    PROFILE_VERSION,
    FhirContractError,
    FhirSandboxClient,
    FhirSandboxError,
    _synthetic_reviewed_export,
    map_export_to_fhir_r4,
    validate_fhir_r4_bundle,
    validate_sandbox_base_url,
)

ALLOWED_BIND_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
FHIR_CONTENT_TYPE = "application/fhir+json; fhirVersion=4.0"
MAX_SANDBOX_REQUEST_BYTES = 262_144
DEFAULT_MAX_BUNDLES = 500
DEFAULT_MAX_REQUEST_LOG = 1000
SANDBOX_CONFORMANCE_CLAIM = "local_sandbox_loopback_only_not_certified_hl7_conformance"
VALID_FAULTS = frozenset(
    {
        "drop_after_commit",
        "status_503_after_commit",
        "delay_after_commit",
        "status_500_before_commit",
        "duplicate_search_anomaly",
    }
)


def _operation_outcome(severity, code, diagnostics):
    return {
        "resourceType": "OperationOutcome",
        "issue": [
            {
                "severity": severity,
                "code": code,
                "diagnostics": diagnostics,
            }
        ],
    }


def _capability_statement():
    return {
        "resourceType": "CapabilityStatement",
        "status": "active",
        "date": "2026-12-15",
        "kind": "instance",
        "fhirVersion": FHIR_VERSION,
        "format": ["application/fhir+json"],
        "software": {
            "name": "Resolve Local Synthetic FHIR R4 Sandbox",
            "version": PROFILE_VERSION,
        },
        "implementation": {
            "description": (
                "Loopback-only synthetic referral sandbox for C6 delivery and reconciliation "
                "testing; not certified HL7 conformance and never for real patient data."
            )
        },
        "rest": [
            {
                "mode": "server",
                "resource": [
                    {
                        "type": "Bundle",
                        "interaction": [
                            {"code": "create"},
                            {"code": "read"},
                            {"code": "search-type"},
                        ],
                        "searchParam": [{"name": "identifier", "type": "token"}],
                    }
                ],
            }
        ],
    }


class FhirSandboxStore:
    """Thread-safe bounded in-memory FHIR R4 Bundle store with LRU eviction and fault injection."""

    def __init__(
        self,
        *,
        auth_token=None,
        max_bundles=DEFAULT_MAX_BUNDLES,
        max_request_log=DEFAULT_MAX_REQUEST_LOG,
    ):
        if type(max_bundles) is not int or max_bundles < 1:
            raise ValueError("max_bundles must be a positive integer.")
        if type(max_request_log) is not int or max_request_log < 1:
            raise ValueError("max_request_log must be a positive integer.")
        self.auth_token = auth_token
        self.max_bundles = max_bundles
        self.max_request_log = max_request_log
        self._lock = threading.Lock()
        self._seq = 0
        self._by_ident = {}
        self._by_id = OrderedDict()
        self._meta_by_id = {}
        self._by_idempotency = {}
        self._faults = deque()
        self._request_log = deque(maxlen=max_request_log)
        self._total_requests_logged = 0
        self._evicted_bundles = 0

    def queue_fault(self, fault_name, *, delay_seconds=0.25):
        if fault_name not in VALID_FAULTS:
            raise ValueError(f"Unsupported sandbox fault: {fault_name}")
        with self._lock:
            self._faults.append((fault_name, float(delay_seconds)))

    def _pop_fault(self, matching):
        with self._lock:
            if self._faults and self._faults[0][0] in matching:
                return self._faults.popleft()
            return None

    def record_log(
        self,
        *,
        method,
        path,
        status,
        fault=None,
        bundle_identifier=None,
        idempotency_key=None,
        duplicate_suppressed=False,
    ):
        with self._lock:
            self._total_requests_logged += 1
            self._request_log.append(
                {
                    "method": method,
                    "path": path,
                    "status": status,
                    "fault": fault,
                    "bundle_identifier": bundle_identifier,
                    "idempotency_key": idempotency_key,
                    "duplicate_suppressed": duplicate_suppressed,
                }
            )

    def snapshot_stats(self):
        with self._lock:
            return {
                "stored_bundle_count": len(self._by_id),
                "stored_bundle_ids": list(self._by_id.keys()),
                "evicted_bundles": self._evicted_bundles,
                "total_requests_logged": self._total_requests_logged,
                "request_log": copy.deepcopy(list(self._request_log)),
            }

    def check_auth(self, header_value):
        if self.auth_token is None:
            return True
        if not isinstance(header_value, str) or not header_value.startswith("Bearer "):
            return False
        presented = header_value[len("Bearer ") :]
        return hmac.compare_digest(presented.encode("utf-8"), self.auth_token.encode("utf-8"))

    def _evict_oldest_locked(self):
        evicted_id, _ = self._by_id.popitem(last=False)
        ident_key, idem_keys = self._meta_by_id.pop(evicted_id, (None, ()))
        if ident_key is not None and self._by_ident.get(ident_key, (None,))[0] == evicted_id:
            del self._by_ident[ident_key]
        for idem in idem_keys:
            if self._by_idempotency.get(idem, (None,))[0] == evicted_id:
                del self._by_idempotency[idem]
        self._evicted_bundles += 1

    def store_bundle(self, bundle, *, idempotency_key=None, if_none_exist=None):
        """Persist validated Bundle idempotently; returns (status_code, resource, duplicate_flag)."""
        ident = bundle["identifier"]
        ident_key = (ident["system"], ident["value"])
        digest = input_digest(bundle)

        with self._lock:
            if idempotency_key and idempotency_key in self._by_idempotency:
                existing_id, existing_digest = self._by_idempotency[idempotency_key]
                if existing_digest != digest:
                    return (
                        409,
                        _operation_outcome("error", "conflict", "Idempotency key conflict."),
                        False,
                    )
                self._by_id.move_to_end(existing_id)
                return 200, copy.deepcopy(self._by_id[existing_id]), True

            if ident_key in self._by_ident:
                existing_id, existing_digest = self._by_ident[ident_key]
                if existing_digest != digest:
                    return (
                        409,
                        _operation_outcome(
                            "error",
                            "conflict",
                            "Bundle identifier already exists with different content.",
                        ),
                        False,
                    )
                if idempotency_key:
                    self._by_idempotency[idempotency_key] = (existing_id, existing_digest)
                    self._meta_by_id[existing_id][1].add(idempotency_key)
                self._by_id.move_to_end(existing_id)
                return 200, copy.deepcopy(self._by_id[existing_id]), True

            # Respect explicit If-None-Exist token when it targets an already-stored identifier.
            if if_none_exist and "|" in if_none_exist:
                cond_sys, cond_val = if_none_exist.split("|", 1)
                if (cond_sys, cond_val) in self._by_ident:
                    existing_id, existing_digest = self._by_ident[(cond_sys, cond_val)]
                    if existing_digest != digest:
                        return (
                            409,
                            _operation_outcome(
                                "error", "conflict", "If-None-Exist matched a different bundle."
                            ),
                            False,
                        )
                    self._by_id.move_to_end(existing_id)
                    return 200, copy.deepcopy(self._by_id[existing_id]), True

            while len(self._by_id) >= self.max_bundles:
                self._evict_oldest_locked()

            self._seq += 1
            server_id = f"fhir-srv-bundle-{self._seq}"
            persisted = copy.deepcopy(bundle)
            persisted["id"] = server_id
            self._by_id[server_id] = persisted
            self._by_ident[ident_key] = (server_id, digest)
            idem_set = set()
            if idempotency_key:
                self._by_idempotency[idempotency_key] = (server_id, digest)
                idem_set.add(idempotency_key)
            self._meta_by_id[server_id] = (ident_key, idem_set)
            return 201, copy.deepcopy(persisted), False

    def search_bundles(self, identifier_param):
        with self._lock:
            if "|" in identifier_param:
                system, value = identifier_param.split("|", 1)
                matches = [
                    copy.deepcopy(self._by_id[sid])
                    for (sys_k, val_k), (sid, _) in self._by_ident.items()
                    if (not system or sys_k == system) and val_k == value
                ]
            else:
                matches = [
                    copy.deepcopy(self._by_id[sid])
                    for (_sys_k, val_k), (sid, _) in self._by_ident.items()
                    if val_k == identifier_param
                ]
            return matches

    def get_bundle(self, server_id):
        with self._lock:
            found = self._by_id.get(server_id)
            return copy.deepcopy(found) if found is not None else None


def _make_handler(store):
    class FhirSandboxHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            # Suppress raw access logs so headers/tokens are never echoed to stdout/stderr.
            return

        def _send_fhir_json(self, status, payload, *, extra_headers=None):
            raw = canonical_bytes(payload)
            self.close_connection = True
            self.send_response(status)
            self.send_header("Content-Type", FHIR_CONTENT_TYPE)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            if extra_headers:
                for key, value in extra_headers.items():
                    self.send_header(key, value)
            self.end_headers()
            self.wfile.write(raw)

        def _require_auth(self, method, path):
            if store.check_auth(self.headers.get("Authorization")):
                return True
            store.record_log(method=method, path=path, status=401)
            self._send_fhir_json(
                401,
                _operation_outcome(
                    "error", "login", "Bearer authentication required for FHIR sandbox."
                ),
            )
            return False

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/fhir/metadata":
                store.record_log(method="GET", path=path, status=200)
                self._send_fhir_json(200, _capability_statement())
                return

            if not self._require_auth("GET", path):
                return

            if path == "/fhir/Bundle":
                params = parse_qs(parsed.query, keep_blank_values=True)
                ident_vals = params.get("identifier", [])
                if not ident_vals or not ident_vals[0]:
                    store.record_log(method="GET", path=path, status=400)
                    self._send_fhir_json(
                        400,
                        _operation_outcome(
                            "error", "required", "Search parameter 'identifier' is required."
                        ),
                    )
                    return
                matches = store.search_bundles(ident_vals[0])
                fault = store._pop_fault({"duplicate_search_anomaly"})
                if fault is not None and matches:
                    dup = copy.deepcopy(matches[0])
                    dup["id"] = f"{dup['id']}-dup"
                    matches = [matches[0], dup]
                entries = [
                    {"fullUrl": f"urn:resolve:sandbox:Bundle/{item['id']}", "resource": item}
                    for item in matches
                ]
                searchset = {
                    "resourceType": "Bundle",
                    "type": "searchset",
                    "total": len(entries),
                    "entry": entries,
                }
                store.record_log(
                    method="GET",
                    path=path,
                    status=200,
                    fault=fault[0] if fault else None,
                    bundle_identifier=ident_vals[0].split("|", 1)[-1],
                )
                self._send_fhir_json(200, searchset)
                return

            if path.startswith("/fhir/Bundle/"):
                server_id = path[len("/fhir/Bundle/") :]
                bundle = store.get_bundle(server_id)
                if bundle is None:
                    store.record_log(method="GET", path=path, status=404)
                    self._send_fhir_json(
                        404, _operation_outcome("error", "not-found", "Bundle not found.")
                    )
                    return
                store.record_log(
                    method="GET",
                    path=path,
                    status=200,
                    bundle_identifier=bundle["identifier"]["value"],
                )
                self._send_fhir_json(200, bundle)
                return

            store.record_log(method="GET", path=path, status=404)
            self._send_fhir_json(
                404, _operation_outcome("error", "not-found", "Unsupported FHIR sandbox endpoint.")
            )

        def do_POST(self):
            parsed = urlparse(self.path)
            path = parsed.path
            if not self._require_auth("POST", path):
                return
            if path != "/fhir/Bundle":
                store.record_log(method="POST", path=path, status=404)
                self._send_fhir_json(
                    404,
                    _operation_outcome(
                        "error", "not-found", "POST supported only at /fhir/Bundle."
                    ),
                )
                return

            content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if content_type not in {"application/fhir+json", "application/json"}:
                store.record_log(method="POST", path=path, status=415)
                self._send_fhir_json(
                    415,
                    _operation_outcome(
                        "error", "not-supported", "Content-Type must be application/fhir+json."
                    ),
                )
                return

            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                content_length = -1
            if content_length <= 0 or content_length > MAX_SANDBOX_REQUEST_BYTES:
                status = 413 if content_length > MAX_SANDBOX_REQUEST_BYTES else 400
                store.record_log(method="POST", path=path, status=status)
                self._send_fhir_json(
                    status,
                    _operation_outcome(
                        "error", "structure", "FHIR Bundle payload size out of bounds."
                    ),
                )
                return

            raw_body = self.rfile.read(content_length)
            try:
                payload = strict_json(raw_body)
                validate_fhir_r4_bundle(payload)
            except (ClinicalContractError, FhirContractError) as exc:
                store.record_log(method="POST", path=path, status=422)
                self._send_fhir_json(422, _operation_outcome("error", "invariant", str(exc)))
                return

            idem_key = self.headers.get("X-Idempotency-Key")
            if_none_exist = self.headers.get("If-None-Exist")
            ident_val = payload["identifier"]["value"]

            pre_fault = store._pop_fault({"status_500_before_commit"})
            if pre_fault is not None:
                store.record_log(
                    method="POST",
                    path=path,
                    status=500,
                    fault=pre_fault[0],
                    bundle_identifier=ident_val,
                    idempotency_key=idem_key,
                )
                self._send_fhir_json(
                    500,
                    _operation_outcome(
                        "error", "transient", "Simulated pre-commit server failure (not persisted)."
                    ),
                )
                return

            status, body, duplicate = store.store_bundle(
                payload, idempotency_key=idem_key, if_none_exist=if_none_exist
            )

            post_fault = store._pop_fault(
                {"drop_after_commit", "status_503_after_commit", "delay_after_commit"}
            )
            if post_fault is not None:
                fault_name, delay_seconds = post_fault
                if fault_name == "drop_after_commit":
                    store.record_log(
                        method="POST",
                        path=path,
                        status=None,
                        fault=fault_name,
                        bundle_identifier=ident_val,
                        idempotency_key=idem_key,
                        duplicate_suppressed=duplicate,
                    )
                    # Abruptly terminate the socket after persistence to trigger a real transport error.
                    self.close_connection = True
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    self.connection.close()
                    return
                if fault_name == "status_503_after_commit":
                    store.record_log(
                        method="POST",
                        path=path,
                        status=503,
                        fault=fault_name,
                        bundle_identifier=ident_val,
                        idempotency_key=idem_key,
                        duplicate_suppressed=duplicate,
                    )
                    self._send_fhir_json(
                        503,
                        _operation_outcome(
                            "error",
                            "transient",
                            "Simulated post-commit 503 after bundle persistence.",
                        ),
                    )
                    return
                if fault_name == "delay_after_commit":
                    time.sleep(delay_seconds)
                    store.record_log(
                        method="POST",
                        path=path,
                        status=status,
                        fault=fault_name,
                        bundle_identifier=ident_val,
                        idempotency_key=idem_key,
                        duplicate_suppressed=duplicate,
                    )
                    try:
                        extra = (
                            {"Location": f"/fhir/Bundle/{body['id']}"} if status == 201 else None
                        )
                        self._send_fhir_json(status, body, extra_headers=extra)
                    except OSError:
                        # Client may already have closed the socket on ReadTimeout.
                        return
                    return

            store.record_log(
                method="POST",
                path=path,
                status=status,
                bundle_identifier=ident_val,
                idempotency_key=idem_key,
                duplicate_suppressed=duplicate,
            )
            extra = {"Location": f"/fhir/Bundle/{body['id']}"} if status == 201 else None
            self._send_fhir_json(status, body, extra_headers=extra)

    return FhirSandboxHandler


class _LoopbackThreadingServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class LocalFhirSandboxServer:
    """Context-managed loopback FHIR R4 HTTP server for real TCP/HTTP integration checks."""

    def __init__(
        self,
        *,
        host="127.0.0.1",
        port=0,
        auth_token=None,
        max_bundles=DEFAULT_MAX_BUNDLES,
        max_request_log=DEFAULT_MAX_REQUEST_LOG,
    ):
        if host not in ALLOWED_BIND_HOSTS:
            raise ValueError("Local FHIR sandbox server may bind only to loopback addresses.")
        self.host = host
        self.requested_port = int(port)
        self.store = FhirSandboxStore(
            auth_token=auth_token,
            max_bundles=max_bundles,
            max_request_log=max_request_log,
        )
        self._httpd = None
        self._thread = None

    @property
    def port(self):
        if self._httpd is None:
            return self.requested_port
        return self._httpd.server_address[1]

    @property
    def base_url(self):
        host_literal = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host_literal}:{self.port}/fhir"

    def start(self):
        if self._httpd is not None:
            return self
        handler_cls = _make_handler(self.store)
        self._httpd = _LoopbackThreadingServer((self.host, self.requested_port), handler_cls)
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
            name="resolve-local-fhir-sandbox",
        )
        self._thread.start()
        return self

    def stop(self):
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, tb):
        self.stop()
        return False


def run_live_loopback_drill():
    """Exercise FhirSandboxClient over real loopback TCP sockets across all 6 languages & faults."""
    languages = ("en", "fa", "nl", "de", "ja", "ar")
    exports = {lang: _synthetic_reviewed_export(lang) for lang in languages}
    envelopes = {
        lang: map_export_to_fhir_r4(exports[lang], recorded="2026-12-15T00:00:00Z")
        for lang in languages
    }
    ephemeral_secret = secrets.token_urlsafe(24)
    checks = []

    def require_check(name, condition):
        if not condition:
            raise AssertionError(f"Live loopback FHIR sandbox drill failed: {name}")
        checks.append(name)

    with LocalFhirSandboxServer(host="127.0.0.1", port=0, auth_token=ephemeral_secret) as server:
        # Disable system/environment proxy discovery so loopback traffic and Bearer headers
        # never route through an intermediary proxy.
        with httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False) as http_client:
            # 1. Verify FHIR R4 CapabilityStatement over real HTTP.
            meta_resp = http_client.get(f"{server.base_url}/metadata")
            meta_json = strict_json(meta_resp.content)
            require_check(
                "metadata returns FHIR 4.0.1 CapabilityStatement",
                meta_resp.status_code == 200
                and meta_json.get("resourceType") == "CapabilityStatement"
                and meta_json.get("fhirVersion") == FHIR_VERSION,
            )

            # 2. Unauthenticated POST fails closed with 401 OperationOutcome.
            unauth_resp = http_client.post(
                f"{server.base_url}/Bundle",
                content=canonical_bytes(envelopes["en"]["bundle"]),
                headers={"Content-Type": FHIR_CONTENT_TYPE},
            )
            require_check(
                "unauthenticated POST rejected with 401",
                unauth_resp.status_code == 401
                and strict_json(unauth_resp.content).get("resourceType") == "OperationOutcome",
            )

            # 3. Tampered bundle with remote attachment URL fails closed with 422 OperationOutcome.
            tampered = copy.deepcopy(envelopes["en"]["bundle"])
            for entry in tampered["entry"]:
                if entry["resource"]["resourceType"] == "DocumentReference":
                    entry["resource"]["content"][0]["attachment"]["url"] = (
                        "https://example.invalid/exfil.txt"
                    )
                    break
            bad_resp = http_client.post(
                f"{server.base_url}/Bundle",
                content=canonical_bytes(tampered),
                headers={
                    "Content-Type": FHIR_CONTENT_TYPE,
                    "Authorization": f"Bearer {ephemeral_secret}",
                },
            )
            require_check(
                "tampered remote-url bundle rejected with 422",
                bad_resp.status_code == 422
                and strict_json(bad_resp.content).get("resourceType") == "OperationOutcome",
            )

            sandbox = FhirSandboxClient(
                server.base_url, client=http_client, auth_token=ephemeral_secret, timeout=3.0
            )
            bundle_ids_by_lang = {}

            # 4. Scenario A (fa): real TCP socket drop after server commit -> reconcile without duplicate.
            server.store.queue_fault("drop_after_commit")
            fa_req = "22222222-2222-4222-8222-222222222201"
            fa_first = sandbox.deliver(envelopes["fa"], request_id=fa_req)
            require_check(
                "fa post-commit TCP drop yields unknown_outcome",
                fa_first["status"] == "unknown_outcome"
                and fa_first["retry_requires_reconciliation"] is True
                and fa_first["http_status"] is None,
            )
            fa_rec = sandbox.reconcile(envelopes["fa"], request_id=fa_req)
            require_check(
                "fa reconciles persisted bundle over real TCP without duplicate",
                fa_rec["status"] == "reconciled_existing"
                and fa_rec["duplicate_prevented"] is True
                and bool(fa_rec["server_bundle_id"]),
            )
            bundle_ids_by_lang["fa"] = fa_rec["server_bundle_id"]

            # 5. Scenario B (ar): real HTTP 503 after commit -> reconcile without duplicate.
            server.store.queue_fault("status_503_after_commit")
            ar_req = "22222222-2222-4222-8222-222222222202"
            ar_first = sandbox.deliver(envelopes["ar"], request_id=ar_req)
            require_check(
                "ar post-commit HTTP 503 yields unknown_outcome",
                ar_first["status"] == "unknown_outcome" and ar_first["http_status"] == 503,
            )
            ar_rec = sandbox.reconcile(envelopes["ar"], request_id=ar_req)
            require_check(
                "ar reconciles persisted bundle without duplicate",
                ar_rec["status"] == "reconciled_existing"
                and ar_rec["duplicate_prevented"] is True
                and bool(ar_rec["server_bundle_id"]),
            )
            bundle_ids_by_lang["ar"] = ar_rec["server_bundle_id"]

            # 6. Scenario C (ja): real HTTP 500 before commit -> reconcile finds 0 matches and retries POST once.
            server.store.queue_fault("status_500_before_commit")
            ja_req = "22222222-2222-4222-8222-222222222203"
            ja_first = sandbox.deliver(envelopes["ja"], request_id=ja_req)
            require_check(
                "ja pre-commit HTTP 500 yields unknown_outcome",
                ja_first["status"] == "unknown_outcome" and ja_first["http_status"] == 500,
            )
            ja_rec = sandbox.reconcile(envelopes["ja"], request_id=ja_req)
            require_check(
                "ja reconcile retries POST cleanly after 0 matches and delivers 201",
                ja_rec["status"] == "delivered"
                and ja_rec["http_status"] == 201
                and bool(ja_rec["server_bundle_id"]),
            )
            bundle_ids_by_lang["ja"] = ja_rec["server_bundle_id"]

            # 7. Scenario D (en, nl, de): clean deliveries over real TCP.
            for idx, lang in enumerate(("en", "nl", "de"), start=4):
                req_id = f"22222222-2222-4222-8222-22222222220{idx}"
                res = sandbox.deliver(envelopes[lang], request_id=req_id)
                require_check(
                    f"{lang} clean delivery returns 201",
                    res["status"] == "delivered"
                    and res["http_status"] == 201
                    and bool(res["server_bundle_id"]),
                )
                bundle_ids_by_lang[lang] = res["server_bundle_id"]

            # 8. Read back every stored Bundle over real GET /fhir/Bundle/<id> and verify UTF-8 fidelity.
            for lang in languages:
                read_resp = http_client.get(
                    f"{server.base_url}/Bundle/{bundle_ids_by_lang[lang]}",
                    headers={"Authorization": f"Bearer {ephemeral_secret}"},
                )
                require_check(f"{lang} persisted bundle readable", read_resp.status_code == 200)
                persisted = strict_json(read_resp.content)
                doc_resources = [
                    e["resource"]
                    for e in persisted["entry"]
                    if e["resource"]["resourceType"] == "DocumentReference"
                ]
                src_docs = exports[lang]["packet"]["documents"]
                require_check(
                    f"{lang} persisted inline DocumentReference UTF-8 matches verbatim",
                    len(doc_resources) == len(src_docs)
                    and all(
                        base64.b64decode(d["content"][0]["attachment"]["data"]).decode("utf-8")
                        == s["text"]
                        for d, s in zip(doc_resources, src_docs, strict=True)
                    ),
                )

        stats = server.store.snapshot_stats()
        require_check(
            "server persisted exactly 6 unique bundles with zero duplicates",
            stats["stored_bundle_count"] == 6,
        )

    summary = {
        "drill_version": "clinical-c6-live-loopback-fhir-sandbox-v1",
        "fhir_version": FHIR_VERSION,
        "profile_version": PROFILE_VERSION,
        "conformance_claim": SANDBOX_CONFORMANCE_CLAIM,
        "transport": "real_loopback_tcp_http",
        "languages_verified": list(languages),
        "checks_passed": len(checks),
        "stored_bundle_count": stats["stored_bundle_count"],
        "scenarios": {
            "fa_post_commit_tcp_drop": fa_rec["status"],
            "ar_post_commit_http_503": ar_rec["status"],
            "ja_pre_commit_http_500": ja_rec["status"],
        },
        "external_network_calls": 0,
        "model_calls": 0,
        "clinical_validity": "not_assessed",
    }
    serialized = json.dumps({"summary": summary, "request_log": stats["request_log"]})
    require_check(
        "bearer secret never appears in summary or server log", ephemeral_secret not in serialized
    )
    return summary


def check_live_target(target_url, *, auth_token=None, language="fa"):
    """Verify an external loopback FHIR R4 server (e.g. local HAPI FHIR container) safely."""
    normalized = validate_sandbox_base_url(target_url)
    parsed = urlparse(normalized)
    if parsed.scheme != "http" or parsed.hostname not in ALLOWED_BIND_HOSTS:
        raise ValueError(
            "Target check is restricted to loopback http://127.0.0.1, localhost or [::1] URLs."
        )
    export_body = _synthetic_reviewed_export(language)
    envelope = map_export_to_fhir_r4(export_body, recorded="2026-12-15T00:00:00Z")
    request_id = "33333333-3333-4333-8333-333333333333"
    with httpx.Client(timeout=5.0, follow_redirects=False, trust_env=False) as http_client:
        meta_resp = http_client.get(
            f"{normalized}/metadata",
            headers={"Accept": FHIR_CONTENT_TYPE},
        )
        if meta_resp.status_code != 200:
            raise FhirSandboxError(f"Target /metadata returned HTTP {meta_resp.status_code}.")
        meta = strict_json(meta_resp.content)
        fhir_version = meta.get("fhirVersion") if isinstance(meta, dict) else None
        if meta.get("resourceType") != "CapabilityStatement" or not str(
            fhir_version or ""
        ).startswith("4.0"):
            raise FhirSandboxError(
                f"Target /metadata did not advertise FHIR R4 (4.0.x); got {fhir_version!r}."
            )

        sandbox = FhirSandboxClient(
            normalized, client=http_client, auth_token=auth_token, timeout=5.0
        )
        first = sandbox.reconcile(envelope, request_id=request_id)
        second = sandbox.reconcile(envelope, request_id=request_id)
        if first["status"] not in ("delivered", "reconciled_existing"):
            raise FhirSandboxError(f"Unexpected first reconcile status: {first['status']}")
        if second["status"] != "reconciled_existing" or not second["duplicate_prevented"]:
            raise FhirSandboxError(
                f"Second reconcile did not prevent duplicate on target: {second['status']}"
            )
        if first["server_bundle_id"] != second["server_bundle_id"]:
            raise FhirSandboxError("Target server returned inconsistent Bundle IDs across retries.")

        return {
            "target_base_url": normalized,
            "target_fhir_version": fhir_version,
            "language": language,
            "first_status": first["status"],
            "second_status": second["status"],
            "duplicate_prevented": second["duplicate_prevented"],
            "server_bundle_id": second["server_bundle_id"],
            "transport": "real_loopback_tcp_http",
            "conformance_claim": SANDBOX_CONFORMANCE_CLAIM,
            "external_network_calls": 0,
            "model_calls": 0,
            "clinical_validity": "not_assessed",
        }


def main():
    parser = argparse.ArgumentParser(
        description="Loopback-only local FHIR R4 synthetic sandbox server and live TCP/HTTP drill."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--drill",
        action="store_true",
        help="Start an ephemeral loopback FHIR R4 sandbox and run the 6-language live TCP/HTTP reconciliation drill.",
    )
    mode.add_argument(
        "--serve",
        action="store_true",
        help="Serve the loopback-only synthetic FHIR R4 sandbox until interrupted (Ctrl+C).",
    )
    mode.add_argument(
        "--check-target",
        metavar="LOOPBACK_FHIR_URL",
        help="Verify delivery and duplicate-free reconciliation against a running loopback FHIR R4 server (e.g. local HAPI FHIR).",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8089)
    parser.add_argument("--language", default="fa", choices=("en", "fa", "nl", "de", "ja", "ar"))
    parser.add_argument(
        "--auth-token-env",
        default=None,
        help="Optional environment variable name holding a local Bearer token (never pass secrets via argv).",
    )
    args = parser.parse_args()

    if args.drill:
        print(json.dumps(run_live_loopback_drill(), ensure_ascii=False))
        return 0

    auth_token = None
    if args.auth_token_env:
        auth_token = os.environ.get(args.auth_token_env)
        if not auth_token:
            raise SystemExit(f"Environment variable {args.auth_token_env!r} is unset or empty.")

    if args.check_target:
        try:
            report = check_live_target(
                args.check_target, auth_token=auth_token, language=args.language
            )
        except (ValueError, FhirSandboxError, ClinicalContractError) as exc:
            raise SystemExit(str(exc)) from None
        print(json.dumps(report, ensure_ascii=False))
        return 0

    try:
        server = LocalFhirSandboxServer(host=args.host, port=args.port, auth_token=auth_token)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None

    server.start()
    print(
        json.dumps(
            {
                "status": "listening",
                "base_url": server.base_url,
                "fhir_version": FHIR_VERSION,
                "auth_required": auth_token is not None,
                "conformance_claim": SANDBOX_CONFORMANCE_CLAIM,
                "classification": "synthetic_only",
            }
        ),
        flush=True,
    )
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
