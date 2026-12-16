# Offline local open-weight model evaluation

Source: 7aec09231e5cab4a4cdf634966d66e29cce26f9c; dirty: False
Model: `qwen2.5:1.5b` | Architecture: `neuro_symbolic_cascade` | Schema: `flat_v2` | Mode: `local_ollama_loopback` | Retrieval: `eligible_lines`
Runtime provider changed: `False` | Paid API spend: `$0` | Promotion eligible: `False`.

| Suite | Cases | Model calls | Baseline critical | Model critical | Baseline recall | Model recall | Gained | Lost | Median ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v1` | 96 | 30 | 0 | 6 | 72.09% | 82.56% | +27 | -0 | 21546 |
| `challenge_v2` | 36 | 6 | 6 | 7 | 60.00% | 76.67% | +20 | -0 | 20935 |

- `v1` telemetry: `{"cascade_stage2_fields_filled": 34, "cascade_stage2_invoked": 30, "cascade_stage2_skipped_no_chunks": 18, "cascade_symbolic_short_circuit": 48, "hallucination_rejections": 20, "invalid_date_rejections": 6}` | tokens in/out: `9233`/`6333` across `30` calls.
- `v1` exact 2^G permutation p-values: recall=`0.5`, critical=`0.5` | neural Brier verbalized=`0.20588235294117646` vs token_logprob=`0.1833336500102025`.
- `challenge_v2` telemetry: `{"cascade_stage2_fields_filled": 22, "cascade_stage2_invoked": 6, "cascade_stage2_skipped_no_chunks": 6, "cascade_symbolic_short_circuit": 24, "hallucination_rejections": 1}` | tokens in/out: `1564`/`1260` across `6` calls.
- `challenge_v2` exact 2^G permutation p-values: recall=`1.0`, critical=`1.0` | neural Brier verbalized=`0.09090909090909091` vs token_logprob=`0.06631288383092065`.
