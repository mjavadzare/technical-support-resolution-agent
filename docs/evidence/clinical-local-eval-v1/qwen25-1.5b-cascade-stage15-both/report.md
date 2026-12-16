# Offline local open-weight model evaluation

Source: a78255435c49c6324a774f65c4de2fcddf124a45; dirty: False
Model: `qwen2.5:1.5b` | Architecture: `neuro_symbolic_cascade` | Stage-1.5 gate: `True` | Schema: `flat_v2` | Mode: `local_ollama_loopback` | Retrieval: `eligible_lines`
Runtime provider changed: `False` | Paid API spend: `$0` | Promotion eligible: `False`.

| Suite | Cases | Model calls | Baseline critical | Model critical | Baseline recall | Model recall | Gained | Lost | Median ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v1` | 96 | 42 | 0 | 1 | 72.09% | 65.50% | +27 | -44 | 19095 |
| `challenge_v2` | 36 | 18 | 6 | 1 | 60.00% | 56.67% | +20 | -24 | 8684 |

- `v1` telemetry: `{"cascade_stage2_fields_filled": 29, "cascade_stage2_invoked": 24, "cascade_stage2_skipped_no_chunks": 18, "cascade_stage2_skipped_no_eligible_fields": 6, "cascade_symbolic_short_circuit": 30, "hallucination_rejections": 19, "invalid_date_rejections": 6, "stage15_documents_withheld": 11, "stage15_obsolescence_gate_invoked": 18, "stage15_ungrounded_obsolescence_rejected": 7}` | tokens in/out: `11702`/`6125` across `42` calls.
- `v1` exact 2^G permutation p-values: recall=`0.875`, critical=`1.0` | neural Brier verbalized=`0.06896551724137931` vs token_logprob=`0.060604536895001365`.
- `challenge_v2` telemetry: `{"cascade_stage2_fields_filled": 22, "cascade_stage2_invoked": 6, "cascade_stage2_skipped_no_chunks": 6, "cascade_symbolic_short_circuit": 12, "hallucination_rejections": 1, "stage15_documents_withheld": 12, "stage15_obsolescence_gate_invoked": 12}` | tokens in/out: `4321`/`2047` across `18` calls.
- `challenge_v2` exact 2^G permutation p-values: recall=`1.0`, critical=`1.0` | neural Brier verbalized=`0.09090909090909091` vs token_logprob=`0.06631288383092065`.
