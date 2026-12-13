# Technical Support Resolution Agent

A production-oriented project for investigating technical support tickets, proposing bounded recovery actions, and verifying the resulting system state.

The first workflow follows a CSV upload through a background report-generation job. The agent gathers evidence, distinguishes processing failures from queue delays and invalid input, and either proposes an approved retry, requests customer action, or escalates the case.

## Project status

**Phase 3 complete: evaluation dataset and rules baseline.** The simulator has a versioned 60-case dataset, an independent oracle, a bounded rules policy, and archived evaluation reports. PostgreSQL tests and evaluation inside Docker passed in CI. See [the reference baseline](evaluation/reports/rules-v1-dev-validation.json), [validation record](docs/phase-3-validation.md), and [evaluation guide](docs/evaluation-runbook.md). The LLM investigator begins in Phase 4; production deployment and measured agent benchmarks remain later milestones.

Start with the [local development guide](docs/local-development.md) or the [API walkthrough](docs/api-walkthrough.md).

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
