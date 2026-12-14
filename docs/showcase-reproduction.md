# Reproduce the reviewer showcase

This is the fastest executable path through Resolve's business workflow. It uses real authorization, API views, persistence, report calculation and verification with authored fixtures and a synthetic recovery decision. It makes **zero model requests**, needs no Redis/Docker/API key, and uses disposable in-memory SQLite. It does not start a server or use the application database.

## Fresh checkout

Repository access is currently required; the repository has not been made public. Use Python 3.13 and Git. Clone the repository through your authorized GitHub access, then enter its root.

Windows PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py showcase --settings=support_agent.showcase_settings --output artifacts/showcase
```

macOS/Linux:

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py showcase --settings=support_agent.showcase_settings --output artifacts/showcase
```

Dependency installation downloads packages. Showcase execution itself does not contact a model or broker. No `.env`, migration step or credential preparation is needed: the command migrates its own disposable database and ends with `"showcase": "passed"`. The dedicated profile overrides inherited database/broker/model configuration and skips `.env` loading. It is a CLI demonstration profile, never a web/worker deployment configuration.

## What to inspect

The command writes exactly two bounded artifacts:

- `artifacts/showcase/report.md`: readable observed checks and their limits.
- `artifacts/showcase/report.json`: source commit/dirty flag, requirements hash, Python/Django versions, execution mode and measured workflow results.

| Demonstration | Expected observation |
| --- | --- |
| Simulator | One verified valid report, two typed failures and one intentionally held queue case |
| Approved recovery | Synthetic proposal, real operator approval, one retry, two total attempts, verified resolution |
| Retry response replay | Zero extra attempts |
| Corrected upload | New job linked to the same case, original bytes preserved, independently verified three-row report totaling 30.00 |
| Upload response replay | Same new job; zero extra jobs |
| Review/session policy | Premature completion, stale feedback and conflicting replay refused; automated feedback persists |
| Organization boundary | Foreign case/session reads return 404 |
| Measurement boundary | Zero persisted model calls; no holdout or participant evidence |

The report contains no auth tokens, usernames, raw input bytes, private feedback notes or database dump. Generated tokens exist only inside the disposable process database. The CSV/report values are authored fixtures, not customer data. The command refuses any persistent application database and never imports a local credential file.

Source attribution requires a clean Git checkout. For development only, `--allow-dirty` permits an explicitly labeled dirty run; do not present it as a released-source reference. Existing output directories are refused before running the demo. For another run choose a fresh path, for example `--output artifacts/showcase-retest-02`; the tool does not delete or overwrite previous evidence.

## Validation and interpretation

CI runs this command from a clean checkout and uploads only its two sanitized reports as `reviewer-showcase-COMMIT`, retained for 14 days. An integration test injects unusable application DB/broker/model configuration into a child process, checks the isolated run and bounded exports, then confirms overwrite refusal. The standard application profile is refused before migrations or demo writes.

These are in-process DRF requests with real token authentication and inline product tasks. They do **not** establish real HTTP/TLS transport, Redis delivery, PostgreSQL row-lock behavior, model decision quality, human usability or hosted reliability. The separate [Docker/CI validation](phase-9-validation.md), [baseline results](../evaluation/reports/README.md) and [context study](../evaluation/reports/context-json-v1/README.md) supply their own evidence and limits.

For an interactive walkthrough use the [operator demo](operator-workspace.md); for operational reproduction use the [production runbook](deployment-runbook.md). Keep those modes distinct when presenting the project.
