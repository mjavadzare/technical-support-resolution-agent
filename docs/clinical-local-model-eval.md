# Offline local open-weight model evaluation protocol

Status: the evaluation-only loopback Ollama harness, deterministic verbatim span verifier, template-cluster bootstrap comparator and risk-coverage curve are implemented in [local_model_eval.py](../clinical/evaluation/local_model_eval.py). **The HTTP/browser clinical runtime remains 100% zero-model (`LiteralLabelProvider`); no real local model weights have been evaluated on this checkout yet (`ollama pull` was network-throttled on the development host).** All CI checks run deterministically through `httpx.MockTransport` (`--check-mock`).

## Architecture: model proposes, deterministic verifier decides

1. **Loopback-only isolation:** `validate_ollama_base_url` accepts only `http://127.0.0.1`, `http://localhost` or `http://[::1]` with no credentials, query parameters or redirects. No external/paid API endpoint can be called.
2. **Pre-registered deterministic decoding:** Ollama `/api/chat` is called with `stream: false`, strict JSON Schema constrained decoding (`format`), `temperature: 0`, `seed: 42`, and `num_predict: 900`.
3. **Deterministic Unicode code-point span alignment (`resolve_unique_span`):** the model proposes verbatim substrings (`value`, `chunk_id`, `confidence`), never untrusted character indices. Python deterministically locates exact Unicode code-point `(start, end)` offsets inside that `chunk_id`:
   - `0` occurrences → blocked as `hallucination_rejections` (abstained).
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
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --check-mock
~~~

Once a compact open-weight model is pulled locally in Ollama (for example `ollama pull qwen2.5:1.5b` or `ollama pull llama3.2:3b`), run a real paired evaluation on a clean commit:

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --model qwen2.5:1.5b --suite both --retrieval-mode eligible_lines --output artifacts/local-model-qwen25-1.5b-NEW
~~~

`runtime_provider_changed` and `promotion_eligible` remain strictly `false`; switching the runtime or claiming clinical accuracy requires separate human/clinical review and release governance.
