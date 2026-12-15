# TU/e clinical data infrastructure: evidence and extension plan

Source: the maintainer-supplied advertisement **Postdoctoral Researcher in Agentic AI and Clinical Data Infrastructure**, OHS-IMPACT, TU/e / NHR / DCVA. The supplied text was reviewed on 2026-12-14; no original posting URL was provided or independently verified. Its multimodal clinical-data and pipeline focus is closer to the selected clinical direction than the building-specific advertisement.

The transferable engineering goal is traceable, reusable clinical-data processing with explicit quality checks and constrained agent access. The project retains referral preparation as its first bounded workflow. It does not adopt cardiovascular risk prediction, treatment optimisation or discharge decisions from the advertisement without a separate clinical problem definition and evidence.

| Advertised skill | Concrete project use | Status / next exit evidence |
| --- | --- | --- |
| Python and clinical data engineering | Strict versioned JSON ingestion, immutable packets, source manifests, deterministic quality checks | Implemented in [C1](clinical-c1.md); synthetic inline text only |
| Data integration and traceability | Source IDs, hashes, JSON Pointers and pipeline fingerprints; C2 literal field citations, immutable correction snapshots, distinct reviews and replay-safe exports | Implemented in C1/C2 for bounded synthetic text; durable source jobs remain a later, measured extension |
| Secure reusable workflows | Separate clinical organizations/roles, exact-context human review, bounded inputs and replay protection | Implemented; PostgreSQL concurrency and production-disabled boundary checked in CI |
| Quality management | Versioned administrative checklist, reproducible acceptance report, quality counters and frozen review context | Software evidence only; not an NHR/ISO-certified quality system |
| Complex scalable pipelines | Existing durable support dispatch/recovery patterns; bounded synchronous clinical text ingestion/extraction | Later C6: add clinical source jobs, backpressure and failure isolation when actual processing warrants them; benchmark before a scale claim |
| Registry and EHR integration | Separate patient/source identity and explicit unknown values | C6: synthetic registry adapter and pinned FHIR sandbox profile; reconciliation/terminology tests; no registry integration is claimed in C2 |
| Multimodal data: text, ECG, imaging, wearables | C1 source manifest explicitly records text modality | Later source adapters need actual parsers, time/unit metadata, patient linkage, provenance and independent format checks; metadata alone does not demonstrate multimodal AI |
| Agentic AI, LLMs and clinical knowledge | Existing bounded agent/tool framework; C3 adds source-local retrieval, explicit-label extraction, an injected/mocked structured model adapter and manual-review fallback | Implemented as synthetic engineering evidence; no live model or clinical source-entailment result; compare against baseline before adding agent coordination |
| Federated data environments | Tenant isolation is a prerequisite | C6: separate site sandboxes, explicit query/egress policy and distributed failure tests; current multi-tenancy is not federation |
| Clinical research and outcome evaluation | Reproducible source/fixture fingerprints, regression methodology | C4/C7: clinician-reviewed rubric and study design; task accuracy, workflow time and clinical outcomes require distinct evidence |
| Multidisciplinary collaboration and Dutch | Dutch examples/messages and review-ready technical artifacts | Actual clinician/stakeholder collaboration and Dutch proficiency remain human evidence, not inferred from translated strings |

## Phased extensions with a reason to exist

1. **C1, implemented:** inspect synthetic referral text manifests; surface missing metadata and subject conflicts; require a bound administrative review. Preserve unknowns and block unsafe workflow completion.
2. **C2, implemented:** snapshot-scoped document version IDs, visible literal source comparison, coordinator review, immutable correction lineage and reviewed export. The current inline-text pipeline is bounded to 64 KiB and needs no asynchronous parsing. Registry reconciliation moves to C6 alongside the interoperability contract; no unused connector or queue was added solely for the advertisement.
3. **C3, implemented; C4 next:** bounded retrieval/extraction, immutable source proposals, unsupported-substring/attribution checks and explicit staging into reviewed corrections. C4 needs a separately designed rubric/dataset; the current label baseline and mocked adapter do not establish clinical entailment or model quality. Agent orchestration requires a measured improvement over one-agent and deterministic baselines.
4. **C5–C6:** validate languages and interoperability per source; prototype an isolated multi-site data boundary. Pick one additional modality from a demonstrated workflow need. For ECG/imaging/wearables, first establish parsing, timestamps/units, subject linkage and provenance; defer predictive medical claims.
5. **C7:** conduct supervised workflow validation with qualified stakeholders and a defined data/governance setting. Measure usability, operational failures and clinical outcomes separately. Real hospital collaboration, certification and academic qualifications cannot be supplied by a repository.

No real registry, hospital, ECG, imaging, wearable or federated infrastructure is connected. No paid API or hosting is required for C1. Subsequent infrastructure choices must be justified by measured data volume, access requirements and reviewer needs rather than by the advertisement's keywords.
