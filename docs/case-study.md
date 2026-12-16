# Case study: making a support action verifiable

Resolve is an open-source technical support automation and bounded clinical workflow system. It models technical support for a CSV-to-report service. The engineering question is concrete: how can an agent help investigate a failure while the application reliably controls what happens next?

There is no customer deployment or demonstrated demand behind the authored simulator. Development was constrained to zero paid model calls and no hosted infrastructure. The work therefore establishes workflow correctness, evaluation instrumentation and operational container behavior; it does not establish an LLM's usefulness or production adoption.

## From symptom to verified result

A missing report can mean a transient dependency failure, a queue delay, invalid input or a successful job whose artifact still needs checking. Resolve exposes scoped observations and curated runbooks, permits a bounded agent to cite evidence and propose a retry, and requires the backend to enforce eligibility and operator approval. Corrected CSVs create a new job under the same ticket, preserving the original input. The ticket closes only after an independent verifier accepts the current report.

The project includes an English operator interface, append-only reviews, typed tool contracts, persisted model-call attempts, deterministic evaluation, durable queue intent, reconciliation and a local production Docker bundle. Customer replies and handoffs remain drafts/internal records.

## Measured evidence

Each result below has a defined population and execution mode. The historical evaluation references are separate from the current application suite.

| Result | Population and method | Source / practical limit |
| --- | --- | --- |
| 45/45 correct rules decisions | Authored development + validation cases, 30 + 15, deterministic recommendation oracle | [Raw reference](../evaluation/reports/rules-v1-dev-validation.json); not LLM accuracy, external distribution or holdout |
| 270 compatible context replays, zero semantic changes | 45 known cases × 3 paired trials × 2 encoders | [Raw study](../evaluation/reports/context-json-v1/summary.json); scripted protocol/encoding compatibility |
| 0.80% fewer cumulative synthetic context bytes | 3,436,056 to 3,408,447 bytes across the controlled study | Same [study](../evaluation/reports/context-json-v1/summary.json); token/currency/inference savings remain unknown; production encoder not promoted |
| One verified approved retry; replay adds zero attempts | Authored transient failure, synthetic decision, real approval/execution services; two attempts total | [Committed showcase reference](evidence/showcase-v1/README.md); disposable SQLite/inline, not a model decision |
| One corrected job; replay adds zero jobs | Authored invalid-to-valid CSV, preserved original bytes, three-row report totaling 30.00 | Same [reference](evidence/showcase-v1/report.json); in-process authenticated API, not an HTTP/load test |
| 33 production-container acceptance checks | Trusted local TLS, separate Redis/Celery, restricted PostgreSQL, recovery, revocation and actual fresh-database restore | [Phase 9 validation](phase-9-validation.md); hosted traffic, reliability and SLOs unmeasured |
| Complete browser QA workflow | Authored automated session: upload, verification, review, premature/stale feedback guards and completed feedback | [Browser record](phase-9-validation.md); explicitly not participant usability feedback |

The historical showcase baseline passed **222 tests on PostgreSQL** (subsequently expanded to 400 PostgreSQL tests + 11 Node tests across C1 to C7, security and DevSecOps checks). Concurrency and actual container behavior are established by the linked release CI, not inferred from SQLite. Versioned showcase artifacts are preserved in [showcase evidence](evidence/showcase-v1/README.md).

## Engineering decisions worth reviewing

**Keep authority in the application.** Typed tool schemas constrain requests; they do not authorize an action. Fresh ownership, evidence, hash/version, expiry and failure-class checks guard proposals and execution. The model cannot approve itself, fabricate a stored evidence reference or resolve a ticket by writing convincing prose.

**Make uncertainty persistent.** A lost response is not permission to repeat an action. Execution and replacement records bind one attempt and deadline. A timed-out unknown outcome suspends dispatch and escalates; late evidence can still reconcile it. Queue publication is recoverable without pretending it is atomic with the database.

**Evaluate the cheaper alternative first.** The deterministic baseline performs perfectly on the known authored set. That is a reason to demand evidence of added model value, not to attribute its score to an agent. The holdout is deliberately unused. The next comparison needs actual model calls, fixed settings, broader cases and measured error/cost tradeoffs.

**Separate context bytes from model savings.** The encoding experiment proves compatibility and a small byte reduction. It does not prove reduced tokens, latency or dollars. Actual usage, cached input, explicit price snapshots and paired quality gates are instrumented for a future live experiment.

**Provide a reproducible entry point.** The showcase forces disposable storage and disables external services/model access even when the shell has application credentials configured. It exports only bounded authored-workflow evidence; integration tests check isolation, expected results and overwrite refusal. Docker CI exercises the transport/concurrency/operations that this free local path cannot.

## What would change the conclusion

The project becomes stronger when actual users reveal a workflow problem, a change addresses it and a fresh retest documents the result. That feedback-to-release cycle is still pending. Broader out-of-distribution data and paid model measurements are needed before claiming agent quality or model savings. Hosting, identity integration, alert routing, off-host encrypted retention and observed recovery need a deployment decision and real operation.

Repository publication, license choice and a recorded public demo are also pending. This package supports an authorized technical review today. It should be presented as a production-oriented, tested engineering project, with its actual measured scope stated explicitly.
