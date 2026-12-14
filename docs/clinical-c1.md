# C1: synthetic referral contract and administrative review

C1 is an implemented JSON API and isolated, reproducible demonstration. It covers administrative completeness and explicit source identity. Clinical document interpretation, treatment, urgency, eligibility, delivery and patient use are outside this phase. The subsequent [C2 workspace](clinical-c2.md) implements source review, versioned corrections and synthetic export; the support workspace remains available separately.

[Validation and CI](clinical-c1-validation.md) record the measured scope; [the reference report](evidence/clinical-c1-v1/README.md) preserves a clean-source run.

## Reproduce without credentials or application data

```powershell
.\.venv\Scripts\python.exe manage.py clinical_demo --settings=support_agent.clinical_demo_settings --output artifacts/clinical-c1 --language fa
```

Use a clean Git checkout and a new output directory. Node, a model API key, Redis, Docker and hosting are unnecessary. The profile does not read `.env`, overrides inherited application/database/model settings, uses SQLite `:memory:` and a memory broker, and permits only the internal `testserver` host. The command calls the real Django API through its in-process test client. It blocks network connection/DNS operations while running and exports no credentials. `--allow-dirty` is for explicitly labelled development runs.

Open `report.md` for the summary and `report.json` for case results, source hashes, issue codes, localized messages and quality measurements. The combined 18 authored examples cover three cases in each of English, Persian, Dutch, German, Japanese and Arabic. Six complete packets receive an explicit synthetic administrative review; twelve unknown/mismatched packets are blocked. The demo exercises 203 acceptance checks, including import/completion replay and negative permission checks. This is contract acceptance, not clinical-quality or participant evidence. The original 15-case/171-check reference remains historical; [Arabic validation](arabic-validation.md) records the extension.

Existing application profiles keep `CLINICAL_SANDBOX_ENABLED=False`; there is no environment-variable switch granting clinical access. Production CI verifies that the clinical endpoint returns 404. This milestone does not expose a patient-intake service or persistent clinical demo account.

## Domain and permissions

Clinical organizations, memberships, packets and administrative reviews have separate tables. Shared Django authentication does not grant domain access: support membership grants no clinical permission, and clinical membership grants no support permission. Every read/write rechecks active clinical membership and organization. A clinical role is an application permission, not verification of professional qualification.

| Role | Read scoped packets and assessments | Import a synthetic packet | Mark administrative completeness |
| --- | --- | --- | --- |
| Coordinator | Yes | Yes | No |
| Clinician reviewer | Yes | No | Yes, only if all blockers are absent and the review context matches |
| Support-only, foreign organization, inactive or unauthenticated principal | No | No | No |

The local [packet JSON Schema](../clinical/contracts/packet-v1.schema.json) requires a literal synthetic classification and synthetic identifier namespaces. No names, birth dates, external URLs or unimplemented fields are accepted as structured fields. Unknown administrative fields and document subjects use JSON null; text is never used to guess a missing value. A false synthetic label cannot detect real information pasted into free text. Only authored fictional data belongs in this sandbox.

The checklist checks referring/receiving service and document date, exactly one referral letter, declared attachment presence/kind and exact document-to-packet patient references. It does not normalize or merge identities. Every blocker has machine-stable issue codes and JSON Pointers; mismatch issues point to both explicit references. Document text is untrusted data with no policy or tool authority.

## API contract

All endpoints are under `/api/clinical/v1/`, use token authentication in the isolated profile and return `Cache-Control: no-store`:

| Method/path | Behavior |
| --- | --- |
| `GET me/` | Active clinical role and organization; no token returned |
| `GET packets/?offset=0&limit=25` | Scoped metadata, at most 50 rows; no document text in queue |
| `POST packets/` | Coordinator imports `{request_id, packet}`; replay of the same request/payload returns the original packet |
| `GET packets/{packet_id}/` | Immutable packet, source manifest, data quality, provenance and administrative review |
| `POST packets/{packet_id}/complete/` | Clinician submits `{request_id, expected_version, input_sha256, assessment_sha256, comment}` |

Use the version and both hashes returned by the detail API. Creation returns 201, exact replay 200, incomplete/stale/conflicting review 409, invalid input 400 and oversized request 413. Unavailable role/organization/object access returns 404; missing/revoked credentials return 401 when the sandbox is enabled. There are no update, delete, send or export endpoints.

The strict JSON reader rejects duplicate keys, nonfinite values and invalid encoding. A packet is bounded to 65,536 canonical UTF-8 bytes, nine documents and 8,000 characters per text. The raw request envelope is bounded to 73,728 bytes. Queue offsets are limited to 10,000. Errors return stable codes and generic translated text, without raw values or schema-validation excerpts.

## State, review and replay

Input is immutable. The canonical full-packet hash preserves exact text and values while ignoring object-key order. Missing values remain null. The assessment is recomputed from the stored input before completion; changed input/hash fails closed.

Initial state is `needs_clarification` or `ready_for_clinician_review`. A successful explicit clinician-role review transitions the latter to `administratively_complete` and increments version once. It records the exact input, version, assessment context and comment in an append-only review. `clinical_validity` remains `not_assessed`, including after completion.

The assessment context includes the input hash, local schema/checklist/pipeline fingerprints, source manifests and quality checks. A policy/pipeline change invalidates a cached review context; changed archived review context returns an error. C2 adds source-linked correction snapshots and fresh reviews. Governed migration of approvals across policy releases remains operational work for C6. PostgreSQL row locks and uniqueness constraints protect concurrent imports and completion replays. Idempotency does not authorize replay by a different or revoked principal.

## Data infrastructure evidence

Each inline text source has its ID, modality (`clinical_text`), language, UTF-8 byte count, text SHA-256 and source pointer. The quality report counts missing administrative fields, unknown/mismatched document subjects, missing referenced documents and unreferenced documents. It contains no document text. These are administrative data-quality measures, not medical-quality scores.

Hashes support lineage and change detection; they do not establish clinical truth, redact text or certify compliance. This is a bounded synchronous text-manifest pipeline, not a measured national-scale platform. The [TU/e skill-extension plan](clinical-data-infrastructure.md) defines future registry/multimodal, interoperability and federated-source work with separate acceptance gates. No new dataframe framework, orchestration platform or GPU runtime was added without a workload requiring it.
