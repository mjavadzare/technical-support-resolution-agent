# Offline context serialization reference

Generated from clean commit `c9053d3fefffcaaa13a323a6781e0fcf765500be`, using the plan frozen in `e1529b5` before measurement. The plan SHA-256 is `af741bfd7195e545407db68efe8443521639eee9b1228f1bdf57a2263e788a86`.

- [Manifest](manifest.json): exact source/configuration/data fingerprints and known case IDs.
- [Summary](summary.json): offline gates, bytes, replay timings and explicitly unknown model savings.
- [Raw case records](decisions.jsonl): full synthetic source traces and all 135 paired trials.

45 development/validation cases; three paired trials per case; 270 correct replays; zero model requests and no holdout execution. JSON semantics and recorded rules decisions were unchanged. Cumulative synthetic context bytes decreased 0.80%, and cumulative tool-output string bytes decreased 5.18%. No token, monetary or inference-latency improvement is established. The scripted driver replays a known rules decision; it does not measure LLM decision quality.

The archive passed its offline compatibility gate. `promotion_eligible` remains false; production still defaults to legacy formatting. See [the experiment guide](../../../docs/context-experiments.md) for reproduction, accounting, limits and live/holdout gates. Random IDs/timestamps and local timings may differ on a fresh run. The historical Phase 3 rules reference is unchanged.
