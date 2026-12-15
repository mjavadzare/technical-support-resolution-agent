# C6 (stage 1): pinned FHIR R4 synthetic export adapter and reconciliation

Status: offline pinned **FHIR R4 (`4.0.1`)** mapping, Draft 2020-12 profile validation, a scoped clinician-only export endpoint and a mocked sandbox reconciliation client are implemented. Live FHIR test-server integration, full operational access-lifecycle drills and C7 supervised clinical validation remain open. Clinical routes remain disabled (`404`) in ordinary and production profiles.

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

## Offline verification

Runs across all six languages with zero Django database access, zero model calls and mocked HTTP transport (`httpx.MockTransport`):

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.fhir_r4 --check
.venv/Scripts/python.exe -X utf8 manage.py test clinical.tests.test_fhir_r4 --verbosity 2
~~~
