# C2: Traceable synthetic referral workflow

This workflow adds immutable packet snapshots to C1. It is a local synthetic sandbox, with no model calls, hospital writes or medical verification. The original C1 contract and CLI demonstration remain supported; C1 packets cannot use C2 exports.

## Snapshot and source contract

Each C2 packet contains the original structured input and a source map for four administrative fields: patient identifier, referrer, receiving service and authored date. A citation identifies a document by its complete canonical SHA-256 and a half-open Unicode code-point range in its text. The literal substring must equal the field value and the document must declare the same synthetic patient. Null citations remain explicit unknowns and block source review. This proves exact attribution, not semantic entailment or clinical correctness. Document metadata is submitted input, never inferred clinical fact.

Document version IDs combine the immutable packet UUID and document ID. The source manifest also records the snapshot revision, canonical document hash and JSON pointer. Each revision retains the submitted JSON values, unchanged document text, source references and a correction reason. Transport whitespace and key order are not retained; input hashes use canonical JSON. This is snapshot versioning: an unchanged document also receives a new snapshot-scoped version ID. No claim of deduplicated document storage is made.

## Review and correction

The coordinator explicitly accepts the four source links and administrative checklist. A separate clinician role then records an administrative review against the exact input, workflow implementation and assessment hashes. Neither review assesses medical content. Reviews are append-only and bound to one snapshot.

A correction creates one immutable successor, preserving the original input and reviews. Patient/referral identities cannot be changed through a correction. Every correction conservatively resets both reviews; no review automatically carries over. A superseded packet remains readable for audit but cannot be reviewed, replaced again or exported as current. The successor must complete both reviews independently. Row locks and a one-successor database constraint serialize corrections with completion/export. An export authorized before a correction remains a historical downloaded snapshot; the application cannot revoke a file already downloaded.

## API additions

All endpoints retain token authentication, fresh clinical organization/role checks, strict bounded JSON and no-store responses.

| Endpoint under /api/clinical/v1/ | Role and effect |
| --- | --- |
| POST workflows/ | Coordinator: import packet plus explicit evidence map |
| POST packets/{id}/revisions/ | Coordinator: successor with exact previous context and correction comment |
| POST packets/{id}/source-review/ | Coordinator: explicit source review with exact context and comment |
| POST packets/{id}/complete/ | Clinician: C2 requires coordinator review before completion |
| POST packets/{id}/export/ | Clinician: immutable, checksummed synthetic export after both reviews |

Mutation UUIDs support identical retries. Conflicting reuse fails. Export rechecks current context and permissions on every retry, stores one artifact per requester/packet/request UUID and returns the same artifact for a successful identical replay. Nothing is sent externally. Replaced snapshots cannot replay an export as current. Trusted database administrators can bypass ORM immutability; service checks detect input, review-context and artifact corruption, but this is not tamper-proof storage against a database administrator.

## Local browser setup

Run from the repository root with the existing Python environment and Node 24–26:

```powershell
npm ci --ignore-scripts --no-audit --no-fund
npm run build
python manage.py seed_clinical_browser --settings=support_agent.clinical_browser_settings
python manage.py runserver 127.0.0.1:8002 --noreload --settings=support_agent.clinical_browser_settings
```

Open http://127.0.0.1:8002/?lang=fa. The dedicated profile skips the application .env, blanks model credentials, uses an in-memory broker and writes only artifacts/clinical-browser.sqlite3. It exposes no support API and rejects non-loopback client addresses. Seed credentials are written to the ignored local artifacts/clinical-browser-credentials.json; never commit or share that file. Seeding again reuses existing examples and tokens, preserving local review history. This Django development server is not a deployment configuration.

Connect with the coordinator token. Select an example, inspect each original source, write a review note and explicitly acknowledge the exact version before accepting its source links. Examples with an unknown source require selecting the source document and saving a corrected version first. The source must contain the exact field value; citation offsets use Unicode code points, including Persian joiners and Japanese/astral characters.

Disconnect, connect with the clinician token and open the current corrected version. Inspect it, record the administrative review, select Prepare reviewed packet, then use the Download JSON snapshot link within 60 seconds. Prepare again if it expires. To test invalidation, return to the coordinator role and edit an attachment: the successor requires both reviews again; the historical version retains its reviews but offers no export. Already downloaded snapshots remain historical files. The [validation record](clinical-c2-validation.md) includes a real browser file save and checksum comparison.

The TypeScript boundary validates real Django responses, literal citation ranges, source/input/assessment hashes and matched export context. Tokens stay in tab memory; disconnect clears drafts and records. Language changes preserve drafts; explicit Discard edits abandons them. Mutations are disabled while drafts are unsaved or responses fail validation. Identical in-tab retries reuse request UUIDs. The six language interfaces are engineering fixtures, not evidence of human language quality or clinical validation. Arabic uses the versioned v2 packet contract; existing v1 packet/review fingerprints remain unchanged. See [language compatibility](multilingual-support.md#clinical-packet-compatibility).

## Verification and limits

Run npm test before Python tests to enable cross-runtime checks, then python manage.py test. The C2 serializer test checks 60 real API DTOs and intentional corruptions across six languages. PostgreSQL-only tests check row-lock behavior for source-review/export replays and competing corrections; SQLite cannot establish those properties.

See the [C2 validation record](clinical-c2-validation.md) and [source-specific reference](evidence/clinical-c2-v1/README.md). The source/review/revision API, prepared artifact and actual browser download have been verified with synthetic data.

Native browser downloads use a signed HttpOnly, SameSite=Strict cookie lasting 60 seconds, restricted to exactly one artifact URL and bound to the issuing API token. No API token appears in a URL. The download endpoint rechecks active membership, clinician role, original token, current packet/reviews and artifact integrity; it cannot authorize other clinical endpoints. A correction between preparation and download blocks the download. The UI requests deletion of the scoped cookie when clearing the prepared link or disconnecting; if cleanup cannot reach the server, the capability expires after one minute. The browser profile uses a new random signing secret per process, so restarts invalidate outstanding download capabilities. This is local synthetic delivery, not a patient-data access-management claim.

The API accepts structured synthetic input; the browser edits existing documents and field/source links. [C3](clinical-c3.md) adds local source suggestions and a mocked model-adapter seam; the runtime makes no model requests. It does not upload PDF/OCR files, add clinical recommendations, integrate registries or provide a FHIR export. Literal matching is not clinical source entailment. No reviewer-time, patient-benefit or cost-saving result has been measured.

Policy/source fingerprint changes invalidate existing review contexts and fail closed. This sandbox does not automatically migrate prior approvals across code/policy releases; a governed review-migration workflow remains operational work for C6. There is no real-patient deployment authorization.
