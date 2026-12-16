# Immutable evidence archive: local open-weight model ablations (`qwen2.5:1.5b`)

This directory archives verbatim JSON and Markdown reports from three clean-commit (`working_tree_dirty: false`) zero-cost loopback Ollama runs (`http://127.0.0.1:11434`, `paid_api_calls: 0`, `runtime_provider_changed: false`, `promotion_eligible: false`). Preserve these files unchanged; new runs belong in separate versioned directories.

## Archived runs and file SHA-256 digests

| Run directory | Source commit (`main`) | Architecture / Schema | Suites (cases) | Model calls | Report SHA-256 |
| --- | --- | --- | --- | ---: | --- |
| [qwen25-1.5b-legacy-anyof-both/](qwen25-1.5b-legacy-anyof-both/report.md) | `bb080918bdab` | `llm_only` / `legacy_anyof_v1` | `v1` + `challenge_v2` (132) | `108` | `869603cef41445ddfaa8895c491f28a6c5939431c4f98315865ba9cfa5fd1833` |
| [qwen25-1.5b-llm-only-flatv2-v2/](qwen25-1.5b-llm-only-flatv2-v2/report.md) | `2ac180520f10` | `llm_only` / `flat_v2` | `challenge_v2` (36) | `30` | `44be04314744997f9e593e230812e818d4d6a28db903b1931c89facb9a5be7f4` |
| [qwen25-1.5b-cascade-both/](qwen25-1.5b-cascade-both/report.md) | `7aec09231e5c` | `neuro_symbolic_cascade` / `flat_v2` | `v1` + `challenge_v2` (132) | `36` (`30` + `6`) | `e597b04f0ed7aa0e4e9952f4cef0d6e867a2a352a84f68994e6bd5861a8b6106` |
| [qwen25-1.5b-cascade-disjoint-v1/](qwen25-1.5b-cascade-disjoint-v1/report.md) | `a78255469ea3` | `neuro_symbolic_cascade` + label-scoped chunks & disjoint spans | `v1` (96) | `24` | `ad8080c0eb547d14bcdbe219e4ce96a2f30ade10390d0665c6eb14cfc40c5833` |
| [qwen25-1.5b-cascade-stage15-both/](qwen25-1.5b-cascade-stage15-both/report.md) | `a78255469ea3` | `neuro_symbolic_cascade` + `--semantic-obsolescence-gate` | `v1` + `challenge_v2` (132) | `60` (`42` + `18`) | `e88702b1b4b7e5b4d2dca37b071be7dd6ffc24412c6c01c2d8cec319dfd22366` |

## Additional clean-commit findings (`a78255469ea3`)

- **Structural elimination of verbatim role-swaps (`qwen25-1.5b-cascade-disjoint-v1`, 24 LLM calls):** scoping explicitly labelled lines to their matched field and enforcing cross-field span disjointness eliminated all `5/5` `omitted-field` critical errors (`0` calls on `omitted-field`), cutting `c4_v1` critical cases **83.3%** (`6 → 1`), raising safe abstention to **`100.00%` (`126/126`)**, precision to **`99.07%` (`214/216`)**, recall to **`82.95%` (`214/258`, `+28 gained / -0 lost`)**, cutting neural `token_logprob` NLL by **78.9%** (`0.9210 → 0.1946`), and reaching the theoretical minimum Split CRC bound `0.0204` (`calibration_empirical_risk = 0.0`, held-out risk `0.0104 <= 0.05`).
- **Honest negative result on Stage-1.5 binary obsolescence gate (`qwen25-1.5b-cascade-stage15-both`):** `qwen2.5:1.5b` exhibited **100% positive-class mode collapse** (`30/30` invocations predicted `obsolete_or_disregard` at `status_logprob = 0.993–0.999`). Although this resolved `6/6` `HAZ-05` `inline-paraphrase-obsolete` criticals (`challenge_v2` criticals `7 → 1`), it falsely withheld `11` valid `v1` documents (`-44` fields) and `6` valid `bidi-unicode-inline-spans` documents (`-24` fields), while our verbatim-quote verifier rejected `7` ungrounded obsolescence hallucinations (`28` fields saved). `--semantic-obsolescence-gate` therefore stays **disabled by default** and `HAZ-05` remains honestly open.

## Summary of verified measurements (`qwen25-1.5b-cascade-both`, 132 cases)

- **Frozen `c4_v1` (96 cases / 16 template clusters, 30 LLM calls — 48 symbolic short-circuits, 18 excluded-doc skips):**
  - Known-field recall rose `72.09% (186/258) → 82.56% (213/258)` (`+27 gained / -0 lost`), retrieval coverage `83.72% → 90.70%`, precision `96.82% (213/220)`, safe abstention `96.03% (121/126)`.
  - Deterministic verifiers blocked `20` live hallucinations and `6/6` invalid calendar dates (`100%` safe abstention on `invalid-date` and `unknown-token`).
  - **Template-stratified Split Conformal Risk Control ($\alpha = 0.05$, $n_{\text{cal}} = 48$, min bound `0.0204`):** feasible and satisfied — calibration CRC upper bound `0.0459 <= 0.05`, held-out eval risk across 48 unseen-template cases `0.0104 <= 0.05` at `68.2%` coverage.
  - **Honest failure analysis (why runtime stays zero-model):** 6 new critical cases (`5/6` on `omitted-field` where `qwen2.5:1.5b` assigned an existing verbatim entity string to an omitted `referrer` slot, plus `1` on `narrative-cues-fa`), exact $2^{16}$ cluster permutation `p = 0.50`, and neural-only `token_logprob` cut NLL by **77.4%** (`2.8444 → 0.6439`) vs degenerate constant `1.0` verbalized confidence.
- **Adversarial `challenge_v2` (36 cases / 6 template clusters, 6 LLM calls — 24 symbolic short-circuits, 6 excluded-doc skips):**
  - Known-field recall `60.00% → 76.67%` (`+20 gained / -0 lost`), `critical: 7` (down from `9` under `llm_only`), neural `token_logprob` cut NLL by **85.5%** (`1.2560 → 0.1818`) and separated all 20 correct prose extractions (`>= 0.9286`) from both Arabic errors (`0.8428`, `0.8604`).

See [clinical-local-model-eval.md](../../clinical-local-model-eval.md) for the full protocol and reproduction commands.
