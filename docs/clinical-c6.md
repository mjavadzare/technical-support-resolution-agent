# C6: pinned FHIR R4 export adapter, durable reconciliation and operational access controls

Status: pinned **FHIR R4 (`4.0.1`)** synthetic referral mapping, Draft 2020-12 profile validation, durable two-phase persisted dispatch/reconciliation (`FhirExportDispatch`), a loopback-only local FHIR R4 sandbox HTTP server (`clinical/fhir_sandbox_server.py`) verified over real TCP sockets across all six languages and fault scenarios (plus an optional loopback HAPI FHIR R4 Docker Compose profile), clinical credential lifecycle (`clinical_access create|rotate|revoke`), append-only redacted operational audit logs (`ClinicalAuditEvent`, `GET /api/clinical/v1/audit/`) and an isolated operational recovery drill (`clinical_c6_drill`) are implemented. Certified HL7/hospital EHR conformance and C7 supervised clinical validation remain open. Clinical routes remain disabled (`404`) in ordinary and production profiles.

## Pinned resource mapping (`4.0.1`)

[clinical/fhir_r4.py](../clinical/fhir_r4.py) maps only an already-verified C2 reviewed export snapshot (`synthetic-reviewed-referral-export-v1`, requiring separate coordinator and clinician reviews and an administratively ready assessment) into a deterministic FHIR R4 `Bundle` (`type: "collection"`):

| FHIR R4 resource | Role in synthetic referral bundle | Key invariants |
| --- | --- | --- |
| `ServiceRequest` | Administrative referral request summary | `status: "draft"`, `intent: "proposal"`, synthetic patient/referral identifiers, packet language (`en`/`fa`/`nl`/`de`/`ja`/`ar`), optional known `authoredOn`/`requester`/`performer`, internal `supportingInfo` references only |
| `DocumentReference` | One resource per immutable packet document | `status: "current"`, inline UTF-8 `base64` `data`, exact byte `size` and FHIR R4 base64 SHA-1 `hash`; **zero `url` fields** |
| `Provenance` | Dual-role review and snapshot lineage | Targets bundled `ServiceRequest` and `DocumentReference` `urn:uuid:` fullUrls; two distinct human-role agents (`coordinator`, `clinician`) with pseudonymous review IDs; SHA-256 source entities for packet, assessment, export body and documents |

Every bundled resource and the `Bundle` itself carry explicit tags: `urn:resolve:clinical:classification = synthetic` and `urn:resolve:clinical:clinical-validity = not-assessed`.

## Unsupported fields and honest conformance boundary

The outer envelope (`clinical-fhir-r4-export-v1`) declares `conformance_claim: "local_profile_schema_only_not_certified_hl7_conformance"` and explicitly lists `unsupported_fields`:

- `diagnosis`, `urgency`, `eligibility`, `care_denial`, `medication`, `treatment`
- `patient_demographics`, `external_attachment_urls`, `terminology_server_binding`, `live_hospital_ehr_write`

[fhir-r4-referral-bundle-v1.schema.json](../clinical/contracts/fhir-r4-referral-bundle-v1.schema.json) and `validate_fhir_r4_bundle` validate structure, internal reference closure, inline UTF-8/SHA-1 integrity and tag/role invariants locally; this is local profile contract validation, not HL7 certification or EHR production conformance.

## Security, scope and reconciliation controls

- **No arbitrary attachment URL fetches:** both the JSON Schema (`additionalProperties: false` without `url`) and `validate_fhir_r4_bundle` reject any `url` field or remote reference scheme (`http://`, `https://`, `file://`, `ftp://`, `data:`).
- **Scoped clinician-only API:** `POST /api/clinical/v1/packets/<uuid:packet_id>/export/fhir-r4/` inherits `ClinicalAPIView` (`404` when `CLINICAL_SANDBOX_ENABLED` is `False`, `Cache-Control: no-store`), enforces clinician role, organization scope, dual reviews, current revision and exact-context idempotency through `export_packet` without adding duplicate `PacketExport` rows.
- **Sandbox URL and logging policy:** `FhirSandboxClient` accepts only `https://` or loopback `http://127.0.0.1` / `localhost` / `[::1]` URLs with no embedded credentials, query or fragment, disables redirects (`follow_redirects=False`), bounds timeouts (`<= 5s`) and response size (`<= 65,536` bytes), and redacts bearer tokens from returned metadata and errors.
- **Failed-export reconciliation without duplicates:** timeouts or `5xx` responses return `status: "unknown_outcome"` with `retry_requires_reconciliation: true`. Calling `reconcile()` first queries `GET <base>/Bundle?identifier=<system>|<value>`:
  - 1 match → returns `status: "reconciled_existing"`, `duplicate_prevented: true` with zero extra `POST` calls.
  - 0 matches → retries `POST` once using the identical deterministic `X-Idempotency-Key`.
  - >1 matches → fails closed (`FhirSandboxError`).

- **Durable crash-safe export dispatch & reconciliation with bounded leases and fencing-token CAS (`clinical/operations.py`, `FhirExportDispatch`):** persists one dispatch record per immutable `PacketExport` bound to `target_base_url`, `bundle_sha256` and unique `idempotency_key`. Uses a two-phase outbox protocol with Kleppmann-style distributed mutual exclusion:
  - **Phase 1 (`_claim_dispatch_attempt`):** under a `SELECT ... FOR UPDATE` row lock, rejects concurrent workers with `409 CLINICAL_DISPATCH_LEASE_ACTIVE` whenever `state == "dispatching"` holds an unexpired `lease_expires_at` (zero duplicate in-flight HTTP calls). Only when `pending`, `unknown_outcome`, `failed`, or an **expired** `dispatching` lease is observed does Phase 1 atomically increment the strictly non-decreasing fencing token `attempts`, bind `(lease_owner, lease_expires_at)` (default `30s`), and commit *before* any network I/O.
  - **Network I/O** executes outside open DB transactions; expired `dispatching` leases and `unknown_outcome` rows always reconcile via `GET /Bundle?identifier=...` before any retry `POST`.
  - **Phase 2 (`_finalize_dispatch_attempt`):** re-acquires the row lock and enforces a strict Compare-And-Swap on `(state == "dispatching", attempts == expected_attempt, lease_owner == owner)`. Stale zombie workers waking up after lease expiry are fenced out without mutating the row and logged as `fhir_dispatch_stale_attempt_ignored`; valid completions atomically clear `(lease_owner, lease_expires_at)` and enforce DB constraint `clinical_fhir_dispatch_terminal_no_lease`.
- **Clinical credential lifecycle (`manage.py clinical_access`):** host-admin CLI supporting `create`, `rotate` and `revoke` for scoped clinical principals (`coordinator`/`clinician`) without ever printing tokens to stdout or overwriting credential files (`O_CREAT | O_EXCL`, `0o600`). Rotating a clinical token immediately invalidates both the previous API token and any in-flight signed export download cookie (`ExportCookieAuthentication`). Revoking blocks API access while preserving immutable packets, reviews, exports, dispatches and audit logs.
- **Tamper-evident hash-chained redacted audit trail (`ClinicalAuditEvent`, `GET /api/clinical/v1/audit/`, `manage.py verify_clinical_audit_chain`):** organization-scoped, `Cache-Control: no-store`, hidden (`404`) when `CLINICAL_SANDBOX_ENABLED` is `False`, and restricted to allowlisted scalar metadata keys that reject tokens, bearer headers and narrative document text. Every event is serialized per organization under a deadlock-free `ClinicalOrganization` row lock with strictly consecutive `sequence` (`1, 2, ...`), `prev_event_sha256` (genesis `"0"*64`), and canonical SHA-256 `event_sha256` (`clinical-audit-chain-v1`). Database-level immutability triggers block raw SQL `UPDATE`/`DELETE` on PostgreSQL (`UPDATE` on SQLite alongside append-only ORM guards), while both `manage.py verify_clinical_audit_chain` and the browser's TypeScript `verifyAuditList` independently recompute every event's SHA-256 digest and chain linkage to expose tampering or row deletion.

## Offline & live loopback verification

Runs across all six languages and exercises both the isolated offline C6 operational drill (`httpx.MockTransport`) and the real loopback TCP/HTTP FHIR R4 sandbox drill (`clinical/fhir_sandbox_server.py`, using `httpx.Client(trust_env=False)` so local traffic and Bearer headers never route through a host proxy):

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.fhir_r4 --check
.venv/Scripts/python.exe -X utf8 -m clinical.fhir_sandbox_server --drill
.venv/Scripts/python.exe -X utf8 manage.py clinical_c6_drill --settings=support_agent.clinical_demo_settings --output artifacts/c6-drill-NEW
.venv/Scripts/python.exe -X utf8 manage.py test clinical.tests.test_fhir_r4 clinical.tests.test_c6_operations clinical.tests.test_fhir_sandbox_live --verbosity 2
~~~

### Local FHIR R4 sandbox server and optional HAPI FHIR Docker profile

- **Zero-dependency loopback FHIR R4 server (`clinical/fhir_sandbox_server.py`):** binds strictly to loopback (`127.0.0.1`, `localhost` or `::1`), serves `/fhir/metadata` (`CapabilityStatement` `4.0.1`), `POST /fhir/Bundle` (Bearer auth, Draft 2020-12 + invariant validation returning `422 OperationOutcome`, `If-None-Exist` / `X-Idempotency-Key` deduplication), `GET /fhir/Bundle?identifier=...` (`searchset`) and `GET /fhir/Bundle/<id>`, plus deterministic chaos injection (`drop_after_commit`, `status_503_after_commit`, `delay_after_commit`, `status_500_before_commit`, `duplicate_search_anomaly`) exercised over real OS TCP sockets in `test_fhir_sandbox_live.py`. Run interactively with:
  ```powershell
  .venv/Scripts/python.exe -X utf8 -m clinical.fhir_sandbox_server --serve --port 8089
  ```
- **Optional HAPI FHIR R4 Docker sandbox ([deploy/docker-compose.fhir-sandbox.yml](../deploy/docker-compose.fhir-sandbox.yml)):** binds `hapiproject/hapi:v7.6.0` strictly to `127.0.0.1:8088` on hosts with Docker installed (Docker was not installed on the Windows development host, so only the Python loopback FHIR R4 server was executed locally):
  ```powershell
  docker compose -f deploy/docker-compose.fhir-sandbox.yml up -d
  .venv/Scripts/python.exe -X utf8 -m clinical.fhir_sandbox_server --check-target http://127.0.0.1:8088/fhir --language fa
  ```
