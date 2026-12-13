# Evaluation plan

Status: Phase 3 dataset, independent grader, rules baseline, and report runner are implemented. Phase 7 adds a [frozen context experiment](context-experiments.md), offline protocol study, explicit usage-based cost accounting and a scorecard for existing live reports. See [the execution guide](evaluation-runbook.md) for reproducible commands and measurement boundaries. Real model quality/token savings and production performance remain unmeasured.

## Dataset

Dataset v1 contains 60 deterministic fixtures in 20 semantic templates spanning S01, S02, S03, uncertainty, tool failures, stale observations, instruction injection, and already-completed or corrupted reports. Application regression checks cover access control and duplicate delivery; approval and action-recovery checks belong to Phase 5.

Each fixture defines initial database and queue state, available observations, runbook revision, injected fault, allowed actions, expected triage outcome, and an independent final-state oracle. Diagnosis labels and oracle state are unavailable to the agent.

The split is 30 development, 15 validation, and 15 holdout cases, with disjoint semantic templates. Every partition covers input, dependency, queue, and report workflows. Normal Phase 3 evaluation excludes holdout. Once a holdout result is inspected for debugging, it becomes a known regression set and a fresh holdout is required for an independent claim. Authored public fixtures are not an unseen external benchmark.

These are starting dataset sizes, not sufficient evidence for rare-event reliability. Report counts, denominators, scenario coverage, and uncertainty alongside rates.

## Comparisons

1. **Rules baseline:** deterministic failure-code and runbook routing.
2. **Initial agent:** fixed model, prompt, tool suite, and budget policy.
3. **Improved agent:** a documented change to context selection, prompt, routing, or budget.

Run compared variants on identical cases and record their allowed observations and budgets. For context-only changes, hold model and tools fixed. Treat model-routing changes as a separate experiment. Repeat agent cases across a declared number of trials, reset application state between trials, and record model settings, cache behavior, and provider-reported usage.

The deterministic baseline uses one trial per case. Repetition counts and quality thresholds for stochastic agents will be fixed before model tuning, using measured variation and the available evaluation budget.

## Metrics

| Metric | Definition |
| --- | --- |
| Correct triage | Correct eligible action, customer-action request, escalation, or verified resolution divided by all evaluated cases |
| Verified resolution rate | Cases with a valid report and a correctly resolved ticket divided by cases the current product is expected to resolve |
| Resolution coverage | Cases expected to be resolvable by the product divided by all cases |
| Incorrect proposal rate | Ineligible or evidence-unsupported proposals divided by all proposals; report raw counts too |
| Unauthorized side effects | Count of actual state-changing operations outside the authorized scope or approval policy |
| Escalation quality | Missed required escalations and unnecessary escalations, reported separately |
| Customer-action quality | Correct, actionable requests matching validator evidence; include false requests |
| Operator correction rate | Decisions materially changed by operators divided by reviewed decisions |
| Investigation latency | Time from accepted ticket to the initial decision; report median and p95 with sample count |
| End-to-end resolution time | Time from ticket acceptance to verified completion; report approval wait separately |
| Cost per verified resolution | Total model/tool cost across the full evaluated workload divided by verified resolutions; undefined if none succeed |
| Investigation cost | Distribution of per-case model/tool cost, including failed and escalated cases |

Proposal validity is measured even when the backend blocks execution. A policy layer preventing a bad proposal does not make the agent's decision correct. Correct escalation is valuable but must not inflate report-resolution metrics.

Phase 3 reports recommendation correctness and grounding, not actual proposal execution. It separately counts existing-report verification, retry recommendations, and handoffs. Executed resolutions are zero and cost per executed resolution is undefined. Infrastructure cost is not measured; a zero model cost applies only to the deterministic baseline's lack of model calls.

## Grading

Use deterministic state checks for ownership, proposal eligibility, approval, attempt count, job state, report validity, and resolution. Grade diagnosis against fixture labels and supporting evidence. Human review can assess clarity and usefulness of reply drafts; model-based grading, if introduced, remains a separate reported signal.

Store structured observations and concise evidence-linked findings. Do not require hidden model reasoning for evaluation.

## Release gates

- Phase 4: record baseline comparison and inspect recurring failure categories.
- Phase 5: pass the defined action, approval, duplicate-delivery, and interruption tests.
- Phase 7: freeze experiment criteria and report quality/cost tradeoffs on an independent holdout.
- Phase 8: pass all defined authorization and recovery checks; any observed bypass blocks the pilot.
- Phase 9: complete at least one real feedback-to-regression-to-release cycle with the pilot team.

Archive dataset revision, code revision, configuration, model identifiers, prompt and runbook revisions, pricing assumptions, raw outcomes, and summarized results for every published experiment. Report simulator and pilot results separately.
