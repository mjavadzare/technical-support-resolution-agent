# Offline local open-weight model evaluation

Source: 2ac180520f1035a20d95b48e2d6505b5f5c5956c; dirty: False
Model: `qwen2.5:1.5b` | Schema: `flat_v2` | Mode: `local_ollama_loopback` | Retrieval: `eligible_lines`
Runtime provider changed: `False` | Paid API spend: `$0` | Promotion eligible: `False`.

| Suite | Cases | Baseline critical | Model critical | Baseline recall | Model recall | Gained | Lost | Median ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `challenge_v2` | 36 | 6 | 9 | 60.00% | 65.00% | +20 | -14 | 20400 |

- `challenge_v2` telemetry: `{"hallucination_rejections": 22}` | tokens in/out: `10295`/`6716` across `30` calls.
