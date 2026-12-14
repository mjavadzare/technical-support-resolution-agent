# Resolve architecture

Resolve separates an optional investigating agent from the application that authorizes and executes recovery. The first workflow is deliberately small: immutable CSV input, asynchronous report processing, typed failures, approved retry or corrected upload, then independent verification.

## Components and trust boundaries

```mermaid
flowchart TB
    Operator[Operator browser]
    Proxy[Caddy TLS proxy]
    API[Django / DRF policy services]
    DB[(PostgreSQL: inputs, attempts, evidence, approvals, outboxes)]
    Queue[Authenticated Redis]
    Worker[Celery worker]
    Agent[Bounded investigation loop]
    Tools[Scoped observation / proposal tools]
    Model[Optional model provider]
    Verifier[Deterministic report verifier]
    Maintenance[Maintenance and reconciliation]
    Operator --> Proxy --> API
    API --> DB
    API --> Queue --> Worker
    Worker --> Agent
    Agent -. configured model calls .-> Model
    Agent --> Tools --> DB
    Worker --> Verifier --> DB
    Maintenance --> DB
    Maintenance --> Queue
```

This is a logical view of the Docker candidate. The reviewer showcase replaces PostgreSQL with disposable SQLite, calls APIs in-process and runs product tasks inline; it does not reproduce this transport/deployment topology. The live model path is disabled for all free demos and CI runs.

| Responsibility | Source entry point |
| --- | --- |
| Membership, ownership and private API boundary | [access.py](../support/access.py), [views.py](../support/views.py) |
| Typed tools and bounded investigation | [agent/tools.py](../support/agent/tools.py), [agent/loop.py](../support/agent/loop.py), [investigations.py](../support/investigations.py) |
| Evidence-grounded final decisions | [agent/results.py](../support/agent/results.py) |
| Proposal, approval and durable execution | [actions.py](../support/actions.py), [approvals.py](../support/approvals.py), [recovery.py](../support/recovery.py) |
| Immutable input, processing and independent verifier | [processing.py](../support/processing.py), [csv_report.py](../support/csv_report.py) |
| Corrected input lineage and reconciliation | [replacements.py](../support/replacements.py) |
| Maintenance, health and operational probes | [operations.py](../support/operations.py), [health.py](../support/health.py) |
| Append-only operator review and declared self-test | [feedback.py](../support/feedback.py), [pilot.py](../support/pilot.py) |
| Reproducible evaluation and showcase | [evaluation/](../evaluation/), [showcase command](../support/management/commands/showcase.py) |

CSV bytes and JSON artifacts live in the application database; this version does not use an object-storage service or vector database. The English frontend is same-origin, buildless JavaScript/CSS. Its polling projections are read-only: refreshing a screen does not manufacture investigation evidence.

## Approved retry: a decision is not an execution

```mermaid
sequenceDiagram
    participant Op as Operator
    participant API as Policy service
    participant DB as Database
    participant Q as Broker / worker
    Op->>API: Approve exact action/hash/version
    API->>DB: Persist approval with expiry
    Op->>API: Execute approved action
    API->>DB: Lock job then ticket; recheck policy
    API->>DB: Commit execution + one attempt + dispatch intent
    API->>Q: Publish committed attempt
    Q->>DB: Claim/calculate; guarded terminal publication
    API->>DB: Reconcile and independently verify report
    API->>DB: Resolve only after passing proof
    Op->>API: Replay execute request
    API->>DB: Return/reconcile existing execution
```

The trusted maintenance service may resume an approved authorization, so execution does not depend on the browser remaining connected. Authorization is still bound to the approved action, versions, eligibility and expiry. `execute_retry` is not a model tool.

The database commit is the durable intent boundary. Broker delivery is not part of that transaction. Pending outboxes can be republished; report calculation may repeat, but stable attempt identity and locked terminal persistence prevent a response replay from creating another recovery attempt. This is bounded idempotency, not a universal exactly-once guarantee.

## Corrected input and stale reasoning

An authorized replacement locks the snapshot job and then the ticket, rechecks their binding and commits a new immutable job, one attempt, dispatch intent and `ReplacementUpload`. The old file/attempt stay unchanged. Versions increase across lineage. Unexecuted old proposals are invalidated; old investigation results stay historical and do not prefill a current review.

Only the current report can close the case. The verifier checks organization/requester/job/attempt identity, input hash, schema and independently calculated content. A second invalid file returns to `waiting_on_customer`. An unknown result escalates and suspends redispatch, retaining the same attempt for later reconciliation. It blocks further corrective writes until resolved; an already accepted worker task may still finish late.

## Interrupted work

| Failure point | Recovery behavior |
| --- | --- |
| Database commit succeeds; broker publication fails | Committed outbox remains pending; publish the same attempt |
| Worker finishes before workflow reconciliation | Reconcile the stored terminal attempt and verification; do not create another attempt |
| Deadline expires with unknown processing outcome | Suspend redispatch, escalate without claiming failure/success, retain identity for late evidence |
| Model worker stops mid-conversation | Running investigation expires; automatic paid conversation replay is refused |
| Ticket/job changes during reasoning or review | Version/binding checks reject stale writes; historical evidence is retained |
| Token revoked | Fresh membership checks refuse new operations; already dispatched work can finish and be verified |

Model requests run outside database transactions. The loop bounds tool calls, model calls, context, tokens and wall time. It records attempts before network I/O; missing usage is unknown, not evidence of zero cost. The integration is implemented behind a small adapter; real provider/model availability and quality remain unmeasured.

## Operational boundary and tradeoffs

The production Docker bundle uses non-root Gunicorn, manifest static assets, a Unix socket behind local TLS, restricted PostgreSQL, authenticated Redis, recurring advisory-locked maintenance and worker round-trip health. Backups are actually restored to a fresh database and checked against complete persistent-state digests plus a known report. These are container acceptance results, not observed hosted availability.

The design uses one persisted loop instead of a second checkpoint store because the current workflow has no demonstrated need for resumable reasoning or multi-agent handoffs. [ADR 0002](adr/0002-bounded-investigator.md) records that choice. A deterministic rules baseline is kept as a real alternative; a model should justify its added cost and failure surface through a future measured comparison. [The case study](case-study.md) states the current evidence and unresolved gates.
