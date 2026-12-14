# State and data model

The simulator implements the business entities and verification. Phase 4 adds investigation runs, model-call records, run-bound evidence and actions; Phase 5 adds immutable approvals and one-to-one action executions. Phase 6 adds append-only operator feedback and a [workspace](operator-workspace.md) for evidence, review, execution and internal handoffs. See [the investigator guide](investigator.md) and [recovery guide](recovery.md) for implemented transitions and recovery limits.

## Core entities

| Entity | Required information and ownership |
| --- | --- |
| Organization / principal | Organization membership and server-enforced role |
| Ticket | Organization, requester, linked job, output language, original message and separate Unicode search projection, state, version, timestamps |
| Job | Organization, immutable input reference and hash, explicit CSV locale, current attempt, state, version, retry limit |
| JobAttempt | Job, attempt number, queued/started/finished timestamps, failure code |
| ReportArtifact | Organization, job, producing attempt, input hash, storage reference, validation result |
| InvestigationRun | Ticket/job snapshot, frozen output language and instruction hash, state, model and prompt versions, budget, timestamps |
| Evidence | Organization, run, source reference, observed timestamp, bounded redacted observation |
| Action | Ticket/job, expected job version, operation, request hash, server-generated idempotency key, state |
| Approval | Action, approver, decision, expiry, approved request hash and job version |
| ActionExecution | One action/approval/attempt, copied idempotency key and hashes, reconciliation deadline, verification and final result |
| Runbook | Scope, language, supported failure codes, instructions, owner, revision |
| Feedback | Ticket, latest run (nullable for manual review), operator, idempotent request UUID, ticket/job versions, verdict, summary, reason, reply draft and handoff target |
| ReplacementUpload | Same ticket, immutable previous/new jobs, original new attempt, uploader/request UUID, expected versions, deadline, reconciliation outcome and verification |
| SelfPilotSession | One declared operator and authored ticket, source release/plan, self-test or automated collection, immutable private feedback and frozen measurements |

## Ticket state machine

```mermaid
stateDiagram-v2
    [*] --> open
    open --> investigating
    investigating --> awaiting_approval: eligible action proposed
    awaiting_approval --> executing: approved and preconditions rechecked
    awaiting_approval --> investigating: rejected, expired, or stale
    executing --> verifying: action completed
    executing --> escalated: failed or reconciliation exhausted
    investigating --> verifying: report already completed
    verifying --> resolved: backend verification passed
    verifying --> escalated: failed or timed out
    investigating --> waiting_on_customer: invalid input
    waiting_on_customer --> verifying: authorized replacement linked
    verifying --> waiting_on_customer: corrected input still invalid
    investigating --> escalated: handoff required
    escalated --> investigating: operator reopens
    resolved --> investigating: operator reopens
```

An unknown execution outcome remains `executing` while the service reconciles the durable action record. The reconciliation deadline is configurable and recorded; expiry escalates the ticket without asserting that execution failed or retrying blindly.

An `action_proposed` investigation result maps to ticket state `awaiting_approval`. A `resolved` result can be emitted only after verification. Result objects describe a completed investigation decision, not every intermediate ticket state.

## Job and attempt transitions

Each attempt follows `queued -> running -> succeeded | failed`. A pre-start dispatch failure may transition `queued -> failed` with a recorded failure code. Terminal attempts are preserved.

The job follows the state of its current attempt. An approved retry can transition a failed job back to `queued` only by atomically creating a new attempt and updating the job's current-attempt pointer and version. There can be at most one active attempt per job. Uniqueness constraints and transactional state checks enforce this independently of the agent.

Input validation is a deterministic processing step; its failure is recorded as `INPUT_VALIDATION_FAILED`. A corrected upload creates a new job rather than changing the failed job's input.

The [replacement service](corrected-input.md) atomically moves the ticket's active job pointer, preserves both inputs and invalidates unexecuted proposals about the former input. Job versions increase across this lineage; observations and runs about previous inputs remain historical. Every workflow writer locks the snapshot job before its ticket and rechecks that binding. An unfinished/unknown replacement blocks new investigations, dispositions and replacements. Recovery reconciles the recorded attempt; it never creates a second job to recover a lost response.

## Investigation and action state

Investigation execution uses `pending`, `running`, `paused`, `completed`, and `failed`. Cancellation remains unimplemented. `completed` means that a decision was recorded; the ticket may still await approval or customer action.

Action execution uses `pending_approval`, `authorized`, `dispatching`, `succeeded`, `failed`, `unknown`, `rejected`, `expired`, and `invalidated`. Only the control service changes execution state. `unknown` is reconciled against the durable action and attempt records; it is not treated as permission to repeat the side effect.

The execution record preserves one retry attempt and its final result separately from the original investigation proposal. A pending dispatch can become `suspended` when the outcome remains unknown past its deadline; this does not cancel an already accepted message. Late terminal evidence can still be reconciled. A new investigation cannot supersede an unfinished execution.

## Concurrency and recovery invariants

1. Every mutation checks organization membership and object ownership.
2. Proposals bind to a specific job version, evidence set, and operation. A stale proposal must be replaced, not silently updated.
3. Approval binds to one action request hash and expires after a configured interval.
4. The execution service locks or conditionally updates the job while checking eligibility and creating the attempt.
5. The action record, new attempt, and dispatch intent are committed together. An outbox is the intended boundary between the database transaction and queue delivery.
6. Redelivered queue messages and resumed workers must reconcile durable attempt state before processing. Artifact publication is conditional on the active attempt and uses a stable identity. Crash points around dispatch and publication need explicit recovery tests.
7. Reusing an idempotency key with the same request returns the existing action result after authorization. A different request with that key returns a conflict.
8. Evidence references are checked against stored observations. The model cannot manufacture a valid action or verification record by writing its identifier.

## Verification of resolution

The verifier must establish that the current linked job belongs to the ticket organization, the successful attempt belongs to that job, and the artifact matches both the attempt and the immutable input. It also checks artifact availability, the expected report schema, and the deterministic checks in the [report contract](csv-report-contract.md).

The verifier persists its result and evidence before the backend accepts a `resolved` result. Verification failure retains an unresolved ticket and the reason for handoff.
