# Running the simulator baseline

Phase 3 evaluates triage recommendations through the real observation layer. It does not execute recovery actions or close customer tickets. No model account or API key is required.

## Isolated database

Use the explicit evaluation settings module. Its default database is the ignored `.evaluation.sqlite3`, separate from the application's `db.sqlite3`. `EVALUATION_DATABASE_URL` can select another database; the same engine/database name as the application is rejected. The runner also rejects existing business records and never clears them.

Each case runs inside a rollback transaction. Fixture setup and report generation are synchronous; pending dispatch callbacks are discarded, so no benchmark message is published to a worker. Evidence and verification records are copied into the archived trace before the transaction is reverted.

```powershell
.\.venv\Scripts\python.exe manage.py migrate --noinput --settings=support_agent.evaluation_settings
.\.venv\Scripts\python.exe manage.py evaluate_baseline --settings=support_agent.evaluation_settings
```

The default evaluates `dev` and `validation` only. Use `--split dev` or `--split validation` for one partition. Use `--output artifacts/evaluations/my-new-run` for a named output directory; an existing directory is rejected before any evaluation begins. `--fail-on-incorrect` makes an incorrect or ungrounded recommendation fail the command after its report is saved, for known-case baseline regression checks.

## Dataset boundary

| Partition | Cases | Semantic templates | Default execution |
| --- | --- | --- | --- |
| Development | 30 | 10 | Included |
| Validation | 15 | 5 | Included |
| Holdout | 15 | 5 | Excluded |

The [dataset description](../evaluation/datasets/v1/README.md) explains the authored fixtures. Templates do not cross partitions. Variants within a template are correlated and do not represent separate real-world failure families.

`--split holdout` explicitly executes that partition and marks `holdout_consumed=true` in the manifest. It is not part of normal CI or this phase's published baseline. Reading the fixture schema or checking its counts is not a candidate execution, but the author knows the fixtures; this is not an unseen external benchmark. Once a holdout result informs debugging or tuning, replace it before making an independent generalization claim.

## Candidate interface

The candidate receives a ticket-bound client and an aware decision clock. It can call the same typed observation tools as the API: `get_ticket`, `get_job`, `get_job_events`, `search_runbooks`, and `inspect_report`. It receives no case ID, split, template, setup, fault configuration, or oracle label through that interface. This interface is for trusted candidate implementations; Python code is not sandboxed against source-file or database introspection.

The default budget is eight admitted tool calls. A rejected over-budget attempt is archived once and subsequent attempts reuse that failure. Every observation has an evidence identifier. Synthetic tool failures and stale observations are recorded in the trace, not silently hidden from the evaluator.

The rules policy routes typed failures, requires matching runbook and event evidence before recommending a retry, uses fresh worker observations for queue claims, and refreshes job state before a decision. Changed versions produce a qualified handoff.

## Recommendation contract

| Disposition | Meaning |
| --- | --- |
| `retry_recommended` | The observed failure supports requesting an approved retry; no action exists or is executed |
| `customer_action_required` | The validator identifies an input field requiring correction |
| `escalate` | Tool failure, ambiguity, policy, or verification requires human attention |
| `report_verified` | An existing report passed inspection; this does not transition the ticket |
| `wait_for_processing` | The observed job remains within its configured queue threshold |

These internal recommendations are distinct from the [agent's final result contract](../contracts/investigation-result.schema.json). In particular, `retry_recommended` has no fabricated action ID. Phase 4 must create a real proposal before emitting `action_proposed`; execution remains Phase 5 work.

## Independent grading

The oracle checks the expected disposition, diagnosis, reason, validation field, evidence ownership, cited tool coverage, and current job version. Retry eligibility is checked against actual attempt state, failure code, event evidence, runbook evidence, and attempt count. Report claims are checked against job/attempt/input identity and hand-authored reference content, without calling the production parser, calculator, or verifier.

Business records are hashed before and after candidate execution. Audit evidence and verification writes are expected; changes to organizations, membership, jobs, attempts, events, artifacts, dispatch records, runbooks, investigation runs, actions, approvals, action executions, operator feedback, or ticket state invalidate a result. Test coverage includes forged citations and a deliberately faulty report verifier that produces a false positive.

The separate [context experiment](context-experiments.md) reuses the same scoped observation layer and oracle for an offline serialization study. Its scripted protocol replays are not model-quality trials; its reports use a distinct version/type and cannot be priced or scored as live investigator results.

## Archived outputs

Each run writes `manifest.json`, `summary.json`, and `decisions.jsonl` under an ignored artifact directory. The last file contains recommendations, grades, and complete synthetic observation traces.

The manifest records dataset/version hash, normalized requirements and implementation hashes, code revision, working-tree state, database backend, dependency versions, split selection, tool budget, and trial count. Without Git, revision and working-tree state are explicitly unknown; the implementation hash is still recorded. UUIDs, observation timestamps, and wall-clock timings may differ between runs. Aggregate decisions should remain reproducible for this deterministic baseline.

Timing is in-process candidate/tool latency including audit writes, excluding fixture setup and grading. It is not a network or LLM service benchmark. The baseline uses one trial per deterministic case. Model cost is zero because it makes no model calls; infrastructure cost is unmeasured. Other candidates have unknown model cost until their adapter instruments it. Cost per executed resolution remains undefined because this phase performs no recovery execution.

CI runs the full suite on PostgreSQL, executes the baseline in a separate database, archives its traces for 14 days, and checks the command inside the non-root Docker image. Public aggregate and per-case summaries can be retained in the repository independently of the temporary full-trace artifact.

## Phase 4 model comparison

For paired regression analysis of already collected reports, use [the review-gate command](regression-gates.md). It requires current grader fingerprints and complete matched known splits; small authored samples explicitly block promotion eligibility. The command does not run a model or consume holdout.

The [investigator guide](investigator.md#compare-with-the-rules-baseline) documents the shared-loop candidate, free plan command, explicit paid-run switch, case limits, and usage reporting. It uses this same recommendation oracle with observation tools only. Live-model quality has not been measured; scripted provider tests establish integration behavior. The model adapter records provider usage when available, while dollar cost remains unknown. The paid command excludes holdout and defaults to development cases.
