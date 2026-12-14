# TypeScript and evaluation validation, 2026-12-14

This milestone implements shared engineering infrastructure and records the proposed clinical direction. The running application remains the support-resolution simulator.

## Implementation and evidence

| Change | Validation |
| --- | --- |
| Strict TypeScript operator source and self-contained Zod bundle | Typecheck and generated-bundle byte check pass; 8 Node tests pass |
| Runtime API boundary | Adversarial authorization, scope, proof and nullable-state cases; actual Django responses checked by compiled TypeScript through proposal, approval, execution, paused run and corrected input |
| Browser behavior | Persian sign-in and completed corrected-input history; draft survives Japanese, English, Dutch, German and Persian switches |
| Human approval/execution | Separate synthetic Persian fixture approved then executed through the UI; backend confirms resolved ticket, succeeded action, exactly 2 attempts, passed proof, 3 rows and total 30.00; zero model calls |
| Build/runtime integration | Node build stage; final Python image serves one generated script and CSS with hashed manifest assets; no Node runtime service |
| Evaluation review gates | 9 focused tests; matched source/dataset/grader/runtime checks; malformed/partial/holdout reports rejected; critical failures and inadequate evidence block review eligibility |
| Collected comparison | Two clean-source rules runs each score 45/45; 15 template units yield an 18.10% upper diagnostic and blocked eligibility; [actual reference](../evaluation/reports/review-gates-v1/README.md) |

Local Python validation ran **250 tests**, with 10 PostgreSQL-only skips on SQLite. Ruff lint/format and migration checks passed. PostgreSQL execution, development Compose and production Docker all passed in [CI run 49293234194](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49293234194), at source `fd3ef9f6b51123a142d04e93872cec0b8eeced2e`: 250 Python tests and 39 production checks including real worker, multilingual profiles, TLS and backup/restore. This records that exact source; later changes have their own runs.

The final browser refinement at `867887f44b7313e529388a54ab01d42191252af3` clears a contract fault only after the response passes the current request's case/sequence guard. Typecheck, 8 Node tests and bundle equality pass for that revision. Startup also keeps sign-in disabled until handlers are installed. Temporary diagnostic scripts were removed.

Browser fixtures and synthetic feedback are separate from the maintainer's real self-test. At the final data check, the actual self-test still had zero corrected uploads and no submitted feedback. No participant feedback, live linguistic quality, model benefit, clinical usefulness, paid API use or hosting was inferred from these checks. Historical showcase evidence remains unchanged.

## Domain scope

[The job-skill mapping](job-skills-mapping.md) identifies implemented evidence and gaps. [The clinical design](clinical-direction.md) defines C1–C7, beginning with synthetic referral-packet completeness and source-linked human review. No clinical module, FHIR connector, patient-data processing, diagnosis, treatment, voice system, GPU serving or fine-tuning is implemented by this milestone.
