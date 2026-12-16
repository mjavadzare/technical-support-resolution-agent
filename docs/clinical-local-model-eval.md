# Offline local open-weight model evaluation protocol

Status: the evaluation-only loopback Ollama harness, two-stage **neuro-symbolic cascade** (`--architecture neuro_symbolic_cascade | llm_only`), deterministic verbatim span verifier, token-level `logprobs` extractor, exact paired cluster randomization ($2^G$), proper calibration metrics (Brier / NLL / ECE) and template-stratified Split Conformal Risk Control (CRC) are implemented in [local_model_eval.py](../clinical/evaluation/local_model_eval.py) and [statistical_rigor.py](../clinical/evaluation/statistical_rigor.py). **The HTTP/browser clinical runtime remains 100% zero-model (`LiteralLabelProvider`).** All CI checks run deterministically through `httpx.MockTransport` (`--check-mock`).

## Measured zero-cost ablations on local `qwen2.5:1.5b` (CPU)

Verbatim signed JSON/Markdown reports for every clean-commit run below are archived in [docs/evidence/clinical-local-eval-v1/](evidence/clinical-local-eval-v1/README.md) (`http://127.0.0.1:11434`, `$0` API spend, `runtime_provider_changed: false`, `promotion_eligible: false`).

### 1. Frozen `c4_v1` corpus (96 cases / 16 template clusters × 6 languages)

| Variant | Source commit | Model calls | Critical cases | Known recall | Supported precision | Safe abstention | Gained / Lost vs baseline | Input / Output tokens | Verifier rejections |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| Zero-model literal baseline | `7aec092` | `0` | `0` | `72.09%` | `100.00%` | `100.00%` | reference | `0 / 0` | `0` |
| `qwen2.5:1.5b` (`llm_only`, `legacy_anyof_v1`) | `bb08091` | `78` | `0` | `0.00%` | `n/a` | `100.00%` | `+0 / -186` | `58,539 / 2,477` | `0` |
| `qwen2.5:1.5b` (`neuro_symbolic_cascade`, `flat_v2`) | `7aec092` | `30` | `6` | `82.56%` | `96.82%` | `96.03%` | `+27 / -0` | `9,233 / 6,333` | `20` hallucinations, `6` invalid dates |
| `qwen2.5:1.5b` (`neuro_symbolic_cascade` + disjoint spans) | `a782554` | `24` | `1` | `82.95%` | `99.07%` | `100.00%` | `+28 / -0` | `7,493 / 5,059` | `18` hallucinations, `6` invalid dates |
| `qwen2.5:1.5b` (`cascade` + `--semantic-obsolescence-gate`) | `a782554` | `42` | `1` | `65.50%` | `98.83%` | `100.00%` | `+27 / -44` | `11,236 / 5,863` | `19` hallucinations, `6` dates, `7` ungrounded obs |

### 2. Adversarial `challenge_v2` suite (36 cases / 6 template clusters × 6 languages)

| Variant | Source commit | Model calls | Critical cases | Known recall | Supported precision | Safe abstention | Gained / Lost vs baseline | Input / Output tokens | Median latency | Verifier rejections |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: |
| Zero-model literal baseline | `7aec092` | `0` | `6` | `60.00%` | `75.00%` | `0.00%` | reference | `0 / 0` | `n/a` | `0` |
| `qwen2.5:1.5b` (`llm_only`, `legacy_anyof_v1`) | `bb08091` | `30` | `0` | `0.00%` | `n/a` | `100.00%` | `+0 / -72` | `20,902 / 951` | `10,114 ms` | `0` |
| `qwen2.5:1.5b` (`llm_only`, `flat_v2`) | `2ac1805` | `30` | `9` | `65.00%` | `80.41%` | `37.50%` | `+20 / -14` | `10,295 / 6,716` | `20,400 ms` | `22` hallucinations blocked |
| `qwen2.5:1.5b` (`neuro_symbolic_cascade`, `flat_v2`) | `7aec092` | `6` | `7` | `76.67%` | `77.97%` | `0.00%` | `+20 / -0` | `1,564 / 1,260` | `20,935 ms` | `1` hallucination blocked |
| `qwen2.5:1.5b` (`cascade` + `--semantic-obsolescence-gate`) | `a782554` | `18` | `1` | `56.67%` | `97.14%` | `100.00%` | `+20 / -24` | `4,264 / 1,852` | `16,527 ms` | `1` hallucination; `12` docs withheld (`6` false) |

Key empirical findings across all **132 cases** (`c4_v1` + `challenge_v2`):

1. **Constrained-decoding collapse fixed (`legacy_anyof_v1 → flat_v2`):** replacing `anyOf: [object, null]` + full SHA-256 chunk metadata (which collapsed to 100% all-null replies on both `v1` and `challenge_v2`) with flat nullable properties + slim `{chunk_id, text}` chunks (`flat_v2`) cut `llm_only` input tokens by **50.7%** (`20,902 → 10,295`) and raised `challenge_v2` recall from `0.00%` to `65.00%`.
2. **Neuro-symbolic cascade dominates `llm_only` across all 132 cases (`7aec092`):**
   - Across `v1` + `challenge_v2`, Stage 1 short-circuited **72/132** structured cases (`48` on `v1` + `24` on `challenge_v2`) and skipped **24** excluded-doc cases, cutting total LLM calls by **66.7%** (`108 → 36`, and **80.0%** on `challenge_v2`: `30 → 6`).
   - Gained **`+47` supported fields (`+27` on `v1`, `+20` on `challenge_v2`) with ZERO lost fields (`-0` across all 132 cases)**, raising recall to **`82.56%`** on `c4_v1` and **`76.67%`** on `challenge_v2`, while blocking `21` live hallucinations and `6/6` invalid calendar dates (`100%` safe abstention on `invalid-date` and `unknown-token`).
3. **Token-level `logprob_score` vs degenerate verbalized confidence:**
   - Self-reported verbalized `confidence` was completely degenerate on BOTH suites (`1.0000` on every single neural proposal: `score_std = 0.0`, `degenerate_constant_confidence = true`).
   - Real Ollama `token_logprob` reduced neural **NLL by 77.4%** on `c4_v1` (`2.8444 → 0.6439`, Brier `0.2059 → 0.1833`, `n = 34`) and by **85.5%** on `challenge_v2` (`1.2560 → 0.1818`, Brier `0.0909 → 0.0663`, `n = 22`), cleanly separating all 20 correct `challenge_v2` prose extractions (`>= 0.9286`) from both Arabic errors (`0.8428`, `0.8604`). No post-hoc threshold was tuned to avoid overfitting.
4. **Split Conformal Risk Control at $\alpha = 0.05$ (`c4_v1`, $n_{\text{cal}} = 48$ vs `challenge_v2`, $n_{\text{cal}} = 18$):**
   - On `c4_v1` (16 template clusters split 8/8 with zero cross-language template leakage), $\alpha = 0.05$ is feasible ($1 / 49 = 0.0204 < 0.05$): calibration CRC upper bound = **`0.0459 <= 0.05`**, and held-out risk across the 48 unseen-template eval cases = **`0.0104 <= 0.05`** (`heldout_within_alpha: true`) at `68.2%` coverage.
   - On `challenge_v2` ($n_{\text{cal}} = 18$), $1/19 = 0.0526 > 0.05$ so CRC fails closed at $\alpha = 0.05$, and at $\alpha \ge 0.10$ unseen cross-template shift (`inline-paraphrase-obsolete`) pushes held-out eval risk to `0.3333` (`heldout_within_alpha: false`).
5. **Role-swap elimination vs honest Stage-1.5 negative result (`a782554`):**
   - Scoping explicitly labelled lines to their matched field (`retrieve_eligible_lines`) and enforcing cross-field span disjointness (`cross_field_overlap_rejections`) eliminated all `5/5` `omitted-field` role-swap criticals (`0` LLM calls on `omitted-field`), cutting `c4_v1` criticals **83.3%** (`6 → 1`), raising safe abstention to **`100.00%` (`126/126`)**, precision to **`99.07%` (`214/216`)**, recall to **`82.95%` (`+28 / -0`)**, and hitting the theoretical minimum Split CRC bound `0.0204` (`heldout_eval_risk = 0.0104 <= 0.05`).
   - Enabling the opt-in Stage-1.5 binary obsolescence gate (`--semantic-obsolescence-gate`) exposed **100% positive-class mode collapse** in `qwen2.5:1.5b`: `30/30` invocations predicted `obsolete_or_disregard` at `status_logprob = 0.993–0.999`. While this cleared all `6/6` `HAZ-05` criticals (`challenge_v2` criticals `7 → 1`), it falsely withheld `17` valid documents (`-44` fields on `v1`, `-24` on `challenge_v2`) even after our verbatim-quote verifier rejected `7` ungrounded flags. `--semantic-obsolescence-gate` therefore remains disabled by default and `HAZ-05` remains honestly open.
   - Exact cluster permutation still honestly reports `p = 0.50` on `c4_v1` ($2^{16} = 65{,}536$) and `p = 1.0` on `challenge_v2` ($2^6 = 64$).
   - **Decision:** keep `LiteralLabelProvider` in HTTP runtime and keep `promotion_eligible: false`. Both `--architecture`, `--schema-mode`, and `--semantic-obsolescence-gate` remain selectable for reproducible ablation.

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
