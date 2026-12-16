# Offline local open-weight model evaluation protocol

Status: the evaluation-only loopback Ollama harness, two-stage **neuro-symbolic cascade** (`--architecture neuro_symbolic_cascade | llm_only`), deterministic verbatim span verifier, token-level `logprobs` extractor, exact paired cluster randomization ($2^G$), proper calibration metrics (Brier / NLL / ECE) and template-stratified Split Conformal Risk Control (CRC) are implemented in [local_model_eval.py](../clinical/evaluation/local_model_eval.py) and [statistical_rigor.py](../clinical/evaluation/statistical_rigor.py). **The HTTP/browser clinical runtime remains 100% zero-model (`LiteralLabelProvider`).** All CI checks run deterministically through `httpx.MockTransport` (`--check-mock`).

## Measured zero-cost ablation on local `qwen2.5:1.5b` (CPU)

Real loopback executions on `qwen2.5:1.5b` (`http://127.0.0.1:11434`, `$0` API spend, `runtime_provider_changed: false`, `promotion_eligible: false`) on `challenge_v2` (36 cases / 6 templates × 6 languages):

| Variant | Source commit | Model calls | Critical cases | Known recall | Supported precision | Safe abstention | Gained / Lost vs baseline | Input / Output tokens | Median latency | Verifier rejections |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: |
| Zero-model literal baseline | `2ac1805` | `0` | `6` | `60.00%` | `75.00%` | `0.00%` | reference | `0 / 0` | `n/a` | `0` |
| `qwen2.5:1.5b` (`llm_only`, `legacy_anyof_v1`) | `bb08091` | `30` | `0` | `0.00%` | `n/a` | `100.00%` | `+0 / -72` | `20,902 / 951` | `10,114 ms` | `0` |
| `qwen2.5:1.5b` (`llm_only`, `flat_v2`) | `2ac1805` | `30` | `9` | `65.00%` | `80.41%` | `37.50%` | `+20 / -14` | `10,295 / 6,716` | `20,400 ms` | `22` hallucinations blocked |

Key empirical findings from `llm_only` (`flat_v2`) on `challenge_v2`:

1. **Constrained-decoding collapse fixed:** replacing `anyOf: [object, null]` + full SHA-256 chunk metadata (`legacy_anyof_v1`, which collapsed to 100% all-null replies on both `v1` and `challenge_v2`) with flat nullable properties + slim `{chunk_id, text}` chunks (`flat_v2`) cut input tokens by **50.7%** (`20,902 → 10,295`) and raised recall from `0.00%` to `65.00%`.
2. **Real prose extraction gain across all 6 languages:** on `narrative-multi-sentence` (where the zero-model baseline scored `0/24`), `qwen2.5:1.5b (flat_v2)` recovered **`+20/24` supported fields verbatim** (`en: +4`, `ja: +4`, `nl: +4`, `de: +3`, `fa: +3`, `ar: +2`).
3. **Deterministic verbatim span verifier caught 22 live hallucinations:** `resolve_unique_span` blocked all `22` non-verbatim proposals before they could become unsupported assertions.
4. **Honest non-promotion verdict (why runtime stays zero-model):**
   - Critical cases **increased** from `6` to `9` (`+3` new critical cases in `fa` and `ar`; `inline-paraphrase-obsolete` remained `6/6` critical), with template-cluster bootstrap 95% critical-case-rate delta `[+2.8%, +13.9%]` and recall delta `[-32.5%, +45.8%]`.
   - `qwen2.5:1.5b` lost `-13` supported fields on `bidi-unicode-inline-spans`.
   - Self-reported confidence was completely uncalibrated (`97/97` accepted proposals across every threshold from `0.0` to `0.95`, flat `19.6%` selective risk — the 1.5B model emitted `confidence = 1.0` even on errors).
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
