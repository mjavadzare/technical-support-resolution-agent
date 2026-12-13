# ADR 0002: a small persisted investigation loop

Status: accepted for Phase 4. Supersedes ADR 0001's intended LangGraph adoption for this milestone.

## Context

The simulator already owns durable tickets, evidence and verification in Django. The first agent needs one bounded tool loop and a terminal decision. No agent needs to transfer work to another agent or resume a multi-step recovery side effect during Phase 4. A second checkpoint store would introduce another consistency boundary before there is a workflow requiring it.

## Decision

Use the official OpenAI Python SDK behind a small Responses API adapter and keep the bounded loop framework-independent. Both the application service and evaluation candidate use that loop. The live service additionally exposes proposal tools and validates final decisions against current business state. The evaluation candidate exposes observation tools only so the original recommendation oracle and rules baseline remain comparable.

Django owns the run claim, deadline, model-call attempts, evidence, actions and terminal result. Network I/O occurs outside database transactions. One active run per ticket is enforced by a database constraint. A delivered task claims a pending run once; re-delivery of a running or completed task does not replay model requests. Pending rows can be republished. Interrupted running rows fail after their deadline and require a new investigation rather than automatic paid replay.

The adapter uses strict function schemas, one function at a time, explicit output bounds, no SDK retry, and `store=false`. Encrypted reasoning items can be carried in memory between Responses calls; they are not persisted in application traces. The backend validates citations, proposal eligibility and report verification independently of model prose. Customer replies remain untrusted drafts for operator review.

## Consequences

The loop is inspectable and can be tested without a model account. The design intentionally does not resume an interrupted model conversation. Usage for an interrupted provider request can remain unknown; no zero-cost claim follows from missing usage. A new operator request can incur new charges and is a new run.

Revisit LangGraph when demonstrated branching, resumable reasoning, or multiple checkpoints justify its operational cost. Approval and retry execution remain control-service operations in Phase 5 regardless of the orchestration library.

## API references

Reviewed 2026-12-13: [function calling](https://developers.openai.com/api/docs/guides/function-calling) and [Responses state/context](https://developers.openai.com/api/docs/guides/migrate-to-responses). These establish the integration shape; mocked requests do not establish account/model availability.
