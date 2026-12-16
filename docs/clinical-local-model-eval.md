# Offline local open-weight model evaluation protocol

Status: the evaluation-only loopback Ollama harness, two-stage **neuro-symbolic cascade** (`--architecture neuro_symbolic_cascade | llm_only`), deterministic verbatim span verifier, token-level `logprobs` extractor, exact paired cluster randomization ($2^G$), proper calibration metrics (Brier / NLL / ECE) and template-stratified Split Conformal Risk Control (CRC) are implemented in [local_model_eval.py](../clinical/evaluation/local_model_eval.py) and [statistical_rigor.py](../clinical/evaluation/statistical_rigor.py). **The HTTP/browser clinical runtime remains 100% zero-model (`LiteralLabelProvider`).** All CI checks run deterministically through `httpx.MockTransport` (`--check-mock`).

## Measured zero-cost ablation on local `qwen2.5:1.5b` (CPU)

Real loopback executions on `qwen2.5:1.5b` (`http://127.0.0.1:11434`, `$0` API spend, `runtime_provider_changed: false`, `promotion_eligible: false`) on `challenge_v2` (36 cases / 6 templates × 6 languages):

| Variant | Source commit | Model calls | Critical cases | Known recall | Supported precision | Safe abstention | Gained / Lost vs baseline | Input / Output tokens | Median latency | Verifier rejections |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: |
| Zero-model literal baseline | `78dd15b` | `0` | `6` | `60.00%` | `75.00%` | `0.00%` | reference | `0 / 0` | `n/a` | `0` |
| `qwen2.5:1.5b` (`llm_only`, `legacy_anyof_v1`) | `bb08091` | `30` | `0` | `0.00%` | `n/a` | `100.00%` | `+0 / -72` | `20,902 / 951` | `10,114 ms` | `0` |
| `qwen2.5:1.5b` (`llm_only`, `flat_v2`) | `2ac1805` | `30` | `9` | `65.00%` | `80.41%` | `37.50%` | `+20 / -14` | `10,295 / 6,716` | `20,400 ms` | `22` hallucinations blocked |
| `qwen2.5:1.5b` (`neuro_symbolic_cascade`, `flat_v2`) | `78dd15b` | `6` | `7` | `76.67%` | `77.97%` | `0.00%` | `+20 / -0` | `1,564 / 1,260` | `18,424 ms` | `1` hallucination blocked |

Key empirical findings across the three zero-cost ablations on `challenge_v2`:

1. **Constrained-decoding collapse fixed (`legacy_anyof_v1 → flat_v2`):** replacing `anyOf: [object, null]` + full SHA-256 chunk metadata (which collapsed to 100% all-null replies on both `v1` and `challenge_v2`) with flat nullable properties + slim `{chunk_id, text}` chunks (`flat_v2`) cut `llm_only` input tokens by **50.7%** (`20,902 → 10,295`) and raised recall from `0.00%` to `65.00%`.
2. **Neuro-symbolic cascade dominates `llm_only` across latency, tokens, regressions and recall (`78dd15b`):**
   - Stage 1 short-circuited **24/36** structured/labelled cases (`0` LLM calls), and Stage 2 skipped **6** excluded quoted-doc cases, invoking `qwen2.5:1.5b` **only 6 times** (exclusively on `narrative-multi-sentence`) — cutting model calls by **80.0%** (`30 → 6`), input tokens by **84.8%** (`10,295 → 1,564`), output tokens by **81.2%** (`6,716 → 1,260`), and wall-clock CPU time by **81%** (`10m15s → 1m56s`).
   - Eliminated **all 14 lost fields** (`lost: 14 → 0`) and **2 of 3 new critical regressions** (`bidi-unicode-inline-spans-fa` and `safe-doc-alongside-excluded-attachment-fa`), lifting `known_field_recall` from `60.00%` (baseline) / `65.00%` (`llm_only`) to **`76.67%` (`92/120`, `+20 gained / -0 lost`)** while keeping `en/ja/nl` at `80%`, `fa/de` at `75%`, and `ar` at `70%` (`language_asymmetry.model_recall_range = 10.0pp`).
3. **Token-level `logprob_score` vs degenerate verbalized confidence (Stage-2 neural proposals, `n = 22`):**
   - Self-reported verbalized `confidence` was completely degenerate: `1.0000` on every single one of all 22 neural proposals (`score_std = 0.0`, `degenerate_constant_confidence = true`, neural Brier `0.0909`, NLL `1.2560`, ECE `0.0909`).
   - Real Ollama token-level `logprob_score` (`geom_prob`) reduced neural **NLL by 85.5%** (`1.2560 → 0.1818`), **Brier by 27.1%** (`0.0909 → 0.0663`), and **ECE by 23.7%** (`0.0909 → 0.0694`).
   - Moreover, `logprob_score` cleanly separated all **20 correct multilingual prose extractions** (`min = 0.9286`, ranging `0.9286–0.9997`) from the **only 2 incorrect neural extractions** (`narrative-multi-sentence-ar` `referrer = 0.8428` and `receiving_service = 0.8604`, `max = 0.8604 < 0.9286` — empirical AUROC `1.0` on these 22 proposals). No post-hoc threshold was tuned on `challenge_v2` to avoid overfitting/peeking.
4. **Honest statistical & distribution-free non-promotion verdict (why runtime stays zero-model):**
   - **Exact $2^G$ cluster permutation test (`two_sided_p_value = 1.0`):** because all `+20` gained fields originated inside a single template cluster (`narrative-multi-sentence`, with 5 clusters at delta `0`), exact cluster randomization honestly reports `p = 1.0` — proving single-template gains cannot be presented as statistically significant across independent document types.
   - **Template-stratified Split Conformal Risk Control:** at $\alpha = 0.05$, $1 / (n_{\text{cal}} + 1) = 1/19 = 0.0526 > 0.05$, so CRC automatically **failed closed** (`feasible_at_n_cal: false`, `eval_risk: 0.0`). At $\alpha \in \{0.10, 0.15, 0.20\}$, cross-template distribution shift (the unseen `inline-paraphrase-obsolete` failure mode landed in the held-out partition) pushed held-out eval risk to `0.3333` (`heldout_within_alpha: false`), demonstrating directly that non-exchangeable adversarial templates cannot supply production risk guarantees.
   - **Decision:** keep `LiteralLabelProvider` in HTTP runtime and keep `promotion_eligible: false`. Both `--architecture` (`neuro_symbolic_cascade`, `llm_only`) and `--schema-mode` (`flat_v2`, `legacy_anyof_v1`) variants remain selectable for reproducible ablation.

## Architecture: neuro-symbolic cascade, token logprobs, and finite-sample risk control

1. **Loopback-only isolation:** `validate_ollama_base_url` accepts only `http://127.0.0.1`, `http://localhost` or `http://[::1]` with no credentials, query parameters or redirects, and bypasses host proxy environment variables (`trust_env=False`). No external/paid API endpoint can be called.
2. **Two-stage neuro-symbolic cascade (`--architecture neuro_symbolic_cascade`, default):**
   - **Stage 1 (deterministic symbolic extractor, $O(n)$, 0 model calls):** runs `clinical.extraction.extract`. Whenever `SUBJECT_CONFLICT`, `RETRIEVAL_LIMIT`, or all non-conflicting fields are already resolved by exact label rules, the cascade short-circuits with **zero LLM calls** and **zero regressions** on structured/BiDi/multi-doc templates.
   - **Stage 2 (bounded neural fallback):** invoked **only** for fields that Stage 1 abstained on (such as multi-sentence narrative prose). Stage 1 suggestions are preserved monotonically; if Stage 2 errors or times out, the cascade fails safe back to Stage 1's verified suggestions with `status="manual_review"`.
3. **Pre-registered deterministic decoding + token-level `logprobs`:** Ollama `/api/chat` is called with `stream: false`, `logprobs: true`, `top_logprobs: 5`, strict JSON Schema constrained decoding (`format`), `temperature: 0`, `seed: 42`, and `num_predict: 900`. `extract_field_logprobs` reconstructs the exact UTF-8 byte stream from Ollama's token `bytes`, verifies byte-for-byte identity against `message.content`, parses each field's JSON string value span, and computes geometric mean token probability (`geom_prob`), minimum token probability, and top-$k$ Shannon entropy.
4. **Deterministic Unicode code-point span alignment (`resolve_unique_span`):** the model proposes verbatim substrings (`value`, `chunk_id`, `confidence`), never untrusted character indices. Python deterministically locates exact Unicode code-point `(start, end)` offsets inside that `chunk_id`:
   - `0` occurrences (or non-null `value` with `chunk_id: null`) → blocked as `hallucination_rejections` (abstained).
   - `>= 2` occurrences → blocked as `ambiguous_span_abstentions` (abstained).
   - Patient identifier mismatch, invalid ISO date or packet contract violation → blocked fail-closed.
5. **Statistical rigor & distribution-free selective risk control ([statistical_rigor.py](../clinical/evaluation/statistical_rigor.py)):**
   - **Exact paired cluster randomization ($2^G$ sign flips):** enumerates all $2^G$ template-level sign permutations exactly for $G \le 16$ (`2^6 = 64` on `challenge_v2`, `2^16 = 65,536` on `c4_v1`), avoiding small-cluster percentile-bootstrap under-coverage, alongside crossed $T \times L$ per-language recall/critical-rate asymmetry diagnostics.
   - **Proper calibration scoring:** computes Brier score, clipped NLL, ECE, and explicit `degenerate_constant_confidence` detection (`std < 1e-6`) separately for both verbalized self-reported confidence and `token_logprob` (full system and Stage-2 neural proposals only).
   - **Cluster-stratified Split Conformal Risk Control (Angelopoulos et al., ICLR 2024):** partitions template clusters 50/50 (zero cross-language template leakage) and selects the minimal threshold $\lambda$ satisfying $\frac{n}{n+1}\hat{R}_n(\lambda) + \frac{1}{n+1} \le \alpha$ for bounded per-case unsupported-assertion loss $L_i(\lambda) \in [0, 1]$, failing closed to abstention whenever $1 / (n_{\text{cal}} + 1) > \alpha$.

## Reproduce locally (zero API cost)

Verify the mocked harness offline (no Ollama weights required):

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --plan --model qwen2.5:1.5b
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --check-mock --architecture neuro_symbolic_cascade --schema-mode flat_v2
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --check-mock --architecture llm_only --schema-mode flat_v2
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --check-mock --architecture llm_only --schema-mode legacy_anyof_v1
~~~

Once a compact open-weight model is pulled locally in Ollama (for example `ollama pull qwen2.5:1.5b` or `ollama pull llama3.2:3b`), run a real paired evaluation on a clean commit:

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --model qwen2.5:1.5b --architecture neuro_symbolic_cascade --schema-mode flat_v2 --suite v2 --retrieval-mode eligible_lines --output artifacts/local-model-qwen25-1.5b-cascade-v2
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --model qwen2.5:1.5b --architecture neuro_symbolic_cascade --schema-mode flat_v2 --suite both --retrieval-mode eligible_lines --output artifacts/local-model-qwen25-1.5b-cascade-both
~~~

`runtime_provider_changed` and `promotion_eligible` remain strictly `false`; switching the runtime or claiming clinical accuracy requires separate human/clinical review and release governance.
