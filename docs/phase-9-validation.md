# Phase 9: self-test readiness, participant results pending

Validation date: 2026-12-14. The maintainer is the only available participant. The [self-pilot-v1 plan](self-pilot.md) was recorded before collecting participant results. This release prepares an authored local self-test, not an external-user pilot or a production-proven/model-quality claim. Paid APIs and hosting remain deferred.

## Implemented behavior

- S03 corrected CSVs preserve original bytes, hash and failed attempt. An authorized customer/operator attaches a new job to the same ticket; the original requester remains the owner.
- A request UUID plus input hash/context makes lost-response replay reuse the same job. Changed requests conflict. Versions increase across input lineage; old findings, observations and unexecuted proposals cannot become current evidence by accident.
- One durable original attempt, dispatch intent and reconciliation deadline survive broker/worker interruption. Unknown outcomes suspend redispatch and block new corrections/reviews/investigations. Late terminal results are reconciled without creating a replacement job.
- The existing independent report verifier checks identity, immutable input, schema and deterministic content. Only a passing report resolves the replacement. Invalid new input returns to waiting; other failures escalate.
- English operator UI supports corrected-file upload, a downloadable authored sample, input history, verification and private self-test progress/feedback. A token and private fields are cleared on disconnect.
- Preparation creates fresh scoped access and an isolated authored case without a model request or participant feedback. Existing credential/report files cannot be overwritten. The setup review is excluded from participant measurements.
- Feedback belongs only to the declared operator, is version-bound and immutable, and captures actual counts. Completed requires verification plus a new participant review; blocked feedback is accepted without success. Identical replay is safe.
- Shareable exports exclude free-text notes, usernames, credentials, CSV rows and ticket IDs. Automated acceptance sessions always report `participant_evidence: false`. Elapsed time includes idle time and is not a latency benchmark.

## Verification

Workflow commit `2f7c6aa844347959179dc998ff9a4c213d80b9dd` passed [CI run 49241819828](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49241819828). The complete runtime/UI/session implementation `3020eef57623719da22297bda5c86f730d454349` passed [CI run 49244032450](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49244032450). This record is a subsequent documentation-only commit.

| Check | Observed result |
| --- | --- |
| Local Django suite | 220 tests, no failures; 10 PostgreSQL-specific skips |
| PostgreSQL suite | 220 tests passed, including simultaneous same-request replay and competing corrections without a fork |
| Static/configuration checks | Ruff lint/format, JavaScript syntax, Django checks and migration drift passed |
| Development Compose | Real worker report scenarios, approved retry/replay, operator shell/assets and offline evaluation passed |
| Production Compose | 33 checks passed through trusted local TLS, restricted PostgreSQL, authenticated Redis and separate worker/maintenance services |
| Corrected upload over TLS | One new job, independently verified report, preserved previous-job lineage and replay returning the same job |
| Feedback/export contract over TLS | Scoped current-input review, automated-labeled session feedback, zero model calls and sanitized summary claiming no participant evidence |
| Backup/restore | Actual fresh-database restore preserved complete business/auth digest and counts, including new lineage/session records; restored report verified; corrupt/active targets refused |
| Existing evaluation | Rules baseline 45/45 on development/validation; context checks passed; holdout untouched; no model API requests |
| Browser acceptance, separate QA fixtures | Login, collect/inspect missing-column evidence, actual file-chooser upload, resolved case with passed checks/history, saved operator review, completed feedback submission and private DOM/form clearing after disconnect |

After the maintainer explicitly asked the agent to perform the test, a fresh `automated_acceptance` session completed the full browser workflow against release `97395ba08c02cc2cd29866e55d13e5b071c0fd45`. Premature completed feedback was rejected; after correction/review, the old feedback context was rejected while preserving the draft. Loading current context allowed the final submission and the UI displayed `Feedback recorded: completed`. The fixture rating was explicitly labeled a test value, not a usability assessment. No browser action used the maintainer's participant session, and none of these checks counts as participant feedback.

Independent database checks confirmed one replacement, preserved original invalid bytes, a passed verification, a three-row report totaling 30.00, a new automated operator review, persisted completed QA feedback and zero model calls. The sanitized QA summary reported `participant_evidence: false` and excluded notes/credentials. The maintainer's separate session still had no replacement or submitted feedback. These are local inline browser results; real-worker behavior remains separately established by the Docker/CI checks above. No application code changed during this additional browser acceptance run.

Unit/integration cases also cover authorization and foreign principals, unchanged/oversize/conflicting uploads, invalid-then-valid correction, active investigations, broker outage, completion before reconciliation, unknown/late outcome, corrupted artifacts, atomic rollback, bounded read-only history, stale review and private immutable pilot results. Migrations 0009/0010 were applied to both local application and isolated evaluation databases.

Only the sanitized `production-readiness-3020eef57623719da22297bda5c86f730d454349` report is uploaded by the production job, for 14 days. It records `production_checks=33`, `model_requests=0`, `backup_restore=passed`. Raw tokens, local private feedback, dumps and environment files are excluded.

## Gates still open

The maintainer must actually perform the self-test and submit completed or blocked feedback. Then one concrete observation must be connected to an implementation commit, a regression check and a fresh participant retest. Merely preparing a session, submitting an automated rating or passing CI does not complete that feedback-to-release cycle.

External-user observation, hosted operations, organizational identity integration, external handoff/message delivery, live model quality/token/cost measurements and independent holdout evaluation remain separate deferred gates. One maintainer using an authored fixture does not establish adoption or general usability. There is no measured production reliability or performance claim.

Schema changes add lineage/session tables without deleting existing input/history. Deploy all services at the same release and apply migrations before enabling corrected uploads. Do not roll back to code without replacement reconciliation while a replacement is unfinished/unknown; first reconcile or preserve its state and select a compatible release using the [deployment runbook](deployment-runbook.md).
