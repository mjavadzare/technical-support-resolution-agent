# Operator workspace

Resolve is the operator interface at `/`, available in English, Persian, Dutch, German, Japanese and Arabic. Persian and Arabic use RTL layout. It uses the existing Django service and scoped APIs with prebuilt TypeScript browser bundles; running the served interface needs no CDN or additional browser packages. The [multilingual guide](multilingual-support.md) covers language selection, native CSV formats and localized exports.

## Free local demo

After installing dependencies as described in [local development](local-development.md), run these commands in PowerShell from the repository root:

```powershell
$env:SIMULATOR_ENABLED = 'true'
$env:CELERY_TASK_ALWAYS_EAGER = 'true'
$env:OPENAI_API_KEY = ''
$env:OPENAI_MODEL = ''
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py prepare_operator_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Keep `OPENAI_API_KEY` and `OPENAI_MODEL` blank in `.env` as well. The operator-demo command itself never invokes a model provider. Use a separate PowerShell window to inspect the ignored `artifacts/operator-demo.json` locally and copy `operator_token` into the password field at [the local workspace](http://127.0.0.1:8000/). Do not paste credentials into chat, screenshots, issues, or commits. Existing tokens from `seed_demo` also work for operator accounts, but its cases do not include a prepared action proposal.

The command creates four cases in one new isolated organization:

| Case | What to demonstrate |
| --- | --- |
| Synthetic approved recovery | Inspect the real dependency event and runbook citations, approve, then separately execute a bounded retry; observe attempt 2, backend verification and `resolved` |
| Invalid CSV | Inspect the missing `amount` column, collect evidence, choose **Correct finding**, select **Wait for corrected CSV**, and save a precise reply draft |
| Delayed queue | Inspect the queued job and explicitly simulated worker evidence, choose **Hand off**, name an internal target, and record the reason |
| Successful report | Use **Verify report** to inspect independent report checks; verification by itself does not rewrite the ticket's workflow state |

The prepared recovery proposal expires after five minutes by default. Re-run `prepare_operator_demo` and connect with its newly written token for a fresh proposal. Each invocation preserves previous organizations and cases; it does not reset or delete data. The transient-failure proposal is a labeled synthetic control-plane fixture, not an LLM output or quality measurement. Approval, retry processing, report calculation, verification and authorization use the real service paths.

For Docker with Redis and a real worker:

```sh
docker compose up --build --wait
docker compose exec -T web python manage.py prepare_operator_demo --broker
docker compose cp web:/app/artifacts/operator-demo.json artifacts/operator-demo.json
```

Create the local `artifacts` directory before copying if it does not exist. Keep model settings blank in the Compose environment. The demo waits for the initial dependency failure; the other cases are asynchronous with a worker, so refresh them after processing completes.

## Review and recovery

The case queue supports message search, state filters, and pages of 25. Counts cover the authenticated operator's organization. The case shows current job/attempt state, historical findings, model/tool usage when recorded, proposal expiry, approval, execution and verification. Model investigation is disabled in the UI when model configuration is absent. The existing API also enforces that configuration requirement.

**Collect current evidence** calls the scoped job, event and runbook tools and records their observations. **Verify report** records independent verification. Both are explicit, free operations. Ordinary five-second visible-tab polling uses read-only projections and creates no evidence, verification, investigation or business records. Citations open the actual stored observation; they cannot be supplied by arbitrary text. Historical observations retain their job version.

Approval and execution remain separate authenticated requests. Expiry, request hashes, job versions, approver eligibility and current job state are rechecked by the backend. A rejected, corrected, stale or expired proposal cannot be executed. An unresolved execution blocks a new human disposition; its result must be reconciled first. See [recovery](recovery.md) for dispatch and unknown-outcome behavior.

Human reviews are append-only `Feedback` records. They bind the operator, latest investigation (or no run for a manual review), ticket/job versions, verdict, reason, summary, draft and optional handoff target. A request UUID makes a lost-response replay safe. Reusing it with changed content or a different operator conflicts. Corrections and handoffs invalidate pending/authorized proposals; they never replace the original model result. An acceptance preserves the disposition. Waiting for a corrected CSV requires actual stored validator errors. No manual review can declare a ticket resolved.

Unsaved review fields survive refreshes. If the job or ticket changes, saving the old context returns `STALE_REVIEW` and preserves the draft. Review the changes before choosing **Load current context**, which resets the form to the investigation's draft. Saving a review retains the submitted request for safe replay; changing fields creates a new request. To begin another review, load current context first.

Handoffs and customer replies are **local records/drafts**. Saving a handoff names a target and escalates the ticket; it does not contact that person or service. A saved customer draft can be copied for delivery through an authorized channel.

For a case waiting on an actual CSV validation error, **Correct the CSV** accepts an authorized replacement. The original job remains in history, a new immutable input is linked to the same ticket, and only independent verification can resolve it. A repeated request reuses the recorded job. Unknown outcomes suspend redispatch and block further corrections pending reconciliation. Historical investigations no longer prefill the current review. See [corrected input](corrected-input.md) and the [maintainer self-test](self-pilot.md).

## API surface and access

| Route | Behavior |
| --- | --- |
| `GET /api/operator/me/` | Current operator/organization and boolean feature availability; no credentials |
| `GET /api/operator/tickets/?state=all&q=&offset=0&limit=25` | Scoped queue, total and organization state counts; maximum 50 rows |
| `GET /api/operator/tickets/{ticket_id}/?offset=0&limit=20` | Read-only case, latest 10 runs/actions/attempts, latest 20 reviews and a page of evidence |
| `GET /api/operator/tickets/{ticket_id}/?focus={evidence_id}` | Locate a citation's actual evidence page within that ticket; unavailable IDs return 404 |
| `POST /api/operator/tickets/{ticket_id}/feedback/` | Strict, version-bound append-only human review |
| `GET/POST /api/tickets/{ticket_id}/replacements/` | Bounded input history / authorized multipart correction with request UUID and expected job/ticket versions |
| `GET/POST /api/operator/pilots/{session_id}/` | Declared participant's private self-test progress / immutable version-bound feedback |

Evidence pages contain at most 50 observations. Run and review totals indicate bounded history truncation; older records remain stored. Queue/evidence offsets are bounded at 100,000. Existing observation, investigation and approval/execution APIs remain unchanged.

All operator endpoints recheck current membership; customers and foreign-organization principals cannot use them. Private responses and the public application shell set `Cache-Control: no-store`. The shell contains no private case data or tokens. CSP restricts scripts, styles and connections to the same origin; framing is denied, and untrusted text is rendered as text rather than HTML.

The token remains in JavaScript memory only: no cookies, local/session storage, URL parameters or embedded HTML credentials. Disconnect aborts requests and clears private DOM content and form fields; a reload requires reconnecting. Requests omit cookies. The Phase 8 Docker bundle adds TLS, manifest assets, scoped provisioning and revocation. Hosting, organizational SSO and observed production operation remain separate gates.

## Verification

Run Python checks from [local development](local-development.md). Dashboard JavaScript is buildless and can be syntax-checked with `node --check support/static/support/workspace.js`; Node is only a development/CI check, not a runtime requirement for the application. [Phase 6 validation](phase-6-validation.md) separates automated service tests, manual browser checks, real-worker smoke and outstanding production/model work.
