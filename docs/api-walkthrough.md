# API walkthrough

Start the application and run `seed_demo` as described in [local development](local-development.md). All application endpoints require `Authorization: Token <local-token>`. Health endpoints are public. API responses containing application data use `Cache-Control: no-store`.

The initial implementation uses one organization per principal. Customers can access their own tickets and jobs. Operators can access all tickets in their organization. Unknown and unauthorized object IDs return the same 404 response.

## Inspect seeded scenarios on Windows

These commands read credentials locally without printing them:

```powershell
$demo = Get-Content .demo-credentials.json -Raw | ConvertFrom-Json
$headers = @{ Authorization = 'Token ' + $demo.users.alpha_operator.token }
$case = $demo.scenarios.S01
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod -Uri "$base/api/jobs/$($case.job_id)/" -Headers $headers
$body = @{ job_id = $case.job_id } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$base/api/tickets/$($case.ticket_id)/tools/get_job_events/" -Headers $headers -ContentType 'application/json' -Body $body
Invoke-RestMethod -Method Post -Uri "$base/api/tickets/$($case.ticket_id)/tools/search_runbooks/" -Headers $headers -ContentType 'application/json' -Body '{}'
```

`S01` is a typed transient dependency failure. `S02` is a held queue-delay fixture, with explicitly simulated worker observations. `S03` records a missing `amount` column and requires customer correction. `success` has an independently verified report. `foreign_success` belongs to the second organization and is unavailable to the alpha operator.

Worker observations have timestamps; callers must compare their age with `worker_observation_seconds`. A held fixture models an unavailable eligible worker and does not measure the health of the actual Celery worker.

## Submit a file

With PowerShell 7 and a valid CSV file:

```powershell
$form = @{ file = Get-Item ./sample.csv; message = 'Please investigate my report.' }
Invoke-RestMethod -Method Post -Uri "$base/api/uploads/" -Headers $headers -Form $form
```

An accepted upload returns `ticket_id` and `job_id` with HTTP 201. CSV validation occurs during processing; an invalid CSV is retained as an inspectable failed job. Oversized uploads are rejected before creating a job. `fault_mode` can be `none`, `transient_dependency`, or `queue_delay`; non-default values require both an operator and the explicitly enabled simulator.

Organization, requester, approval, and execution identifiers cannot be supplied as upload or tool arguments. Unknown arguments and non-object tool inputs are rejected.

## Endpoints

| Endpoint | Behavior |
| --- | --- |
| `POST /api/uploads/` | Multipart upload with `file`, optional `message`, optional `fault_mode` |
| `GET /api/tickets/` | Up to 50 visible tickets, newest first |
| `GET /api/tickets/{ticket_id}/` | Ticket observation and stored evidence ID |
| `GET /api/jobs/{job_id}/` | Current attempt, failure classification, validation errors, version, and evidence ID |
| `GET /api/jobs/{job_id}/report/` | Verified report JSON, or HTTP 409 with failed checks |
| `POST /api/tickets/{ticket_id}/tools/{tool}/` | Typed, ticket-bound observation call |
| `POST /api/tickets/{ticket_id}/investigations/` | Operator-only asynchronous investigation; empty JSON body; 202 with run ID |
| `GET /api/tickets/{ticket_id}/investigations/{run_id}/` | Operator-only run state, evidence, model usage, error codes, and result |
| `GET /api/tickets/{ticket_id}/actions/{action_id}/` | Operator-only request, approval, dispatch state and execution/verification result |
| `POST /api/tickets/{ticket_id}/actions/{action_id}/review/` | Approve/reject an exact request hash and job version; optional review comment |
| `POST /api/tickets/{ticket_id}/actions/{action_id}/execute/` | Execute an approved request hash or reconcile its existing attempt |

## Observation arguments

| Tool | JSON arguments |
| --- | --- |
| `get_ticket` | `{}` or the same `ticket_id` as the route |
| `get_job` | `job_id` matching the bound ticket |
| `get_job_events` | `job_id`; optional UTC `start`, `end`, `limit` (1-200), `cursor` (0-10000) |
| `search_runbooks` | Optional `query` (up to 200 characters), `failure_code`, `limit` (1-5) |
| `inspect_report` | `job_id` matching the bound ticket |

Event windows must be positive and no longer than 24 hours. The default is the preceding 24 hours with 50 events. To continue a page, reuse the returned `start` and `end` with `next_cursor`. Runbooks are scoped to the principal's organization plus explicitly shared entries; excerpts are capped at 1500 characters.

Observation responses contain `data`, `evidence_id`, `observed_at`, and the observed `job_version`. The direct observation API creates audit records without a run. The investigator binds every tool call to its run and budget; its `propose_retry` and `get_action` tools require this server context and are not exposed through the direct observation route. See [the investigator guide](investigator.md) for runs and [the recovery guide](recovery.md) for approvals, execution, and a token-authenticated demo without model access. Customer replacement linking and message delivery remain later work.
