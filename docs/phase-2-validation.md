# Phase 2 validation record

Date: 2026-12-13. Implementation commit: `dc0a6aa`.

## Implemented

- Django/DRF application with authenticated, organization-scoped uploads and observations.
- Exact CSV validation and report calculation, with immutable input hashes.
- Job/attempt state, one-active-attempt constraints, and durable dispatch intent.
- Redelivery-safe terminal persistence for pure report processing.
- Independent artifact, ownership, input identity, schema, and content verification.
- Controlled transient-dependency, held-queue, and invalid-input scenarios.
- Bounded job events, scoped runbook search, and persisted evidence.
- Two-organization demo seed and inline/real-broker smoke commands.

## Local checks

On Windows with Python 3.13.9 and SQLite, the Django suite ran 53 tests: 52 passed and the PostgreSQL-only concurrency case was skipped. Ruff lint, format checks, Django system checks, and migration drift checks passed. Fresh migrations, repeatable demo seeding, and the inline smoke command also passed.

Inline smoke reported one verified report, two typed failures, and one deliberately held job. These are simulator acceptance checks, not model or production performance measurements.

## GitHub Actions

[Simulator checks run](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49140439194) verified the implementation on a fresh Linux checkout:

- `postgres-tests`: dependency installation, lint, formatting, system checks, migration drift, and the complete test suite on PostgreSQL succeeded. The PostgreSQL concurrent-delivery test ran successfully.
- `compose-smoke`: built the non-root image, started PostgreSQL, Redis, Django and Celery, checked HTTP readiness, and ran the real-broker smoke successfully.
- The real-broker result was `verified_reports=1`, `typed_failures=2`, `held_jobs=1`, with `mode=broker`.

Docker was not installed on the local Windows host. The container/worker evidence comes from CI, not a local Docker execution.

## Remaining scope

The observation layer currently binds evidence to a principal, ticket, and job version. Investigation-run identity and agent budgets are Phase 4 work. Proposals, operator approvals, retries, customer replacement uploads, and ticket-resolution transitions are later workflow capabilities; their contract definitions do not imply implemented endpoints.

The simulator stores bounded inputs and JSON artifacts in PostgreSQL (SQLite for inline development). An external artifact store, production authentication, distributed throttling, automatic outbox scheduling, deployment hardening, and operational recovery policies remain later decisions.

Phase 3 will introduce the versioned scenario dataset, held-out split, independent grading oracle, and rules baseline. No LLM is required to run the current simulator.
