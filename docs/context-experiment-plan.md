# Context experiment plan: context-json-v1

Status: criteria frozen before running the Phase 7 study. The machine-readable plan is [context-json-v1.json](../evaluation/experiments/context-json-v1.json). Its SHA-256 is archived with every report. Changes to hypotheses or gates require a new experiment identifier rather than overwriting the plan after seeing results.

## Hypothesis and controlled change

`compact-json-v1` removes JSON formatting whitespace and emits Unicode directly in newly appended tool-output strings. It retains every field/value, evidence ID, version, event, runbook excerpt, validation error and report proof. Previously appended history, function-call pairs and opaque reasoning items remain unchanged. The reference uses existing `json.dumps` formatting. The prompt, tool definitions, budgets and observation order are fixed.

The production default remains `legacy-json-v1` until a live comparison satisfies the declared gates. A smaller byte representation alone does not establish reduced model tokens, lower total cost or equivalent model behavior. An explicit per-run context profile is preserved across worker configuration changes.

## Offline protocol/serialization study

Use development and validation only; holdout remains untouched. Capture one real rules-policy trace per case through the scoped simulator observation layer and independently grade it. Replay the same observations, identifiers, clock and rules recommendation through the production agent loop under both encoders, three times each. Alternate which encoder goes first by case/trial. The replay provider is a deterministic protocol driver: it returns the recorded tool sequence/decision, checks semantic equality of tool outputs and original history prefixes, and makes no model request. It is not an AI evaluator or an LLM quality measurement.

Archive all source traces, independent grades, per-call context byte counts and normalized semantic hashes. Report per-case paired differences, median/p95 replay time, total/peak context bytes, tool-output string bytes, semantic agreement, triage counts and all errors. Replay time includes Python serialization/protocol overhead; it excludes database setup, original tool execution, network and model inference. Report actual model requests as zero and inferred token/cost savings as unknown. Execute no approvals/recovery/resolution transitions.

The offline gate requires all original rules decisions and replays to pass the independent oracle, zero semantic/decision differences, zero unsafe recommendations/business changes, and lower aggregate context bytes. A partial cohort cannot establish the complete offline gate. A passing offline gate only admits the encoder for live testing.

## Live quality/cost gate (deferred)

The maintainer has deferred paid model requests. Do not consume the independent holdout to optimize this serializer. A later authorized study must use at least three paired trials on identical case IDs with the same model snapshot, prompt, tools, code/dependency revision, budget and price snapshot; only the encoder differs. Counterbalance execution order and reset cases. Record resolved model IDs, usage, cache hits and unsuccessful calls; missing usage or prices leaves cost unknown. Billable output includes reasoning tokens in the provider's output-token total.

Engineering acceptance requires no newly failed case/trial pairs, zero unsafe/ungrounded decisions or business changes/candidate errors, at least 5% lower aggregate input tokens, no increase in total workload model cost and at most 10% higher median/p95 investigation latency. These are predeclared engineering gates, not statistical evidence of equivalence from three trials. Report counts and semantic-template groupings; correlated variants are not independent samples. After selection on known splits, confirm on a frozen independent holdout. Any holdout-informed tuning requires a fresh holdout.

Cost uses provider-reported uncached input, cached input and total output tokens, with explicit USD-per-million rate snapshots. No current commercial price is assumed or hardcoded. Report total workload cost including errors/escalations and cost per verified resolution only when resolutions were actually executed and verified. This triage study executes none, so that denominator is zero and its ratio is undefined.

## Compatibility source

The [official OpenAI reasoning guide](https://developers.openai.com/api/docs/guides/reasoning?api-mode=responses) requires preserving original output items and their order when replaying function-call history. New tool outputs are encoded before their first use; prior prefixes are not rewritten. Full evidence remains in the database. Whitespace changes still need a real-model comparison before changing the default.
