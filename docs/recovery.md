# Approved recovery

Phase 5 adds operator approval, one durable retry attempt, publication recovery and verified ticket resolution. The model has no approval or execution tool. Live model evaluation remains pending separately; this workflow can be demonstrated without a model account.

## Try the API without an API key

Start the web service and worker using the [local development guide](local-development.md). Apply migrations after updating. For an inline local demo, use `SIMULATOR_ENABLED=true` and `CELERY_TASK_ALWAYS_EAGER=true`. With Docker Compose, leave eager execution disabled and keep the worker running.

Create a fresh synthetic proposal for operator review:

```powershell
.\.venv\Scripts\python.exe manage.py smoke_recovery --prepare-only
```

In Compose:

```powershell
docker compose exec -T web python manage.py smoke_recovery --broker --prepare-only
New-Item -ItemType Directory -Path artifacts -Force | Out-Null
docker compose cp web:/app/artifacts/recovery-demo.json artifacts/recovery-demo.json
```

This creates a transient failure, records real scoped observations and constructs a deterministic proposal through the backend policy. It makes zero model requests. It saves a local operator token and object IDs under the ignored `artifacts/recovery-demo.json`, without printing the token. This fixture measures the control plane, not LLM reasoning. A fresh preparation replaces that local credentials file and leaves older fixture records available for inspection. Use a different `--credentials-file` under `artifacts/` to retain multiple demos. Demo tokens are local simulator credentials, not production accounts.

Read the exact proposal and approve its current snapshot within its lifetime:

```powershell
$demo = Get-Content artifacts/recovery-demo.json -Raw | ConvertFrom-Json
$headers = @{ Authorization = 'Token ' + $demo.operator_token }
$root = "http://127.0.0.1:8000/api/tickets/$($demo.ticket_id)/actions/$($demo.action_id)/"
$action = Invoke-RestMethod -Uri $root -Headers $headers
$review = @{
    decision = 'approve'
    request_hash = $action.request_hash
    expected_job_version = $action.expected_job_version
    comment = 'Reviewed the failure, evidence, and retry scope.'
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri ($root + 'review/') -Headers $headers -ContentType 'application/json' -Body $review
$execute = @{ request_hash = $action.request_hash } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri ($root + 'execute/') -Headers $headers -ContentType 'application/json' -Body $execute
Invoke-RestMethod -Uri $root -Headers $headers
```

Use `decision='reject'` on a fresh proposal to decline it. One action receives one immutable review; a different decision or request requires a fresh investigation and proposal. Replaying an identical review returns its original approval and does not extend its expiry.

The review endpoint records authorization. Approval permits execution by the control service: `recover_actions` can resume an authorized action even if the browser never made the execute request. The execute endpoint starts it immediately; repeating that request reconciles the existing execution. In the UI phase, these two operations can be presented as one approve-and-run interaction.

## API contract

| Route under `/api/tickets/{ticket_id}/actions/{action_id}/` | Behavior |
| --- | --- |
| `GET` | Read the request, current action state, approval, dispatch, verification and execution result; no mutation |
| `POST review/` | Required `decision`, `request_hash`, `expected_job_version`; optional `comment` up to 1000 characters; 201 for a new review, 200 for its exact replay |
| `POST execute/` | Required original `request_hash`; 202 while the execution is unconfirmed, 200 for a known terminal result |

All three routes require an operator in the ticket's organization. A customer, foreign operator or mismatched ticket/action pair receives 404. Unknown arguments are rejected. Principal, approval ID and idempotency key cannot be supplied by the client. Responses use `Cache-Control: no-store`.

The API returns HTTP 409 with a typed policy code for missing approval, stale state, expiry, changed request or conflicting replay. A failed processing result is represented in the returned execution, rather than fabricated as another request to execute. An `unknown` result remains unconfirmed even when the HTTP request itself was accepted. GET reflects the last persisted state; execution and recovery recheck expiry rather than trusting a previously read status.

## Approval and first execution

An approval is bound to the exact canonical request hash and expected job version. Its default lifetime is 300 seconds, capped by the proposal's remaining lifetime. Re-review cannot renew it. Authorization is checked again at execution for both the caller and the approving operator, including current organization membership.

Before the first attempt is created, the service checks that the proposal belongs to a finalized investigation, the ticket still awaits approval, the stored request has not changed, the approval is current, and the failed dependency job remains eligible. It rechecks the retry allowance, input integrity, matching observed attempt, matching event, and a still-scoped runbook revision. Invalid input, unknown failures, active attempts, and any existing artifact are denied. A policy or version change invalidates the proposal; expiry marks it expired. These state updates commit before the service returns the HTTP conflict.

The service locks job, ticket and action in that order. One transaction creates an `ActionExecution`, one new `JobAttempt`, and its `Dispatch` intent, updates the job pointer/version, and marks the ticket `executing`. One-to-one database constraints bind execution to its action, approval and attempt. The execution copies the server-generated idempotency key and immutable request/input hashes. Publishing the task happens after commit using the attempt UUID as the task ID.

The authorization boundary is that committed execution intent. Approval expiry before this commit prevents execution. Approval expiry after the commit does not undo already-authorized work or permit a second attempt, even if the broker publication response was lost. Publication and worker delivery are not an atomic database/broker transaction.

## Reconciliation and failures

Repeated execution requests authenticate the caller, compare the original execution hash, and reconcile the existing attempt **before** checking current job version or approval expiry. A changed version caused by the retry itself therefore cannot create another retry.

After report processing, the worker reconciles the action. Successful processing enters backend verification, which checks ownership, current attempt, immutable input, report shape and report content. Only a passed verification resolves the ticket. The execution result follows `InvestigationResult`, including real action, attempt, artifact and verification IDs. The original investigation's proposal result remains historical; the execution stores its own final result.

| Observation | Action / ticket |
| --- | --- |
| Approval rejected | `rejected` / `investigating`; no new attempt |
| Approval expired or request stale before execution | `expired` or `invalidated` / `investigating`; no new attempt |
| Committed retry awaiting processing | `dispatching` / `executing` |
| Retry failed processing or verification | `failed` / `escalated`, with persisted failure evidence |
| Verified report | `succeeded` / `resolved`, with persisted verification |
| Outcome unavailable past reconciliation deadline or binding mismatch | `unknown` / `escalated`; preserve the original attempt |

The default execution deadline is 120 seconds and is saved with the execution. Passing it does not prove processing failed or cancel a message already accepted by the broker. Recovery suspends a pending outbox record and stops automatic republication; a late known completion can still be verified and reconciled. A new investigation is blocked while an execution outcome remains unresolved. This pilot has no cancellation endpoint for uncertain external work.

## Recovery command

```powershell
.\.venv\Scripts\python.exe manage.py recover_actions --limit 100
```

The bounded command expires old proposals, resumes still-valid approvals, reconciles existing attempts, and republishes an existing queued/running attempt when appropriate. Redispatch uses the same task ID, has a default five-second interval, and stops at the recorded deadline. It never creates a replacement action to recover a lost response. A crashed CSV calculation may run again; only one terminal artifact/attempt result is committed. This is not a guarantee of exactly-once execution for arbitrary external side effects.

`dispatch_pending` also respects execution deadlines and skips suspended retry intents. An interrupted process between commit and publication leaves a recoverable intent. A crash after artifact publication but before final verification leaves a report that recovery can verify without rerunning the recovery action. Recovery errors are reported by type without persisting raw exception messages. Phase 8 adds `run_maintenance`, a bounded recurring process with a PostgreSQL advisory lock, worker round-trip health and fair reconciliation ordering. The [Docker runbook](deployment-runbook.md) explains deployment and operational limits.

## Automated smoke and scope

```powershell
.\.venv\Scripts\python.exe manage.py smoke_recovery
```

For a real worker, use `docker compose exec -T web python manage.py smoke_recovery --broker --timeout 30`. This performs failure -> synthetic proposal -> operator approval -> retry -> verification -> response replay, checks a hand-calculated report, and requires exactly two attempts in total. It reports `synthetic_control_plane=true` and `model_calls=0`. CI runs it with Redis, PostgreSQL and a separate worker.

Tests cover concurrent and conflicting approvals, simultaneous execution requests, duplicate worker delivery, transactional rollback, broker outage, lost publication response, worker interruption, verification interruption, stale versions, expiry, role revocation and corrupted reports. The [validation record](phase-5-validation.md) distinguishes these results from live model quality. Phase 6 adds [UI review](operator-workspace.md), separate approve/execute controls, corrections and internal handoff records. Corrected-upload linking, customer-message delivery, deployment operations and a real-user pilot remain later work.

The publication boundary follows [Django's transaction/on-commit semantics](https://docs.djangoproject.com/en/5.2/topics/db/transactions/). Delivery acknowledgement alone cannot enforce business idempotency; see [Celery's retry and late-acknowledgement guidance](https://docs.celeryq.dev/en/stable/faq.html#should-i-use-retry-or-acks-late).
