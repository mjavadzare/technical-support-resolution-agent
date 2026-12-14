# Technical Support Resolution Agent

A production-oriented project for investigating technical support tickets, proposing bounded recovery actions, and verifying the resulting system state.

The first workflow follows a CSV upload through a background report-generation job. The agent gathers evidence, distinguishes processing failures from queue delays and invalid input, and either proposes an approved retry, requests customer action, or escalates the case.

## Project status

**Phase 8: Docker operational candidate validated; hosted rollout deferred.** The [production bundle](docs/deployment-runbook.md) runs Gunicorn behind local TLS, with restricted PostgreSQL access, authenticated Redis, recurring recovery, real worker health and scoped operator provisioning/revocation. CI exercises an approved retry automatically and performs an actual fresh-database backup/restore. See [Phase 8 evidence and limits](docs/phase-8-validation.md). No hosting or paid model requests were made.

Phase 7's live/holdout gates remain open. A [frozen context study](docs/context-experiments.md) compares lossless JSON encoders and adds explicit token-cost accounting and paired live-report scorecards. The [published offline reference](evaluation/reports/context-json-v1/README.md) contains 45 cases and 270 compatible replays, with 0.80% fewer synthetic context bytes; it does not establish token or monetary savings. Production still uses legacy formatting. The rules reference remains 45/45. See [Phase 7 validation](docs/phase-7-validation.md) for measured results and open gates.

The Phase 6 English operator workspace at `/` provides scoped cases, evidence, separate approval/execution, verification proof, corrections, reply drafts and internal handoffs. Its [four-case demo](docs/operator-workspace.md) runs without model access. Hosted operations, corrected-upload linking, external message delivery, real model measurements and a real-user pilot remain open.

Start with the [operator demo](docs/operator-workspace.md), [local development guide](docs/local-development.md), or [API walkthrough](docs/api-walkthrough.md).

This project targets Applied AI Engineer and AI Software Engineer skills: tool use, evidence-grounded decisions, evaluation, backend integration, durable workflows, and production feedback.

## Specifications

| Document | Purpose |
| --- | --- |
| [Product specification](docs/product-spec.md) | Customer, scope, outcomes, and acceptance criteria |
| [Scenario specifications](docs/scenarios.md) | The three initial workflows and their failure cases |
| [CSV and report contract](docs/csv-report-contract.md) | Deterministic input validation, report calculation, and verification |
| [State and data model](docs/state-and-data.md) | Entities, transitions, concurrency, and invariants |
| [Tool contracts](docs/tool-contracts.md) | Agent tools, authorization, and execution rules |
| [Evaluation plan](docs/evaluation.md) | Ground truth, baselines, metrics, and release gates |
| [Roadmap and Phase 2 backlog](docs/roadmap.md) | Implementation order and completion criteria |
| [Architecture decision](docs/adr/0001-product-boundary.md) | Initial stack and product boundaries |
| [Investigator implementation decision](docs/adr/0002-bounded-investigator.md) | Model loop, persistence, replay, and orchestration tradeoff |
| [Approved recovery](docs/recovery.md) | Operator APIs, durable execution, outcome reconciliation and a demo without model access |
| [Operator workspace](docs/operator-workspace.md) | Browser workflow, free demo, human review and internal handoffs |
| [Operator interface decision](docs/adr/0003-operator-workspace.md) | Same-origin buildless UI, authentication boundary and append-only feedback |
| [Context and cost experiments](docs/context-experiments.md) | Offline replay, frozen criteria, per-call telemetry, usage accounting and live-report comparison |
| [Production runtime](docs/production-runtime.md) | Security, token access, logging, maintenance and health boundaries |
| [Docker operational runbook](docs/deployment-runbook.md) | Local TLS, release/rollback, backup/restore and CI reproduction |

## Machine-readable decision contract

[Investigation result JSON Schema](contracts/investigation-result.schema.json) describes the structured result of an investigation. [Examples](contracts/examples/) illustrate an action proposal, a queue escalation, a request for customer action, and a verified resolution.

The examples are authored specification fixtures. They are not outputs from a deployed agent. Schema validity alone does not establish that evidence exists, an action is authorized, or a report is correct; the backend must verify those facts.

## First release boundary

- One CSV-to-report workflow, with multiple isolated demo organizations.
- A single investigating agent with bounded, typed tools.
- Operator approval for every retry during the initial pilot.
- Draft customer replies reviewed by an operator.
- Resolution based on verified job and artifact state.
- Versioned evaluation cases and recorded model, tool, latency, and cost information.

The [roadmap](docs/roadmap.md) separates implementation milestones from deployment, real-user validation, and portfolio publication.
