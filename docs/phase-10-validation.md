# Phase 10: hiring reviewer package

Validation date: 2026-12-14. The package is ready for an authorized reviewer. Public repository access, license selection and a recorded public demo remain publication work. Phase 9's actual participant feedback/release/retest cycle, live model evaluation and hosted operation remain open; presenting the project does not close those gates.

## Delivered

| Artifact | Review purpose |
| --- | --- |
| [Repository README](../README.md) | Product behavior, fastest executable entry point, evidence and scope |
| [Isolated showcase](showcase-reproduction.md) | One command, disposable storage, no model/broker/app credentials, bounded machine-readable results |
| [Architecture](architecture.md) | Authority boundaries, durable intent, stale reasoning, interrupted work and source map |
| [Case study](case-study.md) | Measured populations, linked raw results, design choices and unresolved evidence |
| [English demo script](demo-script.md) | Four-minute walkthrough, optional UI segment and sixty-second explanation |
| [Hiring kit](hiring-kit.md) | Role-specific resume bullets, project card and grounded interview answers |
| [Preserved CI evidence](evidence/showcase-v1/README.md) | Raw sanitized showcase/production reports and source/run/checksum provenance |

No public repository, license grant, hosted site, outreach message, actual resume submission or recorded video was created. The English script is ready to rehearse; it is not described as a recording.

## Runtime and isolation checks

Implementation commit `94333c654ad5c4d721c4437c67af17c3ce6d1813` passed [GitHub Actions run 49260571217](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49260571217). All three jobs passed:

- **PostgreSQL:** 222 tests, including the new isolated-process showcase regression and refusal of application settings; clean-source showcase, baseline and context reproduction passed.
- **Development Compose:** operator shell/assets, real worker scenarios, approved retry/replay and offline evaluation passed.
- **Production Compose:** 33 checks covering local trusted TLS, request/access boundaries, real workers/maintenance, approved recovery, corrected-upload replay, scoped automated feedback, revocation and actual guarded fresh-database restore passed; zero persisted model calls.

Local Windows verification passed 222 tests with 10 PostgreSQL-only skips, Ruff lint/format, Django checks and the clean-source showcase. No schema changes were needed. The showcase's output recorded `working_tree_dirty: false`, real verified results and zero model calls. It did not touch the existing application/evaluation databases.

The integration test launches a child process with unusable application database/broker credentials, a configured model sentinel, disabled simulator/inline flags and an invalid context profile. The isolated profile overrides those inputs and excludes `.env`; the demo still completes in memory. The test checks bounded exports, expected report values, preserved input, replay/stale/access behavior and refusal to overwrite the existing output. Calling the command under ordinary application settings is refused before migration or demo writes.

Reports contain only explicitly selected authored-workflow fields. Tokens remain in the disposable database, private notes are excluded, and no holdout or model call is executed. The showcase does not start an HTTP server: `in_process_drf_client` and `inline` are explicit in the JSON. Real transport, PostgreSQL concurrency and operations are covered separately by CI.

## Presentation checks and limits

Relative Markdown/code/evidence links and copied report checksums were checked. The resume bullets map to implemented code and measured results. The rules score is labeled deterministic and authored; the 0.80% result is synthetic context **bytes**, not tokens or dollars; the 33 operational checks are container acceptance, not a production reliability claim. No employers, job titles held, user counts, business impact or deployment metrics were invented.

An owner decision is still needed for public visibility and licensing; an actual recording needs a rehearsal/recording session. Until then, share this package only through authorized repository access. Future user/model/deployment evidence should update the ledger with its own source, population and limits rather than reclassifying automated acceptance as a pilot.
