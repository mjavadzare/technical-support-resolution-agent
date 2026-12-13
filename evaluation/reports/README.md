# Published rules baseline

[rules-v1-dev-validation.json](rules-v1-dev-validation.json) records one deterministic trial on 45 synthetic development and validation cases, covering 15 semantic templates. All 45 recommendations matched the authored labels and evidence requirements. No unsafe recommendations, unsupported citations, candidate exceptions, or business-state changes were observed in this run.

The 15 holdout cases were excluded. The dataset is author-known, with correlated variants inside each template. These results establish correctness on this structured workload; they do not estimate production or unseen-case accuracy.

The policy recommended four retries, verified four existing reports, requested seven input corrections, escalated 27 cases, and recommended waiting on three jobs. Recovery actions and ticket transitions were not executed, so these are not 45 resolved tickets.

The manifest identifies the exact committed implementation and dataset hash. In-process timings reflect the recorded Windows/SQLite run and include audit writes. Model calls and model cost are zero; infrastructure cost is unmeasured. Full synthetic traces remain in the original local artifact directory and in temporary CI artifacts for independently reproduced runs.

Reproduce using the commands in [the runbook](../../docs/evaluation-runbook.md). Baseline outputs should agree on decisions and scores; UUIDs, timestamps, timings, and environment metadata can differ.

The current rules already cover the typed fixture decisions. Phase 4 should investigate realistic language and evidence ambiguity, compare the agent with this baseline, and justify any added model cost through measured utility. Preserve the unused holdout partition when developing those experiments.
