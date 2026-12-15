# C3 engineering validation

C3 is implemented for bounded synthetic administrative text. The browser/API uses local retrieval and an explicit-label baseline; the OpenAI adapter is tested with injected SDK mock responses. Live model quality and clinical source entailment remain unmeasured.

| Check | Result |
| --- | --- |
| Local Python suite | 309 tests pass; 15 PostgreSQL-only checks skipped on SQLite |
| PostgreSQL CI | 309 tests pass, including concurrent identical extraction requests |
| Node / TypeScript | 11 tests pass; strict typecheck and deterministic bundle comparison pass |
| Real extraction API/TypeScript boundary | 42 cases across six languages, including rehashed source/value/context corruption |
| Existing C2 API/TypeScript boundary | 60 cases across six languages remain valid |
| Disposable C3 demo | 92 checks across six languages; original preservation, explicit correction, both role reviews and verified export |
| Existing C1 demo | 18 authored cases and 203 checks remain supported |
| Production container | 43 checks, including a disabled C3 route, real-worker language profiles and backup/restore |
| Mocked model failure handling | Timeout, refusal, incomplete response, malformed JSON and upstream failure abstain without echoing private exception text |
| Source guard failures | Unsupported values, false offsets, unknown chunks, patient changes, injected actions, conflicting labels and retrieval overflow cannot become usable proposals |

The measured implementation source is 28d66a514a2506c5da638a9123c2b0c8263daf04; [its exact CI run](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49513141312) covers PostgreSQL and both container jobs. Reports and normalized checksums are preserved in [the C3 reference](evidence/clinical-c3-v1/README.md).

The final browser correction/fallback workflow was exercised at 8c5d16e52ea887a75602e0abb2bae9fbe6a95fc0; a subsequent display follow-up at the measured implementation source verified that unchanged proposals cannot be staged and ISO dates/identifiers retain LTR ordering within Arabic RTL. The browser record keeps these source revisions distinct.

Arabic fields began null with null citations. Extraction produced four literal-source proposals. Staging preserved values/notes across Persian/Arabic switching; Discard returned to the saved unknowns. Explicit saving created revision 2 with the exact proposal citations, unchanged source documents and no automatic review. An existing reviewed unlabelled example returned manual-review/unknown proposals and disabled staging while preserving both prior reviews. Persian source/staging/correction was also exercised during development; the preserved final workflow record is the Arabic case.

All browser records belong to a fictional automated QA organization. No real clinician participated or participant feedback was submitted. C3 did not repeat native file delivery; the C3 demo verifies reviewed export-body integrity, and earlier [C2](evidence/clinical-c2-v1/README.md) / [Arabic](evidence/arabic-v1/README.md) references preserve actual native downloads.

No model API or hosting spend was required. Mock requests and labelled examples are engineering acceptance, not a medical benchmark, retrieval-quality study, live model comparison, measured time saving or patient benefit. C4 needs a separately designed rubric/dataset before such claims.

Reproduce the [C3 implementation](clinical-c3.md#reproduction) from a clean commit with a fresh output directory. The clinical profile skips .env, uses a disposable database, blocks network connections and exports no credentials.
