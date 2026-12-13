# Phase 5 validation record

Date: 2026-12-13. Approved retry, durable recovery and verified resolution are implemented. Live model evaluation remains an independent open Phase 4 gate; no model API charges were incurred.

## Implemented and checked

- Immutable operator approval/rejection bound to request hash, job version and expiry.
- Current caller/approver authorization and first-execution eligibility checks.
- Atomic action execution, new attempt, job pointer/version, and dispatch intent.
- Reconciliation before replay-time version/expiry checks, preserving one attempt per action.
- Post-processing verification with action-linked proof before ticket resolution.
- Durable recovery for broker/process interruptions, bounded republication and unknown outcomes.
- Operator-only read/review/execute APIs and a token-authenticated synthetic demo without model access.

## Integration verification

[GitHub Actions run 49152559974](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49152559974), for implementation/documentation commit `0063095`, passed both jobs:

- All 145 tests ran on PostgreSQL, including all five row-lock/concurrency tests. Recovery checks cover concurrent and conflicting reviews, simultaneous execution and duplicate worker delivery.
- Docker built the non-root image and passed HTTP readiness and the original report-job smoke.
- The real Redis/Celery recovery smoke reported one approved retry, one verified resolution, exactly two attempts in total and zero additional attempts from response replay. Its decision was labeled synthetic and it made zero model calls.
- The rules baseline reproduced 45/45 correct decisions with zero unsafe recommendations or candidate errors, both in the isolated test environment and inside Docker. Holdout was not consumed.
- Both environments ran the model-evaluation plan with API configuration absent and zero network calls.

The local suite ran 145 tests: 140 passed and the five PostgreSQL row-lock tests were skipped on SQLite. The prepared-demo test verifies token-authenticated HTTP review and execution without a configured model, and checks that its token is not printed. Lint, formatting, system checks, migration-drift checks and repository documentation links passed. Both local databases applied the new migrations successfully.

A fresh local rules regression under `artifacts/evaluations/phase-5-rules-regression` also reproduced 45/45 with holdout excluded; its manifest records that documentation changes were uncommitted at that time. An inline recovery smoke in the normal local application database independently completed the same two-attempt recovery without model requests. The historical Phase 3 published rules reference remains unchanged. Triage evaluation and executed-recovery smoke metrics remain separate.

## Boundaries

The control-plane proposal used by the smoke/demo is synthetic and explicitly labeled. Its report calculation, approval policy, task publication, retry attempt, backend verification and API authorization are real implementation paths. These are integration checks, not a model benchmark or a production pilot.

The recovery task can repeat pure CSV calculation after a crash. Database constraints and locks prevent an extra committed retry attempt or artifact; the implementation does not promise exactly-once arbitrary external side effects. Unknown outcomes are escalated and retained. Scheduling recovery, cancellation, monitoring and deployment hardening remain later operational work.
