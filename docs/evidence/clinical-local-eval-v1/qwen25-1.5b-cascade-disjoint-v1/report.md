# Offline local open-weight model evaluation

Source: a78255435c49c6324a774f65c4de2fcddf124a45; dirty: False
Model: `qwen2.5:1.5b` | Architecture: `neuro_symbolic_cascade` | Stage-1.5 gate: `False` | Schema: `flat_v2` | Mode: `local_ollama_loopback` | Retrieval: `eligible_lines`
Runtime provider changed: `False` | Paid API spend: `$0` | Promotion eligible: `False`.

| Suite | Cases | Model calls | Baseline critical | Model critical | Baseline recall | Model recall | Gained | Lost | Median ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v1` | 96 | 24 | 0 | 1 | 72.09% | 82.95% | +28 | -0 | 20667 |

- `v1` telemetry: `{"cascade_stage2_fields_filled": 30, "cascade_stage2_invoked": 24, "cascade_stage2_skipped_no_chunks": 18, "cascade_stage2_skipped_no_eligible_fields": 6, "cascade_symbolic_short_circuit": 48, "hallucination_rejections": 18, "invalid_date_rejections": 6}` | tokens in/out: `7493`/`5059` across `24` calls.
- `v1` exact 2^G permutation p-values: recall=`0.5`, critical=`1.0` | neural Brier verbalized=`0.06666666666666667` vs token_logprob=`0.058606576537857405`.
