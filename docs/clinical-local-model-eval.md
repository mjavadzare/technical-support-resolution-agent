# Offline local open-weight model evaluation protocol

Status: the evaluation-only loopback Ollama harness, deterministic verbatim span verifier, template-cluster bootstrap comparator and risk-coverage curve are implemented in [local_model_eval.py](../clinical/evaluation/local_model_eval.py). **The HTTP/browser clinical runtime remains 100% zero-model (`LiteralLabelProvider`).** All CI checks run deterministically through `httpx.MockTransport` (`--check-mock`).

## Measured zero-cost ablation on local `qwen2.5:1.5b` (CPU)

Real loopback executions on `qwen2.5:1.5b` (`http://127.0.0.1:11434`, `$0` API spend, `runtime_provider_changed: false`, `promotion_eligible: false`) on `challenge_v2` (36 cases / 6 templates × 6 languages, 30 model calls):

| Variant | Source commit | Critical cases | Known recall | Supported precision | Safe abstention | Gained / Lost vs baseline | Input / Output tokens | Median latency | Verifier rejections |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: |
| Zero-model literal baseline | `2ac1805` | `6` | `60.00%` | `75.00%` | `0.00%` | reference | `0 / 0` | `n/a` | `0` |
| `qwen2.5:1.5b` (`legacy_anyof_v1`) | `bb08091` | `0` | `0.00%` | `n/a` | `100.00%` | `+0 / -72` | `20,902 / 951` | `10,114 ms` | `0` |
| `qwen2.5:1.5b` (`flat_v2`) | `2ac1805` | `9` | `65.00%` | `80.41%` | `37.50%` | `+20 / -14` | `10,295 / 6,716` | `20,400 ms` | `22` hallucinations blocked |

Key empirical findings from `flat_v2` on `challenge_v2`:

1. **Constrained-decoding collapse fixed:** replacing `anyOf: [object, null]` + full SHA-256 chunk metadata (`legacy_anyof_v1`, which collapsed to 100% all-null replies on both `v1` and `challenge_v2`) with flat nullable properties + slim `{chunk_id, text}` chunks (`flat_v2`) cut input tokens by **50.7%** (`20,902 → 10,295`) and raised recall from `0.00%` to `65.00%`.
2. **Real prose extraction gain across all 6 languages:** on `narrative-multi-sentence` (where the zero-model baseline scored `0/24`), `qwen2.5:1.5b (flat_v2)` recovered **`+20/24` supported fields verbatim** (`en: +4`, `ja: +4`, `nl: +4`, `de: +3`, `fa: +3`, `ar: +2`).
3. **Deterministic verbatim span verifier caught 22 live hallucinations:** `resolve_unique_span` blocked all `22` non-verbatim proposals before they could become unsupported assertions.
4. **Honest non-promotion verdict (why runtime stays zero-model):**
   - Critical cases **increased** from `6` to `9` (`+3` new critical cases in `fa` and `ar`; `inline-paraphrase-obsolete` remained `6/6` critical), with template-cluster bootstrap 95% critical-case-rate delta `[+2.8%, +13.9%]` and recall delta `[-32.5%, +45.8%]`.
   - `qwen2.5:1.5b` lost `-13` supported fields on `bidi-unicode-inline-spans`.
   - Self-reported confidence was completely uncalibrated (`97/97` accepted proposals across every threshold from `0.0` to `0.95`, flat `19.6%` selective risk — the 1.5B model emitted `confidence = 1.0` even on errors).
   - **Decision:** keep `LiteralLabelProvider` in HTTP runtime and keep `promotion_eligible: false`. Both `--schema-mode` variants remain selectable for reproducible ablation.

## Architecture: model proposes, deterministic verifier decides

1. **Loopback-only isolation:** `validate_ollama_base_url` accepts only `http://127.0.0.1`, `http://localhost` or `http://[::1]` with no credentials, query parameters or redirects, and bypasses host proxy environment variables (`trust_env=False`). No external/paid API endpoint can be called.
2. **Pre-registered deterministic decoding:** Ollama `/api/chat` is called with `stream: false`, strict JSON Schema constrained decoding (`format`), `temperature: 0`, `seed: 42`, and `num_predict: 900`.
3. **Deterministic Unicode code-point span alignment (`resolve_unique_span`):** the model proposes verbatim substrings (`value`, `chunk_id`, `confidence`), never untrusted character indices. Python deterministically locates exact Unicode code-point `(start, end)` offsets inside that `chunk_id`:
   - `0` occurrences (or non-null `value` with `chunk_id: null`) → blocked as `hallucination_rejections` (abstained).
   - `>= 2` occurrences → blocked as `ambiguous_span_abstentions` (abstained).
   - Patient identifier mismatch, invalid ISO date or packet contract violation → blocked fail-closed.
4. **Paired comparison against the zero-model baseline:** both the literal-label baseline and the local open-weight model are graded on the exact same frozen C4 v1 (96 cases / 16 template clusters) and v2 challenge (36 cases / 6 template clusters) cases using the independent [grader](../clinical/evaluation/grader.py), reporting:
   - Paired resolved/new critical cases and gained/lost supported fields.
   - **Template-cluster bootstrap (95% empirical intervals, 1,000 resamples, seed `20261215`)** resampling at the template-cluster unit rather than treating 6 translations as independent samples.
   - **Risk-coverage curve** across confidence thresholds `[0.0, 0.25, 0.5, 0.7, 0.85, 0.95]`.
   - Verifier rejection counts, actual `latency_ms` and Ollama token counts (`prompt_eval_count` / `eval_count`).

## Reproduce locally (zero API cost)

Verify the mocked harness offline (no Ollama weights required):

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --plan --model qwen2.5:1.5b
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --check-mock --schema-mode flat_v2
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --check-mock --schema-mode legacy_anyof_v1
~~~

Once a compact open-weight model is pulled locally in Ollama (for example `ollama pull qwen2.5:1.5b` or `ollama pull llama3.2:3b`), run a real paired evaluation on a clean commit:

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --model qwen2.5:1.5b --schema-mode flat_v2 --suite v2 --retrieval-mode eligible_lines --output artifacts/local-model-qwen25-1.5b-flatv2-v2
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --model qwen2.5:1.5b --schema-mode flat_v2 --suite both --retrieval-mode eligible_lines --output artifacts/local-model-qwen25-1.5b-flatv2-both
~~~

`runtime_provider_changed` and `promotion_eligible` remain strictly `false`; switching the runtime or claiming clinical accuracy requires separate human/clinical review and release governance.
