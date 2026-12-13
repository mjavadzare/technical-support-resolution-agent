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

## Docker Compose

Copy `.env.example` to `.env`, configure the local secret and development database password, then run:

```sh
docker compose up --build
```

The migration service runs before the web process and Celery worker. PostgreSQL and Redis are reachable only within the Compose network. The web service binds to `127.0.0.1:8000`. Its Django development server is intended for this simulator only.

```sh
docker compose exec web python manage.py check
docker compose exec web python manage.py test
```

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
