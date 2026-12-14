# C1 reference evidence

The [JSON report](report.json) and [readable report](report.md) are unedited outputs from a clean checkout at `43edc32d132b68ebaf678340c6f4b7f9f0c61382`, collected on 2026-12-14 using the isolated clinical demo profile. [source.json](source.json) records their SHA-256 hashes. The same source also produced a Persian report under ignored local artifacts.

Measured behavior: 15 authored examples in five languages, 171 acceptance checks, 5 administrative completions through the synthetic clinician-role principal, 10 blocked incomplete/mismatched packets, zero extra packets/reviews on replay, zero model calls and zero network operations attempted during the demo.

The review records were created by automated acceptance, not a clinician participant. These are correlated contract/workflow checks, not independent clinical trials or evidence of medical content accuracy, clinical usefulness, real-world coverage or certified governance. No real patient data or external hospital/registry/ECG/imaging/wearable integration was used.

Use [the C1 reproduction command](../../clinical-c1.md) from a clean authorized checkout and a new output directory. Source revision and assessment fingerprints depend on the checked-out code. Runtime UUIDs/timestamps are deliberately not part of the exported case projection. Prior support and evaluation evidence remains unchanged.
