# Phase 6 validation record

Date: 2026-12-13. The operator workspace and append-only human review workflow are implemented. No paid model requests were made.

## Automated local checks

- The local full suite ran 159 Django tests: 152 passed on SQLite and seven PostgreSQL row-lock/concurrency cases were skipped. Two additional access/verified-terminal regression cases subsequently passed in the focused 12-test operator suite. New checks cover private read-only projections, scope, pagination/citation targeting, exact review replay, stale versions, role revocation, immutable model output, approval invalidation, actual-validator requirements and active-execution/investigation guards.
- Browser shell headers and static-asset discovery are checked. The four-case demo is exercised without a model, with credentials written only to an ignored file and excluded from stdout.
- Ruff lint/format, Django system checks, migration-drift checks and JavaScript syntax validation passed. Both local databases applied migration 0006.
- A fresh isolated rules run under `artifacts/phase-6-baseline` reproduced 45/45 development/validation decisions with zero unsafe recommendations or candidate errors. Holdout was not consumed. The historical published reference remains unchanged.
- The model-evaluation plan reported absent API/model configuration and zero network calls.

## Manual browser checks

The local Django server ran with simulator and inline task execution enabled; the model was unconfigured. The following interactions were checked in the browser against actual APIs:

- Operator-token connection, scoped queue, disabled model action and inspection of the synthetic fixture label.
- Approval persisted as `authorized` before a separate execute click. The retry produced attempt 2, a successful report, persisted verification proof and `resolved`; the organization count changed to one verified resolution.
- Invalid CSV review retained typed fields while explicit evidence collection refreshed the case. Saving the correction recorded its reason/draft and changed the ticket to `waiting_on_customer`.
- A queued case recorded a named internal handoff and changed to `escalated`, with no retry and no external communication.
- Desktop and narrow/mobile layouts were inspected using viewport overrides; the narrow layout had equal document/content widths and no horizontal overflow. These are manual browser checks, not an automated browser test suite.

- After reloading the final implementation, an invalid token showed the authentication error, and reloading a connected page returned to the access form. A real proposal citation opened its stored runbook observation. An unsaved review reason and its keyboard focus survived multiple unchanged polls; the browser console had no errors or warnings during this final check. Disconnect returned to the access form and cleared the token field, private finding/history content and unsaved reason field.
- A screenshot of successful recovery and backend verification was saved locally to ignored `artifacts/operator-dashboard.png`; it contains synthetic demo data and no token. Temporary viewport overrides were reset.

## PostgreSQL and real-worker integration

[GitHub Actions run 49158774995](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49158774995) passed both jobs for acceptance commit `464a64d`, including both additional access/verified-terminal regression cases. The initial implementation run for `011450c` also passed:

- All 161 tests passed on PostgreSQL, including seven concurrency cases. The two new concurrency cases verify one feedback record for simultaneous request replays and mutual exclusion between a human correction and approved execution.
- Docker built the existing non-root image and served the operator shell, JavaScript and CSS over HTTP. The shell's no-store header was checked.
- The original report smoke and real Redis/Celery approved-recovery smoke passed. Recovery reported one approved retry, one verified resolution, two total attempts, zero extra attempts from replay, and zero model calls.
- The rules baseline remained 45/45 in both the PostgreSQL test environment and Docker, with zero unsafe recommendations/candidate errors and unused holdout. Model-evaluation plans reported zero network calls.

## Limits and open gates

The demo proposal is synthetic. Its backend approval, job processing and verification are real service paths. No LLM quality, latency advantage, token saving, production reliability or adoption claim follows from these checks. Live model comparison remains the maintainer-deferred Phase 4 gate.

Human corrections and handoffs satisfy the Phase 6 operator review workflow. Customer-message delivery, actual handoff integrations and S03 replacement-upload linking remain unimplemented. The UI can request a corrected upload and preserve a draft; it cannot complete that upload lifecycle. The current token UI, development static serving and inline demo do not satisfy Phase 8 production deployment gates.
