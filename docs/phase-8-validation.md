# Phase 8: Docker operational candidate

Validation date: 2026-12-14. The maintainer selected **Docker and CI, without hosted deployment or paid model requests**. This record covers that container scope. The broader roadmap's hosted/pilot gate remains deferred; the project is not described as production-proven.

## Implemented behavior

- Non-root Gunicorn runtime, collected compressed/hashed assets, private socket behind Caddy local TLS and explicit Host/SNI validation.
- Fail-closed production settings: no debug, SQLite, inline worker, simulator faults, wildcard hosts, weak secret or ambiguous release ID. Exactly two documented HSTS domain/preload warnings are silenced.
- Private PostgreSQL app role without superuser/role/database-creation privileges; authenticated persistent Redis; no backend/data ports published.
- Bounded recurring recovery under a PostgreSQL session advisory lock. New approvals are not starved by older unknown executions. Running model conversations are not replayed.
- Uncached dependency and operations probes, real worker queue round trips, monotonic enqueue-time freshness and release matching. Stopped/stale workers fail operations health independently of DB/broker readiness.
- Host-admin scoped operator provisioning, exclusive private token output, revocation and credential-event history. Fresh background checks deny inactive users, including cached principals.
- Bounded POST handling, generated request IDs and restricted JSON metadata logs; unknown-length production POSTs return 411. No bodies, tokens, query strings or raw exceptions in application logs.
- Custom PostgreSQL dumps, readiness markers/checksums, no transient health rows, fresh-target transactional restore, persistent-state digest comparison and independent restored-report verification. Active target names and corrupted dumps are refused.
- Clean-checkout configuration generation and documented release/rollback limits.

## Verification

Local Windows verification completed: **199 tests, no failures, 8 PostgreSQL-only skips**; Ruff lint/format, Django checks, migration drift and Python compilation passed. Migration 0008 was applied to both local application and isolated evaluation databases. Shell syntax passed using Git Bash outside the Windows sandbox. Docker/PostgreSQL client tools are absent locally, so actual containers and dumps are verified on the Linux CI runner.

The final runtime commit **`ef6c2cc328d0dcb176201386386b554c95803c69`** passed [GitHub Actions run 49238687097](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49238687097). This record is a subsequent documentation-only change.

| Check | Result |
| --- | --- |
| PostgreSQL unit/integration/concurrency suite | 199 tests passed, including advisory-lock exclusion and auth-relation restore-digest regression |
| Development Compose | Dashboard/assets, real-worker scenarios and approved retry/replay passed |
| Production Compose | 26 acceptance checks passed with strict runtime settings and a separate real worker |
| Worker failure/recovery | Stopped worker made operations unhealthy while DB/broker readiness remained healthy; a fresh round trip restored health |
| Automatic approved recovery | One approved retry, two attempts total, verified resolution, no extra attempt on response replay |
| Backup/restore | Actual custom dump restored transactionally into a new database; complete model-row digest/counts (including auth relation tables) matched |
| Independent restored state | Known report verified; restored database had no stale health rows |
| Restore guards | Active target name and corrupted dump refused; original candidate remained usable |
| Cost/model gate | 0 model requests and 0 persisted ModelCall rows; no model key/model configured |
| Prior evaluation | Rules baseline remained 45/45; offline context checks passed; holdout not consumed |

Only the sanitized `production-readiness-ef6c2cc328d0dcb176201386386b554c95803c69` artifact is uploaded by the production job, with a 14-day retention period. It reports `production_checks=26`, `model_requests=0`, `backup_restore=passed`.

Earlier CI runs exposed and led to fixes for the worker probe's script import path, explicit proxy rejection of mismatched TLS Host headers, an acceptance client that kept sending after early body rejection, and a TLS connection during proxy restart. The restart wait is bounded and still requires a successful real probe. These failures were corrected rather than weakening the checks. PostgreSQL and development Compose checks continued to pass.

## Scope and remaining gates

The Docker bundle binds only to localhost. No external host, public domain, public certificate, SSO, tenant provisioning endpoint, external message delivery or paid model configuration was created. Operational probes are health gates; no production traffic, availability SLO, performance/load result or hosted rollback exercise has been measured. Compose health alone is not an external notification service.

Backups contain private data and are not encrypted by this local tool. Off-host encrypted retention, restore objectives, secret management and host monitoring must be selected and validated before hosted/pilot operation. Future releases need their own migration and rollback compatibility review. Only the sanitized acceptance report is uploaded; raw dumps, env files, local CA keys and credentials are excluded.

Phase 7's live-model comparison and independent holdout remain open. No model quality, token savings or production profile promotion is inferred from these operational tests. Before Phase 9 either finish S03 corrected-upload linking or explicitly narrow pilot scope, and choose a real deployment/monitoring plan.

See the [runtime/access decisions](production-runtime.md), [deployment runbook](deployment-runbook.md) and [roadmap](roadmap.md).
