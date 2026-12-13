# ADR 0001: a bounded support workflow with independently verified outcomes

Status: accepted as the initial implementation direction; revisit when pilot evidence warrants it.

Phase 4 update: [ADR 0002](0002-bounded-investigator.md) supersedes the intended LangGraph adoption for the initial bounded investigation loop. The product and control-service boundaries below remain applicable.

## Context

The project should demonstrate Applied AI and AI Software Engineering through a complete workflow. The maintainer has Python, Django, Celery, ML, and token-efficiency experience. A narrowly defined product allows investigation quality, recovery correctness, and engineering tradeoffs to be inspected independently.

## Decision

Start with a CSV-to-report SaaS simulator and the three scenarios in the product specification. Use Django/DRF for application APIs and authorization, PostgreSQL for durable business state, and Celery/Redis for background report jobs. LangGraph is the intended agent orchestration layer once the simulator and evaluation baseline exist. Exact versions and persistence configuration will be pinned during implementation after checking the relevant official documentation.

The application database owns tickets, jobs, actions, approvals, and verification. Agent checkpoints track investigation execution; they do not replace business records or prove a side effect occurred. Celery runs product work; it does not determine model policy. Keep model integration behind a small adapter so evaluations can identify the actual model and settings.

Use one investigating agent initially. Tools expose bounded business operations. All initial retry actions require operator approval and server-side eligibility checks. Customer replies are reviewed drafts. A deterministic verifier, independent of the model, authorizes a resolved state.

Use curated runbooks and structured queries first. Evaluate retrieval complexity, additional agents, and model routing as explicit experiments when failure evidence justifies them.

## Consequences

The initial system has a small number of integrations and a fully observable environment. This supports reproducible comparisons and a clear ownership boundary between model decisions and application policy.

The simulator does not establish demand or performance in a customer's production environment. A real-user pilot remains a separate milestone. Stateful recovery across the database, queue, and artifact store requires explicit failure tests and reconciliation; the design does not claim universal exactly-once execution.

Review this decision if users need different workflows, a runbook-only baseline already meets their needs, or observed failures justify a different orchestration or retrieval design.
