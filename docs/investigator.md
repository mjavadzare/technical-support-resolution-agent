# Investigating agent

Phase 4 implements the model integration and persisted investigation workflow. Live model evaluation is intentionally pending: the maintainer chose development and tests without API charges. Tests with scripted replies establish control-plane behavior; they do not establish model quality or prompt-injection resistance of a real model.

```mermaid
flowchart LR
    Operator -->|POST investigation| Run[(Pending run)]
    Run --> Worker[Celery claim]
    Worker --> Loop[Bounded model loop]
    Loop --> Tools[Scoped observation and proposal tools]
    Tools --> Evidence[(Run evidence)]
    Loop --> Decision[Typed recommendation]
    Decision --> Guard[Current-state policy and verification]
    Guard --> Result[(Result and ticket state)]
    Guard --> Action[(Pending approval action)]
```

## Develop without a model account

```powershell
.\.venv\Scripts\python.exe manage.py migrate --noinput
.\.venv\Scripts\python.exe manage.py test support.tests.test_investigations support.tests.test_openai_provider support.tests.test_agent_evaluation
.\.venv\Scripts\python.exe manage.py evaluate_investigator --plan
```

The tests inject scripted providers or `httpx.MockTransport`. The plan reports the selected case count and configuration without constructing an API client. Ordinary CI never runs a live-model benchmark. No production setting can select the scripted test provider.

## Configure a live investigation later

Set `OPENAI_API_KEY` and `OPENAI_MODEL` in the ignored local `.env`. Leave both blank to keep investigations disabled. Choose a model with Responses function calling and strict schemas available to your API account; prefer an explicit dated snapshot when benchmarking. No account/model access has been verified yet. Never put a real key in documentation, source control, a ticket, or chat.

Restart both the web service and worker after configuration changes. A POST to start an investigation then authorizes actual API requests and provider charges. The operator supplies no model name, budget, organization, principal or approval in that request. If the model is unconfigured, the API returns 503 `MODEL_NOT_CONFIGURED` without creating a run. The adapter uses the official API endpoint and does not read proxy settings from the environment.

With the server, worker and seeded demo running, extend the [API walkthrough](api-walkthrough.md):

```powershell
$demo = Get-Content .demo-credentials.json -Raw | ConvertFrom-Json
$headers = @{ Authorization = 'Token ' + $demo.users.alpha_operator.token }
$case = $demo.scenarios.S01
$base = 'http://127.0.0.1:8000'
$run = Invoke-RestMethod -Method Post -Uri "$base/api/tickets/$($case.ticket_id)/investigations/" -Headers $headers -ContentType 'application/json' -Body '{}'
Invoke-RestMethod -Uri "$base/api/tickets/$($case.ticket_id)/investigations/$($run.run_id)/" -Headers $headers
```

The POST returns HTTP 202. Repeating it while a run is pending or running returns the existing run. Customers and foreign operators receive 404. Once a run ends, a new POST can create a new investigation, invalidate earlier pending proposals/unexecuted authorizations, and incur new charges. An unfinished action execution blocks a replacement investigation until its outcome is reconciled.

## Tools and decision checks

The model can read ticket/job state, the latest 50 job events within 24 hours, applicable scoped runbooks, and report verification. It can also call `propose_retry` and `get_action` with server-bound run context. The direct HTTP observation route continues to expose read tools only.

The model finishes through `finish_investigation`, producing a bounded internal recommendation with citations and a reply draft. The server resolves citations from that run and principal, compares the current job version, checks permitted disposition/diagnosis/reason combinations, and then persists an `InvestigationResult` conforming to the published schema with calendar-aware timestamps.

| Recommendation | Persisted behavior |
| --- | --- |
| Eligible retry | A real `Action` with UUID, server-generated idempotency key, request hash, evidence IDs, job version and expiry; ticket `awaiting_approval` |
| Invalid input | Field checked against stored validator errors; ticket `waiting_on_customer` |
| Verified existing report | Cited persisted verification plus a fresh backend verification; ticket `resolved` |
| Handoff | Evidence-linked escalation; queue-stall claims additionally require fresh, nonconflicting zero-worker evidence |
| Processing within threshold | Run `paused`, ticket remains `investigating`; no terminal `InvestigationResult` or resolution claim |

A retry proposal requires a failed dependency attempt, matching event and scoped runbook evidence, the current version, remaining retry allowance, no active attempt, and no existing report artifact. The check conservatively denies proposals if any artifact exists. The tool can replay the exact same proposal request within the run; a changed request conflicts. Finalization can also create the proposal from a valid retry recommendation. Neither path creates a new job attempt or dispatches work.

Model prose is not a proof of correctness. Summary and customer reply text remain review drafts; structured state changes are the facts enforced by the backend. Prompt injection cannot add tools or bypass authorization, but these tests do not measure whether a real model follows a malicious instruction in its prose.

## Budgets, trace and recovery

The initial server budget is eight admitted tools, ten model requests, 1500 output tokens per request, a 30000 cumulative-token stop threshold, a 60000-byte context limit, 20-second request timeouts, and a 90-second investigation deadline. These are initial engineering bounds, not measured capacity. The context bound includes instructions and tool definitions. Cumulative usage is checked after each response; a single response can cross the threshold before the service stops. It is not a hard billing cap. HTTP timeouts and deadline checks are cooperative; the Celery task adds 100/120-second soft/hard limits. Scheduling, database latency and provider billing still need operational measurement.

Each run records the requested model, prompt version, instruction/tool hashes, budget, policy defaults, context profile and encoder version. Each model-call attempt is inserted before network I/O and records context bytes plus response ID, provider-reported model, input/output/cached tokens and latency when available. A deploy that changes prompt/tool hashes rejects a pending run before sending it to the model. The application stores no raw reasoning items. Citation observations, tool arguments, status and latency are persisted with the authorized run. Missing usage remains null. Phase 7 adds [file-based accounting](context-experiments.md) using explicit applicable rate snapshots; the application does not assume a current commercial price.

Run transitions are `pending -> running -> completed | paused | failed`. Pending rows are durable dispatch intents. The worker atomically claims a run, preventing simultaneous deliveries from starting a second conversation. A process interruption after a request begins can leave usage unknown. The service never automatically replays a running conversation.

```powershell
.\.venv\Scripts\python.exe manage.py dispatch_investigations
```

The recovery command republishes up to 100 pending runs and fails up to 100 running runs whose recorded deadline expired. Failures invalidate their pending proposals and escalate their ticket. Until a scheduler is added in the operations phase, an operator must run this command. A paused run has no automatic timer; start a new run when fresh processing evidence is available. Phase 5 approval, execution and action reconciliation are documented in the [recovery guide](recovery.md); execution results are stored separately from the original proposal result.

## Compare with the rules baseline

Use the existing isolated evaluation database and oracle. The evaluation candidate calls the same model loop with observation tools only and returns recommendations; it does not create actions or close tickets. This keeps the rules/LLM comparison on the same measured task. Production result construction and action eligibility have separate integration tests.

```powershell
.\.venv\Scripts\python.exe manage.py migrate --noinput --settings=support_agent.evaluation_settings
.\.venv\Scripts\python.exe manage.py evaluate_baseline --settings=support_agent.evaluation_settings --fail-on-incorrect
.\.venv\Scripts\python.exe manage.py evaluate_investigator --plan --split dev --case-limit 1
```

Only when paid evaluation is explicitly desired and the key/model are configured:

```powershell
.\.venv\Scripts\python.exe manage.py evaluate_investigator --settings=support_agent.evaluation_settings --split dev --case-limit 1 --allow-paid-api --output artifacts/evaluations/openai-first-check
```

After the smoke result is inspected, a development/validation comparison uses `--split dev-validation` without a case limit. The command deliberately offers no holdout option. Its default is development only, and `--case-limit` is a smoke subset, not a full benchmark. Reports include exact case IDs, configuration, observed usage, unknown usage after failure, stop codes, tool traces and independent grades. Provider API errors are counted as candidate errors. Provider attempts can be charged even when a case rolls back.

The current rules reference is already 45/45 on this authored structured workload. The implementation makes no claim that an LLM improves it. A useful model-quality experiment will need a separately versioned set of realistic unstructured tickets and failure evidence while retaining an independent holdout; Phase 7 experiments should report quality, latency and cost together.

The [context experiment guide](context-experiments.md) adds a no-model paired study and `--context-profile legacy-json-v1|compact-json-v1` to the existing model-evaluation command. The default remains legacy; the compact candidate passed serialization/protocol checks only. Live model measurements and independent-holdout confirmation remain pending. Context bytes now count compact UTF-8 serialization of the instructions/tools/input envelope, retaining formatting inside tool-output strings; they are not model token counts or full HTTP request bytes.
