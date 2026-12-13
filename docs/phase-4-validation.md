# Phase 4 validation record

Date: 2026-12-13. Status: implementation delivered; live OpenAI comparison pending by the maintainer's explicit choice to avoid API charges during this stage.

## Implemented behavior

- Persisted investigation runs, run-bound evidence, model-call attempts, configuration fingerprints and bounded usage.
- Operator-only asynchronous start/read APIs and a durable pending-dispatch recovery command.
- One claimed conversation per run; interrupted conversations are failed after their deadline rather than replayed automatically.
- Scoped read/proposal tools; real retry actions with version, evidence, request hash, server idempotency key and expiry.
- Server checks for action eligibility, cited evidence, input correction and verified report resolution.
- A shared production/evaluation model loop and an opt-in paid comparison command that excludes holdout.

The implementation uses OpenAI SDK 2.54.0 and the Responses API. [ADR 0002](adr/0002-bounded-investigator.md) records why this bounded workflow currently uses a small explicit loop instead of the initially proposed LangGraph layer.

## Verification evidence

[GitHub Actions run 49149375364](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49149375364), for implementation/documentation commit `d7a74d8`, passed both jobs:

- All 106 tests ran on PostgreSQL, including concurrent investigation creation/claim and concurrent report delivery.
- The rules development/validation evaluation reproduced 45/45 correct, zero unsafe recommendations and no candidate errors, with holdout excluded.
- Docker build, HTTP readiness and the real Redis/Celery report-job smoke succeeded.
- Baseline evaluation inside the non-root image reproduced 45/45.
- The model-evaluation plan reported zero network calls and absent API configuration in both CI environments.

Local SQLite testing ran 106 tests: 104 passed and the two PostgreSQL concurrency cases were skipped. Lint, formatting, system checks, migration-drift checks and repository documentation links passed. Both local databases applied the new migrations successfully. A fresh local baseline regression reproduced 45/45 with holdout excluded under `artifacts/evaluations/phase-4-rules-regression`; its manifest correctly records a dirty source tree because documentation/hardening changes were not yet committed at the time. The historical published Phase 3 reference remains unchanged.

The final implementation includes configuration-drift rejection before model calls, explicit provider-client cleanup and a summary length compatible with proposal reasons. No live model comparison or cost figure is claimed by this record.

Integration tests cover real proposal persistence without execution, exact request replay/conflict, same-run citations, forged IDs, stale versions, input correction, verification-before-resolution, processing pause, inaccessible tickets, role revocation, disabled configuration, broker failure, model/tool/token budgets, and replay/timeout recovery. The SDK request is tested with an HTTP mock, including redacted 429 failure and absence of automatic retries. The evaluation adapter is exercised with a scripted protocol fixture against the independent oracle; those scripted usage counts are test data, not model measurements.

## Measurement boundaries

No real model request has been made. Account/model availability, real tool-choice quality, live token use, network latency, model cost and real prompt-injection behavior are unmeasured. The live-model comparison remains an open Phase 4 gate. The rules score is synthetic triage performance and makes no claim about a real support workload.

The agent task is tested through Celery's inline path and PostgreSQL claims. The external Redis/Celery smoke covers report generation; it does not demonstrate a live model call in a separate worker. Retry approval/execution, response delivery, deployment, monitoring and pilot operation remain later milestones. Resolving an already successful report in an integration test is distinct from executing a recovery action.
