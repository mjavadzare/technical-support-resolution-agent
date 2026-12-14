# Docker candidate and operational runbook

This is the maintainer-selected Phase 8 target: Docker and GitHub CI, with no hosting deployment or model requests. The bundle exposes only loopback TLS. It is not a public service, HA topology, managed backup service or measured production SLO. See [runtime/access decisions](production-runtime.md) and [validation evidence](phase-8-validation.md).

## First local start

Install Docker Engine/Desktop with Compose v2 on the machine that will run this candidate. Docker is not installed on the current Windows development machine; real container checks run on GitHub's Linux runner. Start from the repository root and a clean, committed checkout. Keep the existing development `.env` separate.

```powershell
.\.venv\Scripts\python.exe deploy/configure_runtime.py
$dc = @('compose', '--env-file', 'deploy/production.env', '-f', 'compose.production.yaml')
docker @dc up --build --wait --wait-timeout 180
docker @dc exec -T web python manage.py check --deploy --fail-level WARNING
docker @dc cp proxy:/data/caddy/pki/authorities/local/root.crt artifacts/production-local-ca.crt
curl.exe --cacert artifacts/production-local-ca.crt https://localhost:8443/health/operations/
```

The generator writes independent random secrets to ignored `deploy/production.env` exclusively; it refuses to overwrite an existing configuration. Restrict its directory ACL on Windows. Do not regenerate database passwords over an existing PostgreSQL/Redis volume: initialization values do not rotate existing credentials. Only the application password reaches app containers; the cluster administrator password is reserved for initialization and the explicit restore tool.

The example env file documents the variables. If setting values manually use independent URL-safe secrets, a Django key of at least 50 random characters and the full checkout SHA. The image revision label and application release ID must match the checkout. All application services share `resolve:RELEASE_ID`; service images use version-family tags and must be resolved/reviewed again before a hosted release. A SHA tag alone does not make an arbitrary local working tree immutable.

The HTTPS endpoint is `https://localhost:8443`; `http://localhost:8080` redirects there. Caddy issues a local certificate. The curl command explicitly trusts only the copied local CA for that invocation. Do not disable certificate checks or globally install a CA as part of this script. Browser trust and a public-domain certificate are separate deployment decisions. No Caddy CA private key is exported. PostgreSQL, authenticated persistent Redis, Gunicorn and the worker have no published ports. The runtime defaults to no OpenAI key/model and cannot call a model. The simulator is disabled on every application service.

## Access and a normal report

```powershell
docker @dc exec -T web python manage.py operator_access create --username first-operator --organization pilot --create-organization --credentials-file /app/artifacts/first-operator.json
docker @dc cp web:/app/artifacts/first-operator.json artifacts/first-operator.json
```

The copied file contains a bearer token. Keep it private, enter it only into the trusted operator UI, and never paste it into logs or a GitHub issue. The UI keeps it in tab memory. Operators are scoped to one organization. Use a valid `record_id,category,amount` CSV to exercise upload -> real queue -> worker -> verified report. The API and [operator guide](operator-workspace.md) explain the workflow. Provisioning does not create an administrator, usable password or cross-organization membership.

Revoke access using `docker @dc exec -T web python manage.py operator_access revoke --username first-operator`. Revocation deletes the token, disables the account, preserves attribution and denies future background authorization. For new credentials use a fresh named account, validate it, then revoke the former account. No SSO integration or external notification delivery is included.

## Health and recovery

Poll `/health/operations/` over trusted TLS. A 503 requires attention even if `/health/ready/` is 200: the latter checks DB/Redis only. Operations additionally requires fresh maintenance and an actual worker round trip on the current release. Container health checks query those same role heartbeats; a default 120-second window accommodates the bounded investigator. This is a coarse gate, not a proof that every task or tenant is healthy.

```powershell
docker @dc ps
docker @dc logs --tail 50 web worker maintenance
docker @dc exec -T web python manage.py recover_actions --limit 20
docker @dc exec -T web python manage.py recover_replacements --limit 20
docker @dc exec -T web python manage.py dispatch_pending --limit 20
docker @dc exec -T web python manage.py dispatch_investigations --limit 20
```

The maintenance service already runs these bounded commands every five seconds in this bundle, under one PostgreSQL advisory lock. Duplicate scheduler cycles skip work when that lock is held. Manual commands use the underlying business locks and idempotency checks. Restart a stopped service after correcting its dependency/configuration and confirm operations health returns. Compose does not restart an otherwise-running process solely because it is unhealthy. Notifications, on-call routing, metrics retention and automatic remediation of the host are deferred until a hosting decision.

Never treat a timed-out retry as permission to create another attempt. Preserve its action/execution/attempt and inspect the durable state; late completion can still be verified. Recovery never repeats a running model conversation. Detailed request bodies and exception messages are intentionally absent from operational logs; use generated request IDs and persisted business error codes.

Corrected CSVs use the same durable outbox and independent verifier. A replacement is tied to one original attempt; past its deadline the service suspends redispatch, escalates and retains an unknown result for later reconciliation. A late terminal result can still be verified. Do not create another upload to recover an unknown outcome. The [maintainer self-test guide](self-pilot.md) distinguishes local inline testing from real-worker Docker acceptance and from external-user evidence.

## Backup and isolated restore

```powershell
docker @dc run --rm backup
```

The tool uses PostgreSQL 17 `pg_dump` custom format with app credentials and excludes transient service-heartbeat rows. A fresh private directory under ignored `artifacts/backups/backup-ID` receives the dump, checksum, release/time manifest and finally `READY`. Partial bundles have no `READY`. The dump includes original CSV input, auth tokens, evidence and customer text: **it is not encrypted**. Restrict host access; an off-host encrypted copy, retention policy and recovery time/point objectives must be established before hosted/pilot operation. Raw dumps, local env files and credentials are never CI artifacts. Checksums detect corruption, not authenticity; restore only administrator-trusted bundles.

```powershell
docker @dc run --rm -e BACKUP_DIRECTORY=/backups/backup-ID -e RESTORE_DATABASE=restore_drill restore
```

Only a new `restore_` database name is accepted, with safe identifier characters and PostgreSQL length limits. Existing targets are refused. Restore checks the fixed dump checksum before `createdb`; it has no drop, `--clean` or active-database overwrite path. `pg_restore` is transactional and stops on errors. A failed restore may leave a newly created empty target; inspect it manually. No application services are repointed automatically. Restored objects belong to the restricted app role.

For a comparable snapshot, first stop inbound writes and worker/maintenance processes, then run `database_snapshot`, dump, restore and compare `database_snapshot` against the fresh database. The command hashes all Django model rows (including auth and binary inputs), omitting transient service heartbeats; it prints only counts and one digest. CI also independently verifies a known report after restore. A changing live database is not suitable for this exact digest comparison. Matching hashes do not by themselves establish all operational correctness.

Promotion of restored data is a separate operator action: stop current writers, preserve the original database, select the restored database explicitly, start with a fresh isolated broker/queue, review retained credentials and unresolved actions, and verify scope/report state before accepting traffic. Never attach a restored database to the old live queue. This runbook and scripts do not automatically discard, promote or drop databases.

## Release and rollback

Before a new candidate, retain the previous image and private env configuration. Build the new clean checkout first. Update only `RELEASE_ID` in the existing env; preserve secrets and database name. Stop proxy/web/worker/maintenance writers for the maintenance window, back up the database, then run migrations with the new image before starting all application services on it. Run deployment checks, dependency/operations probes, scope checks and a known report. Migration 0008 adds two tables and does not rewrite existing business rows.

Rollback is conditional on schema compatibility: stop writers, select the retained compatible image/release SHA and restart app services without reversing database migrations automatically. Confirm health and a known report. If compatibility is uncertain, keep the service unavailable and validate a fresh restore rather than guessing a destructive schema reversal. Image rollback is not data rollback. The current CI covers startup/migration/restore and restart behavior; it does not prove a future release's rollback compatibility or a real host's disaster recovery.

## CI evidence

`production-smoke` uses the real production settings, Gunicorn, WhiteNoise, Caddy local TLS, restricted PostgreSQL role, authenticated Redis, separate Celery worker and maintenance process. It provisions two organizations, checks scope/revocation, submits a report, stops/restarts a worker, resumes an approved retry automatically, and restores a real dump into a fresh database. Its retry failure is an explicitly labeled trusted CI fixture in a database whose name begins `resolve_ci_`; production HTTP fault controls remain disabled. No model is configured. `smoke_recovery --isolated-production` refuses normal database names or model configuration and is not a live-service health check.

Only `artifacts/production-smoke.json` is uploaded for 14 days. The report lists fixed check names, a release SHA and zero model requests; no dumps, tokens, customer rows or environment values are uploaded. PostgreSQL unit/concurrency tests and the existing demo Compose suite remain independent jobs. The holdout and paid-model evaluation gates remain untouched.

Backup behavior follows [PostgreSQL 17 pg_dump](https://www.postgresql.org/docs/17/app-pgdump.html) and [pg_restore](https://www.postgresql.org/docs/17/app-pgrestore.html); proxy bounds follow [Caddy request_body](https://caddyserver.com/docs/caddyfile/directives/request_body).
