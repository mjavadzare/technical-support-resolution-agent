# C2: Traceable synthetic referral workflow

This workflow adds immutable packet snapshots to C1. It is a local synthetic sandbox, with no model calls, hospital writes or medical verification. The original C1 contract and CLI demonstration remain supported; C1 packets cannot use C2 exports.

## Snapshot and source contract

Each C2 packet contains the original structured input and a source map for four administrative fields: patient identifier, referrer, receiving service and authored date. A citation identifies a document by its complete canonical SHA-256 and a half-open Unicode code-point range in its text. The literal substring must equal the field value and the document must declare the same synthetic patient. Null citations remain explicit unknowns and block source review. This proves exact attribution, not semantic entailment or clinical correctness. Document metadata is submitted input, never inferred clinical fact.

Document version IDs combine the immutable packet UUID and document ID. The source manifest also records the snapshot revision, canonical document hash and JSON pointer. Each revision retains complete input bytes as canonical JSON values, source references and a correction reason. This is snapshot versioning: an unchanged document also receives a new snapshot-scoped version ID. No claim of deduplicated document storage is made.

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

Browser setup, verification results and remaining limits will be recorded when the C2 interface is completed.
