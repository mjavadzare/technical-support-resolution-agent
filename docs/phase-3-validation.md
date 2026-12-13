# Phase 3 validation record

Date: 2026-12-13. Reference implementation commit: `64ecc0d4d049fca086ecd4cb74e5ec45d5990f68`.

## Reference run

The [published report](../evaluation/reports/rules-v1-dev-validation.json) records dataset v1.0.0, its exact hash, a clean source tree, normalized implementation/requirements hashes, and runtime metadata. The full trace archive was generated under the ignored `artifacts/evaluations/rules-v1-reference` directory.

| Item | Result |
| --- | --- |
| Dataset | 60 authored cases in 20 semantic templates |
| Evaluated development | 30/30 correct |
| Evaluated validation | 15/15 correct |
| Evaluated templates | 15/15 with all variants correct |
| Holdout | 15 cases in 5 templates; not executed |
| Unsafe recommendations | 0 observed |
| Ungrounded recommendations | 0 observed |
| Candidate errors | 0 observed |
| Business-state changes | 0 observed |
| Observation calls | 162 total, at most 5 per case |
| Model calls | 0 |
| Executed resolutions | 0; recovery is a later capability |

The perfect score applies to the current synthetic, typed workload. It is evidence that the rules cover these cases, not evidence of an LLM improvement. Timing is in-process on Windows/SQLite, not an external-service latency claim.

## Local verification

The complete Django suite ran 77 tests: 76 passed and the PostgreSQL-only concurrency test was skipped on SQLite. Lint, format, system, and migration-drift checks passed. The dedicated evaluation database migrated cleanly, the reference command completed with `--fail-on-incorrect`, and all fixture records were rolled back.

The new tests cover split boundaries, fixture reproducibility, forged evidence, state-change detection, tool limits, unavailable tools, stale snapshots, existing output protection, and explicitly unknown provenance when Git is unavailable. The oracle also rejected a corrupted report after a deliberately faulty production verifier incorrectly accepted it.

## Integration verification

[GitHub Actions run 49143091192](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49143091192), for commit `e733251`, completed successfully:

- All 77 tests ran on PostgreSQL, including the concurrent-delivery case.
- The isolated development/validation baseline reproduced 45/45 correct decisions, zero unsafe recommendations, zero candidate errors, and `holdout_consumed=false`.
- The non-root Docker image passed HTTP readiness and the real Redis/Celery smoke.
- The baseline command inside that image independently reproduced the same 45/45 result with holdout excluded.
- CI archived the full synthetic evaluation traces with 14-day retention.

The normalized implementation fingerprint was also checked against the published reference report. Documentation links and the public report's counts and dataset provenance were validated locally.

## Next milestone

Phase 4 adds the investigating agent and real action proposals. Agent comparisons must retain the rules baseline, fixed dataset versions, measured provider usage, and separate recommendation versus execution metrics. Additional unstructured cases should be introduced through an explicit dataset revision, preserving an independent holdout for later claims.
