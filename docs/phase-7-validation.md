# Phase 7 validation record

Date: 2026-12-14 (Asia/Tehran). The experiment infrastructure and offline compatibility study are implemented. Live-model quality/token/cost comparison and independent holdout confirmation remain pending at the maintainer's request to avoid paid API calls. Phase 7 is not marked fully complete.

## Implemented

- A frozen machine-readable experiment plan, committed in `e1529b5` before measurement.
- Lossless legacy/compact JSON tool-output profiles, frozen per investigation. Existing evidence and previously appended history are retained; the production default remains legacy.
- Nullable per-call context-byte telemetry recorded before provider I/O and a matching byte-budget check.
- Paired deterministic replay through the real loop, independent rules/triage grading, counterbalanced order, immutable report output, raw traces and source/data/configuration fingerprints.
- Decimal usage-based cost accounting with cached-input treatment, explicit rate snapshots, unknown totals after missing usage/model mismatch and undefined cost per zero executed resolutions.
- A file-only live scorecard enforcing matching experiment conditions and predeclared engineering gates, while retaining a separate holdout gate and no automatic promotion.

## Local evidence

The full local suite ran 177 tests: 170 passed and seven PostgreSQL concurrency cases were skipped on SQLite. The final scorecard-CLI case then passed in the focused eight-test accounting/scorecard suite. Tests cover Unicode/nested/error preservation, original history prefixes and opaque items, pre-provider byte limits, persisted call sizes, per-run profile freezing, corrupted-encoder detection, complete-cohort requirements, forbidden holdout/application/nonempty databases, exact cost arithmetic, incomplete/invalid usage, wrong model/prices, mismatched report fingerprints, insufficient/reused trials and report overwrite protection.

Ruff lint/format, Django system checks and migration-drift checks passed. Normal and evaluation databases applied migration 0007; historical rows are not backfilled. The model evaluation plan remains usable without API configuration.

The clean-source [published study](../evaluation/reports/context-json-v1/README.md) from `c9053d3` reports 45 original rules decisions and 135 paired trials (270 replays), all correct under the oracle with zero semantic differences, unsafe recommendations, candidate errors or business changes. The offline compatibility gate passed. Serialized synthetic context bytes decreased 0.80%; tool-output string bytes decreased 5.18%. Input-token savings, dollar savings and real inference latency remain unknown. Model requests and executed resolutions were zero; holdout was untouched.

A separate local rules regression under ignored `artifacts/evaluations/phase-7-rules-regression` remained 45/45 with zero unsafe recommendations/candidate errors and unused holdout. The existing published Phase 3 reference was not regenerated.

## PostgreSQL and Docker verification

[GitHub Actions run 49160960224](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49160960224) passed both jobs for implementation commit `c9053d3`:

- All 178 tests passed on PostgreSQL, including all seven concurrency cases and the final scorecard-CLI test.
- The offline context study passed its complete-cohort gate in both the PostgreSQL job's isolated evaluation database and the non-root Docker container. It made no model request and consumed no holdout.
- The rules baseline reproduced 45/45 with zero unsafe recommendations/errors in both environments.
- Docker served the operator shell/assets and passed the real Redis/Celery approved-recovery smoke: one approved retry, one verified resolution, two total attempts and no extra attempt from response replay. No model calls were made.
- Both jobs planned model evaluation with absent model/API configuration and zero network calls.

The archived local reference retains its original clean-source `c9053d3` manifest rather than assigning a later documentation commit to the measurement. CI replays and the synthetic reference are engineering evidence; they are not a paid model comparison.

## Open gates

The small byte change does not establish a token/cost benefit, improved model quality, or production reliability. The replay driver returns a recorded rules decision, so passing its oracle check cannot demonstrate model reasoning. The workload is authored simulator data with correlated variants. The legacy profile remains selected; no performance or pricing assertion is inferred from mock usage/rates in unit tests.

At least three separately authorized live paired trials, verified applicable price snapshots, measured provider usage/cache behavior and independent holdout confirmation remain necessary for full Phase 7 completion. A realistic separately versioned unstructured workload is also needed before claiming an LLM advantage over the 45/45 structured rules baseline. Operational hardening and a real-user pilot remain Phase 8/9 work.
