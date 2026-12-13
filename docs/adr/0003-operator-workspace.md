# ADR 0003: Keep the first operator interface in the Django service

Status: accepted for the simulator and initial operator workflow, 2026-12-13.

## Context

The approval and recovery backend already enforces tenant scope, immutable proposals, optimistic versions, durable dispatch and independent report verification. The next milestone needs an inspectable operator product without adding a second deployment, frontend package supply chain or cross-origin authentication surface. Development and tests must remain usable without paid model calls.

## Decision

Serve a buildless English HTML/CSS/JavaScript workspace from Django templates and staticfiles. The interface uses same-origin token-authenticated APIs. Tokens stay in tab memory and are cleared on disconnect/reload. A strict CSP allows only same-origin resources and connections; customer/model/tool text is inserted with `textContent`.

Add bounded operator projections rather than polling the existing observation APIs, because those tools intentionally create audit evidence. Explicit evidence collection and report verification keep their original behavior. Backend policy remains authoritative for approval, execution, expiry and stale requests; disabling a button is a usability aid.

Record human reviews as append-only feedback with a request UUID, operator identity, ticket/job versions and the latest investigation reference. The job then ticket lock order matches recovery. Corrections invalidate unexecuted approvals/proposals and never edit historical agent output. Reviews cannot manufacture a resolved state or replace an unresolved execution. Customer replies and handoffs remain drafts/local records until an external delivery integration is deliberately added.

## Consequences

The interface runs with existing Python dependencies and in the current non-root container. There is no browser framework build to maintain. Scoped reads, human feedback, real approval/execution and a four-case synthetic demo can be tested without an LLM. Small plain-JavaScript state management requires explicit request cancellation, stale-response guards, preserved draft context and idempotent submission.

This is a deliberate pilot authentication/serving boundary. Production identity, session/SSO design, TLS, asset delivery, security/operational monitoring and deployment remain Phase 8 work. The interface does not establish real model quality, outbound delivery, corrected-upload completion or a production pilot.
