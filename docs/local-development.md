# Local development

The service targets Python 3.13 and Django 5.2 LTS. Dependencies are pinned in `requirements.txt`; `requirements.in` records the intended direct dependencies. This is a development environment, not a production deployment.

## Windows without Docker

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `CELERY_TASK_ALWAYS_EAGER=true` in `.env` for an inline local demonstration without Redis. Keep `DJANGO_DEBUG=true` for local development. Generate your own secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"` and set `DJANGO_SECRET_KEY` locally.

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Inline execution exercises business logic but does not verify queue delivery, worker isolation, or PostgreSQL concurrency.

After migrating, seed the demo and exercise the business flow:

```powershell
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py smoke_demo
```

The seed command creates two isolated organizations, three principals, and five cases. It writes tokens and case identifiers to the ignored `.demo-credentials.json` without printing the tokens. Repeating it preserves existing cases and credentials. Demo users have unusable passwords. Treat their tokens as local credentials, never production accounts.

## Docker Compose

Copy `.env.example` to `.env`, configure the local secret and development database password, then run:

```sh
docker compose up --build
```

The migration service runs before the web process and Celery worker. PostgreSQL and Redis are reachable only within the Compose network. The web service binds to `127.0.0.1:8000`. Its Django development server is intended for this simulator only.

```sh
docker compose exec web python manage.py check
docker compose exec web python manage.py test
docker compose exec web python manage.py seed_demo
docker compose exec web python manage.py smoke_demo --broker
```

Compose demo credentials live inside the `web` container. Use `docker compose cp web:/app/.demo-credentials.json .demo-credentials.json` to copy them locally for the API walkthrough.

If broker publication fails, the upload and its pending dispatch remain durable. Recover pending publications with `python manage.py dispatch_pending` (or the equivalent Compose command). Simulator-held jobs are deliberately excluded. This command can also recover a web-process interruption between committing an upload and publishing its dispatch. The separate [production Docker bundle](deployment-runbook.md) runs bounded recurring recovery; the development Compose file retains manual scheduling.

Worker redelivery may repeat pure report calculation, but terminal persistence is guarded by job locks and attempt state. Recovery of action side effects is a separate Phase 5 capability.

## Health and checks

- `GET /health/live/`: application process responds.
- `GET /health/ready/`: database and broker availability; inline mode explicitly identifies its broker bypass.
- Readiness does not assert that a worker is available or a report is correct.

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
```

Never commit `.env`, tokens, local databases, or demo credentials. The simulator switch is disabled by default in settings and enabled explicitly in the example development configuration.

## Continuous integration

The browser source lives in `frontend/src/` and uses strict TypeScript and runtime API validation. Use Node 24–26 and the pinned lockfile when changing it:

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm run build
npm test
npm run check:build
python manage.py test support.tests.test_frontend_contracts
```

Commit the generated `support/static/support/workspace.js` with its source. Ordinary Python-only demo usage needs no Node. CI runs frontend checks before Python tests, enabling cross-runtime API checks; Python-only test runs explicitly skip that test when Node or the test bundle is absent. Docker regenerates the browser bundle in a separate build stage. See [the decision record](adr/0004-typescript-api-boundary.md).

The `postgres-tests` job runs the suite on PostgreSQL, including concurrency checks skipped on SQLite. The `compose-smoke` job exercises the development configuration through a real Celery worker. `production-smoke` separately uses production settings, TLS, restricted database credentials, automated recovery and an actual backup/restore drill. The local inline smoke test is not a substitute for those jobs.

## Investigating agent

Apply migrations after updating the checkout. Model access is disabled until both `OPENAI_API_KEY` and `OPENAI_MODEL` are configured locally. Ordinary tests and `python manage.py evaluate_investigator --plan` require neither and make no paid requests. The [investigator guide](investigator.md) documents API configuration, run inspection, recovery, and the separate paid-evaluation command. Keep the web process and worker on the same release/configuration; restart both after changing `.env`.

## Approved recovery

The [recovery guide](recovery.md) documents read/review/execute APIs, expiry, idempotent replay and unknown outcomes. With the simulator enabled, run `python manage.py smoke_recovery` in inline mode or `docker compose exec -T web python manage.py smoke_recovery --broker` with a real worker. Use `--prepare-only` to create a pending proposal and local credentials under ignored `artifacts/` for manual HTTP review. These commands use a labeled synthetic decision and never call a model.

`python manage.py recover_actions --limit 100` expires old proposals, resumes valid authorizations, reconciles committed attempts and republishes the same attempt when appropriate. A default five-second redispatch interval and recorded execution deadline bound automatic recovery; uncertain timed-out work is escalated and its pending outbox is suspended. `run_maintenance` schedules these existing recovery commands; see the [runtime guide](production-runtime.md).

## Operator workspace

The dashboard is served at `/` by the same Django process. The [operator guide](operator-workspace.md) documents a four-case `prepare_operator_demo` command, token connection, evidence review, separate approve/execute buttons, corrections and internal handoff records. Model configuration can remain absent throughout the demo. Apply migrations after updating the checkout; no JavaScript build or frontend dependency install is required.

## Context experiments

The [Phase 7 experiment guide](context-experiments.md) documents `evaluate_context`, a controlled no-model study in the isolated evaluation database, and file-only cost/scorecard commands. Apply all migrations to the application and evaluation databases after updating. Keep the default legacy context profile until live/holdout gates are met; offline byte reductions are not measured token savings.
