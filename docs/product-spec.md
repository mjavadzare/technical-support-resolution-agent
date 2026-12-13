# Product specification

Status: Phase 1 specification. All performance and adoption goals are unmeasured.

## Customer and workflow

The initial customer is a small SaaS team operating a Python service with background jobs and a support operator who currently gathers logs, checks job state, consults a runbook, and asks an engineer to recover failures.

The initial application accepts a CSV and generates a report asynchronously. Its bounded scope makes both diagnosis and recovery independently testable. The [CSV and report contract](csv-report-contract.md) specifies input validation and report calculations; implementation begins in Phase 2.

The initial user is the support operator. Customer messages are inputs to an investigation; customer replies remain drafts until an operator reviews them. The later pilot will test whether this workflow matches a real team's needs before expanding the product.

## Outcomes

| Outcome | Meaning | Required evidence |
| --- | --- | --- |
| `action_proposed` | An eligible retry is awaiting operator approval | Current failed job state, retryable failure classification, supporting events, and a backend-created action proposal |
| `waiting_on_customer` | A corrected upload is needed | Validator errors identifying a correctable input problem |
| `escalated` | A human or another system must take over | Available evidence, a reason for escalation, and a concise handoff |
| `resolved` | The requested report exists and passes verification | Matching successful attempt, artifact ownership, input identity, and report checks |

Waiting for a customer or escalating a case can be a correct triage decision. Neither counts as a resolved report-generation failure. An action proposal is an intermediate result.

## Initial scenarios

1. A report job fails because of a documented, transient dependency error. The agent can propose an approved retry.
2. A report remains queued beyond the configured threshold. The agent investigates queue and worker evidence and escalates infrastructure issues.
3. A CSV fails deterministic validation. The agent prepares a precise correction request and waits for a replacement upload.

Full preconditions and acceptance examples are in [scenarios.md](scenarios.md).

## Product invariants

- Organization and principal identity come from authenticated server context. Model output cannot change them.
- The server enforces object-level authorization on every tool and action request.
- Input files are immutable. A replacement creates a new job explicitly linked to the ticket by an authorized user.
- A queued or running job cannot receive a retry action.
- Every retry in the initial pilot requires a fresh, scoped operator approval.
- A retry creates a new attempt and preserves the failed attempt and its evidence.
- An accepted action must remain traceable through dispatch, execution, and verification.
- A ticket is resolved only after the backend verifies the requested report. A successful tool call or an agent statement is insufficient.
- Logs, customer text, uploaded data, and retrieved documents are untrusted inputs. They cannot grant permissions or override the workflow.
- Missing or contradictory evidence produces a qualified finding or escalation rather than an invented diagnosis.

## Success measures

Measure correct triage, verified resolution rate, incorrect action proposals, blocked unauthorized actions, operator corrections, investigation latency, and total cost per verified resolution. Establish the baseline before setting quality-improvement targets.

Before a pilot, the defined access-control, approval, duplicate-delivery, and recovery checks must pass. Any observed bypass blocks the pilot until repaired and covered by a regression case.

## Scope and assumptions

The first release supports one product workflow, one customer-message ingestion route in the application, a curated runbook, and the `retry_job` recovery operation. Broader integrations, code generation, infrastructure modification, automatic outbound replies, model fine-tuning, and anomaly detection beyond existing alerts are later candidates.

The simulator is evidence of engineering behavior under defined conditions. Production readiness also requires deployment checks and a real-user pilot; benchmark results alone do not establish production reliability.
