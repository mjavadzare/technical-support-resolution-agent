# Context, usage and cost experiments

Phase 7 implements a reproducible offline study, per-call context telemetry, explicit token-cost accounting and a scorecard for later live comparisons. The [frozen plan](context-experiment-plan.md) defines the gates. Live model and independent-holdout confirmation remain deferred; the production profile is unchanged.

## Run without model access

No model key, model name, tokenizer download or additional dependency is required:

```powershell
.\.venv\Scripts\python.exe manage.py migrate --noinput --settings=support_agent.evaluation_settings
.\.venv\Scripts\python.exe manage.py evaluate_context --plan
.\.venv\Scripts\python.exe manage.py evaluate_context --settings=support_agent.evaluation_settings --output artifacts/evaluations/my-context-study --fail-on-regression
```

Use a fresh output directory. The command rejects the application database and any nonempty evaluation business database; it never clears data. Each case runs in a rollback transaction and its pending callbacks are discarded. A plan creates no provider or database fixtures. `--split dev` and `--split validation` select known partitions; there is no holdout option. `--case-limit 1` is useful for debugging, but partial cohorts cannot pass the complete offline gate.

Each case captures one real rules-policy tool trace and an independent grade. Both encoders replay precisely those observations through the production loop, three times each, alternating order. The fixed replay provider checks decoded observations and unchanged history prefixes, including synthetic opaque reasoning items. It returns the previously recorded rules decision. Agreement measures serialization/protocol preservation, not a model's ability to reason or resist injection. The original rules policy remains separately graded by the oracle.

Reports contain `manifest.json`, `summary.json` and `decisions.jsonl`. They archive plan/data/source/dependency hashes, prompt/tool versions, exact case IDs, full synthetic observation traces, independent grades, alternating trial order, paired deltas, per-step context byte counts and semantic hashes. Errors remain in the report and fail the gate. The CI run uploads its report for 14 days.

## Published offline reference

The [reference archive](../evaluation/reports/context-json-v1/README.md) was generated from clean commit `c9053d3` on 2026-12-14 in Tehran. It covers 45 known cases and 135 paired trials. All 270 replays preserved the recorded decision and passed the oracle; there were zero semantic mismatches, unsafe recommendations or business-state changes. No model requests or recovery actions were executed.

| Measurement | Legacy JSON | Compact JSON |
| --- | ---: | ---: |
| Cumulative serialized context bytes across replay steps | 3,436,056 | 3,408,447 |
| Cumulative tool-output string bytes across replay steps | 532,794 | 505,185 |
| Peak serialized context bytes in one replay step | 8,277 | 8,147 |
| Correct replays | 135 / 135 | 135 / 135 |
| Local replay median / p95, ms | 1.287 / 1.840 | 1.288 / 1.805 |

Tool-output bytes decreased **5.18%**, while the total synthetic context envelope decreased **0.80%**. Tool schemas, instructions and history overhead still dominate. Cumulative measures count the history sent again at each step; they are not unique database evidence size. These envelopes contain a scripted tool conversation and synthetic opaque items, not a captured model conversation. Repeated trials are correlated and do not increase the independent case count.

The small byte reduction is a compatibility result, not evidence of token savings or lower inference latency. The local timing difference is too small and too different from a real provider workload to support a performance claim. Actual input/output/cached tokens, monetary savings and the live 5% input-token criterion remain unmeasured. No encoder was promoted.

## Production telemetry and profiles

`INVESTIGATION_CONTEXT_PROFILE` defaults to `legacy-json-v1`. `compact-json-v1` is an opt-in candidate for a later authorized experiment. Unknown profile names fail configuration validation. Each newly created investigation freezes its profile and encoder version; changing the server setting does not rewrite an already queued run. Older runs without these fields use the legacy profile.

Each model-call attempt records `context_bytes` before provider I/O. It measures compact UTF-8 serialization of the `instructions`, `tools` and `input` envelope, including formatting inside tool-output strings. It excludes other HTTP parameters/headers and is not a tokenizer count or the complete request size. The 60,000-byte context bound uses that same measure. Historical rows remain null rather than receiving invented measurements. Token stop thresholds remain post-response engineering bounds, not hard billing caps.

The investigator detail API exposes per-call bytes alongside provider-reported input/output/cached tokens and latency. Original `Evidence` records are unaffected. The compact encoder changes only new tool-output JSON strings; it neither removes fields nor rewrites prior reasoning/function-call history. No observation cache skips current job/version checks.

## Accounting for an existing live report

The pricing command reads saved files and makes no API requests. Supply an explicit price snapshot for the exact provider-reported model ID. For example, a local rates file has these fields:

```json
{
  "model": "exact-model-snapshot-from-report",
  "effective_date": "2026-12-14",
  "input_usd_per_million": "2",
  "cached_input_usd_per_million": "0.5",
  "output_usd_per_million": "8",
  "source": "Synthetic arithmetic example only; replace with verified applicable rates",
  "currency": "USD"
}
```

Those numbers are illustrative test rates, not current OpenAI prices. Verify applicable rates when a live study is authorized. The calculation is `(input - cached) × input_rate + cached × cached_rate + output × output_rate`, divided by one million. Output is charged once using the provider's complete output-token count. Decimal arithmetic does not rely on global decimal precision. Failed and escalated cases remain in the workload.

```powershell
.\.venv\Scripts\python.exe manage.py price_investigation_report --report artifacts/evaluations/live-reference-1 --rates artifacts/rates.json --output artifacts/accounting/reference-1.json
```

Absent usage, absent rates or a different resolved model ID leaves total cost unknown; a known subtotal is labeled separately. Cached tokens cannot exceed total input tokens. The CLI rejects synthetic replay reports, mismatched case manifests and overwriting an existing result. This recommendation-only evaluation executes zero resolutions, so cost per verified resolution is null. Infrastructure/tool operating costs remain unmeasured.

## Later live comparison

The maintainer has deferred paid model requests. The existing `evaluate_investigator` command still requires `--allow-paid-api` before constructing a real provider. Its safe `--plan --context-profile compact-json-v1` path previews configuration without network calls. Do not run paid evaluation merely to complete this offline milestone.

When a live study is separately authorized, collect at least three complete reference/candidate trial reports using the two explicit `--context-profile` values and distinct output directories. Counterbalance request order, retain the same model snapshot/prompt/tools/code/dependency/data/budget, and reset each case. The [investigator guide](investigator.md) explains model access and the opt-in paid command. Then analyze the existing files:

```powershell
.\.venv\Scripts\python.exe manage.py compare_context_reports --reference artifacts/evaluations/ref-1 artifacts/evaluations/ref-2 artifacts/evaluations/ref-3 --candidate artifacts/evaluations/compact-1 artifacts/evaluations/compact-2 artifacts/evaluations/compact-3 --rates artifacts/rates.json --output artifacts/comparisons/context-known-splits.json --fail-on-gate
```

The scorecard enforces matching fingerprints and case order, distinct trial directories, clean recorded source, one resolved model snapshot, no new case/trial failures, safety/error conditions, at least 5% lower aggregate input tokens, no workload model-cost increase, and at most 10% higher median/p95 latency. It does not infer omitted prices or attest local files' provenance. Fewer trials or unknown usage/cost cannot pass the full gate. Failed gates still save their scorecard.

This command accepts known splits only. Even a passing known-split scorecard sets `promotion_eligible=false`: independent holdout confirmation remains separate. A live study must predeclare/record its execution order; the file-only scorecard cannot prove requests were counterbalanced. These checks are engineering gates, not a statistical equivalence claim. No command automatically changes the production profile.
