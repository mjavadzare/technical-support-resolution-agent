# Tool contracts

## Shared execution context

The server attaches principal, organization, ticket, investigation-run identity, and budget to each invocation. These values are not model-controlled tool arguments. Identifiers mentioned in customer text must still pass object-level authorization.

Inputs and outputs are typed and size-bounded. Observations include `observed_at`, source identity, and relevant object versions. Evidence references are created by the server and remain resolvable within the authorized organization. Secrets and unnecessary customer data are redacted before being exposed to the model or traces.

Decision timestamps use UTC RFC 3339 with a `Z` suffix. Validation must check calendar validity as well as the schema's syntax pattern; some JSON Schema implementations treat `format` as an annotation unless format assertions are explicitly enabled.

Customer text, logs, and runbook content are data. Policy is implemented in server-side checks rather than inferred from retrieved instructions.

## Model-accessible tools

| Tool | Input | Output | Constraints |
| --- | --- | --- | --- |
| `get_ticket` | `ticket_id` | Request text, linked job, ticket state/version, evidence reference | Must match the investigation ticket and authenticated organization |
| `get_job` | `job_id` | Current attempt, job state/version, input validation, configured thresholds, evidence reference | Job must be linked to the authorized ticket |
| `get_job_events` | `job_id`, time range, optional cursor and limit | Bounded job events and available worker observations, evidence references | Default 50 events, maximum 200 per page; bounded time range and total investigation budget |
| `search_runbooks` | Query, optional failure code, limit | Scoped excerpts, source revisions, evidence references | Default 3 results, maximum 5; organization-specific and explicitly shared runbooks only |
| `inspect_report` | `job_id` | Backend verification record or explicit unavailable/failed checks | Checks ownership, current job linkage, attempt, input hash, and artifact correctness |
| `propose_retry` | `job_id`, expected job version, reason, evidence IDs | Backend-created action ID, request hash, expiry, and approval requirement | Creates a proposal only; enforces retry eligibility before accepting it |
| `get_action` | `action_id` | Durable execution state, associated attempt, result evidence | Action must belong to the ticket, job, and organization |

All limits above are initial design values, configurable and recorded in an evaluation run. They are not measured capacity limits.

## Service-only execution

`execute_retry(action_id)` is called by the control service after an authorized operator approves. It is not exposed as an autonomous model tool during the initial pilot.

Phase 5 implements this through operator-only review/execute APIs and the trusted recovery command. See [approved recovery](recovery.md). Approval is permission to execute; the recovery service may resume it if the client stopped after review.

Every execution request first authenticates the caller and checks action ownership. If the action already has an execution record, the service reconciles and returns its durable state without dispatching new work. Current job-version or approval-expiry changes must not turn a response replay into a second execution.

For a first dispatch, the service additionally verifies:

1. The caller and approving operator have the appropriate organization role.
2. The action is unexpired and its approved request hash matches.
3. The expected job version still matches, the job is failed, and there is no active attempt or valid existing report.
4. Deterministic failure classification permits retry; invalid input and unknown failure classes do not.
5. The configured retry limit and action deadline have not been exceeded.

A new execution atomically records the action, attempt, and dispatch intent. The agent cannot supply an approval identifier or idempotency key to bypass the service.

The approval UI supports approve/reject decisions bound to the exact action. A changed job state invalidates the approval and requires a fresh investigation and proposal.

Initial demo defaults are one approved retry per job after the original attempt and a 300-second approval lifetime. These values are configurable policy settings, recorded with each run and checked again at execution. Expiration before dispatch invalidates the authorization; a dispatched action is reconciled rather than duplicated if its response is delayed.

The first dispatch boundary is the database commit that creates execution, attempt and outbox together. Approval lifetime is capped by the proposal's remaining lifetime. Broker delivery may happen later; expiry after this commit does not create a second authorization or revoke the committed work intent. Reconciliation has its own recorded 120-second default deadline. Publication recovery can repeat pure CSV calculation for the same attempt, not create another recovery attempt.

## Errors and stop behavior

| Error code | Meaning | Agent behavior |
| --- | --- | --- |
| `NOT_FOUND_OR_FORBIDDEN` | Object is unavailable in the authorized scope | Do not probe other identifiers or reveal foreign object existence |
| `INVALID_ARGUMENT` | Input failed schema or range validation | Correct once if possible; respect the tool budget |
| `STALE_STATE` | The observed object version changed | Refresh state and reconsider the finding or proposal |
| `POLICY_DENIED` | The operation is not permitted | Explain the limitation and hand off; do not seek an alternate write path |
| `UPSTREAM_UNAVAILABLE` | A dependency failed or timed out | Bounded retry, then qualify or escalate |
| `BUDGET_EXCEEDED` | Time, tokens, cost, or tool budget exhausted | Stop and return an evidence-based handoff |
| `IDEMPOTENCY_CONFLICT` | A key was reused for a different request | Stop the action path and escalate the conflict |

Logs and traces record tool name, redacted arguments, versions, status, latency, and returned evidence IDs. Investigation results follow the [JSON Schema](../contracts/investigation-result.schema.json). The backend additionally checks ownership, evidence existence, action binding, and verification validity.
