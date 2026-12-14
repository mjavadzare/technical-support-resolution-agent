# C1 validation, 2026-12-14

Implemented source: `43edc32d132b68ebaf678340c6f4b7f9f0c61382`. This milestone adds a separate synthetic clinical domain/API and an administrative data-ingestion foundation. It does not add a clinical browser interface, medical interpretation or patient deployment.

## Measured checks

| Boundary | Evidence |
| --- | --- |
| Domain contract | Local strict JSON Schema; synthetic namespaces/classification; bounded UTF-8 inputs; duplicate keys, nonfinite values, unexpected fields and control characters rejected |
| Unknown and mismatched subjects | Nulls preserved; source pointers identify conflicts; incomplete packets cannot be administratively completed even by a clinician-role principal |
| Permissions | Separate organizations and clinical membership; coordinator/clinician capabilities; support-only and cross-organization access denied; inactive/revoked principals rechecked |
| Review consistency | Input, version and assessment hashes bound to explicit administrative review; policy changes and tampered input fail closed; archived review cannot be rewritten |
| Durable invariants | Import replay reuses one immutable packet; completion replay reuses one review/version transition; PostgreSQL concurrent import/completion tests pass |
| Pipeline provenance | Per-text source hashes, byte counts, modality/language and pointers; schema/checklist/pipeline fingerprints; administrative quality counters |
| Isolation | Demo overrides inherited application/model/broker settings, never reads .env, uses SQLite :memory: and blocks network connection/DNS operations; a canary application file is preserved |
| Multilingual contract | 15 authored examples across en/fa/nl/de/ja; localized issue/error messages; report generated in Persian and English; no human linguistic-quality inference |
| Production boundary | Clinical API is disabled in ordinary profiles; real production-container request returns 404 |

Local validation: **278 Python tests**, with 12 PostgreSQL-only skips on SQLite; Ruff lint/format, Django system checks and migration-drift checks passed. The full suite includes 26 clinical tests. No frontend source changed in this milestone.

[CI run 49301003905](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49301003905) passed all three jobs at the source above: PostgreSQL suite (**278 tests**, including clinical concurrency), development Compose and production Docker (**40 checks**, including the closed clinical endpoint, real worker, TLS and backup/restore). Existing strict TypeScript/build equality and 8 Node tests also passed. The isolated clinical demo passed **171 acceptance checks** on **15 synthetic examples** with zero model/network calls. Support rules evaluation remained 45/45 on authored known splits; holdout was not executed.

## Reference and reproducibility

The [C1 reference](evidence/clinical-c1-v1/README.md) stores unedited English outputs from a clean local run plus file hashes. A Persian report is available under ignored local artifacts. CI separately reproduces the demo and archives its own result with limited retention. Local and CI evidence share the source revision; byte-identical environment reports are not assumed.

Five complete examples received an **automated synthetic administrative review**; ten examples with unknown/mismatched metadata were blocked. These 171 checks are related acceptance assertions, not independent clinical trials, medical-quality results or participant reviews. No API keys, tokens, real patient records, stakeholder feedback or clinical outcome measures were added to the reference.

The previous support/self-test data was not used: the C1 command runs in its own disposable database. Existing support evidence remains historical and unchanged. [C1 reproduction/API documentation](clinical-c1.md) and [TU/e infrastructure mapping](clinical-data-infrastructure.md) state the implemented behavior and later-phase gaps.
