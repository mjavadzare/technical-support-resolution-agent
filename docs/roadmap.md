# Roadmap

Milestones depend on demonstrated behavior rather than calendar dates. Status records completed work, not planned capabilities.

| Phase | Milestone | Status | Exit criterion |
| --- | --- | --- | --- |
| 1 | Product and contracts | Complete | Scope, scenarios, states, tool permissions, evaluation definitions, and valid result fixtures exist |
| 2 | Simulator and tool foundations | Complete | CSV jobs run locally; controlled faults and scoped observation APIs work |
| 3 | Evaluation dataset and baseline | Complete | Fixtures, split, oracle, and rules-baseline report are reproducible |
| 4 | Investigating agent | Implemented; live comparison pending | Bounded agent produces evidence-linked decisions and a measured baseline comparison |
| 5 | Approved recovery and verification | Complete | Retry, approval, persistence, reconciliation, and final-state checks pass their acceptance cases |
| 6 | Operator product | Complete | Operators can investigate, review, approve, correct, and record an internal handoff through the UI |
| 7 | Quality and cost optimization | Offline study implemented; live/holdout gates pending | Controlled experiments report quality, latency, and cost tradeoffs |
| 8 | Deployment and operational readiness | Docker/CI candidate validated; hosted gate deferred | Access, recovery, monitoring, release, and backup/restore checks pass |
| 9 | Real-user pilot | Self-test tooling ready; maintainer feedback and external-user gates pending | Real usage and at least one feedback-to-release cycle are documented |
| 10 | Hiring presentation | Reviewer package validated; public access/license/recording pending | Reproducible demo, English presentation, architecture explanation and measured case study; public publication decisions completed |

Documentation and decision records are maintained throughout. Phase 10 consolidates the evidence rather than postponing documentation until the end.

## Next direction: clinical referral preparation

The maintainer selected a medical/clinical domain rather than the building-specific research direction. [Clinical referral preparation](clinical-direction.md) defines separate C1–C7 phases. [C1](clinical-c1.md) implements synthetic contracts, administrative checks and source provenance. [C2](clinical-c2.md) adds the six-language clinical browser workspace, literal source links, immutable correction snapshots, separate coordinator/clinician reviews and replay-safe export. [C3](clinical-c3.md) adds bounded local retrieval, immutable source proposals, a mocked model adapter and explicit staging into corrections. [C4](clinical-c4.md) adds provisional independent evaluation, followed by [source-context corrections](clinical-source-context.md). Clinical functionality remains local and synthetic; qualified annotation review is open. The [job-skill mapping](job-skills-mapping.md) and [TU/e infrastructure mapping](clinical-data-infrastructure.md) distinguish implemented evidence from future requirements.

Shared infrastructure now includes strict TypeScript at the operator API boundary and [paired evaluation review gates](regression-gates.md). The present 15-template benchmark cannot satisfy the declared uncertainty threshold; no model/profile is promoted from that evidence. API and hosting spend remain deferred.

## Phase 2 implementation backlog

| ID | Task | Acceptance criterion | Depends on |
| --- | --- | --- | --- |
| P2-01 | Scaffold the Python service and local dependencies | Documented commands start Django, PostgreSQL, Redis, and a worker; health checks expose dependency failures | Phase 1 |
| P2-02 | Implement the specified deterministic CSV/report contract | Valid input yields a reproducible report; missing fields and invalid values yield structured errors; size limits are enforced | P2-01 |
| P2-03 | Implement organization, principal, ticket, job, attempt, artifact, and event models | Migrations apply on an empty database; two demo organizations have isolated records | P2-01 |
| P2-04 | Implement authenticated upload, ticket, and job-status APIs | An authorized upload creates a scoped job and attempt; unauthorized cross-organization reads/writes fail | P2-02, P2-03 |
| P2-05 | Implement background report generation | Queued jobs become successful reports or typed failures; input hashes and attempt identity remain traceable | P2-04 |
| P2-06 | Add explicit simulator fault controls | A developer can reproducibly trigger transient dependency failure, queue delay, and invalid input; simulator controls are disabled outside the demo/test configuration | P2-05 |
| P2-07 | Implement scoped observation tools and evidence records | Ticket/job reads, bounded events, curated runbook search, and report inspection follow the specified contracts | P2-03, P2-05 |
| P2-08 | Verify the simulator's critical behavior | Meaningful integration checks cover ownership, transitions, validation, attempt identity, and artifact verification | P2-06, P2-07 |
| P2-09 | Document the local demo and seed data | A fresh checkout can load two organizations and reproduce all three scenarios using documented commands | P2-08 |

Phase 4 adds durable action proposals and `propose_retry` to the observation tools, so `action_proposed` results contain a real backend-created action ID. The action record is introduced with that capability. Approval and execution are added in Phase 5; Phase 4 proposals never dispatch product work. The simulator's independent policy oracle grades proposal eligibility. Tests introduced in Phase 2 cover the simulator's business behavior, not model performance.

## Phase 3 implementation record

| ID | Task | Result |
| --- | --- | --- |
| P3-01 | Versioned fixtures and split integrity | 60 cases, 20 semantic templates, template-disjoint 30/15/15 partitions |
| P3-02 | Isolated fixture runner and independent oracle | Rollback cases, observation-only client, evidence checks, and independent state/content grading |
| P3-03 | Rules baseline and reproducible reports | CLI, source/data fingerprints, complete traces, and explicit measurement boundaries |
| P3-04 | Reference publication and integration verification | 45/45 development/validation decisions; unused holdout; 77 PostgreSQL tests and Docker reproduction passed |

## Planned release points

Phase 2 verification is recorded in [its validation record](phase-2-validation.md); Phase 3 results are in [the baseline validation record](phase-3-validation.md). Phase 4 implementation and limitations are recorded in [the agent validation record](phase-4-validation.md). The maintainer explicitly deferred paid API calls, so the measured live-model comparison remains an open Phase 4 gate. Phase 5 completed the independent approval/execution workflow; see [its validation record](phase-5-validation.md) and [recovery guide](recovery.md). Phase 6 completed the [operator workspace](operator-workspace.md), with its boundaries and checks in [the validation record](phase-6-validation.md). A synthetic control-plane decision is not model-quality evidence.

## Phase 6 implementation record

| ID | Task | Result |
| --- | --- | --- |
| P6-01 | Scoped queue and case projections | Bounded read-only APIs; polling does not manufacture audit evidence |
| P6-02 | Operator interface | Responsive English workspace with evidence citations, separate approve/execute controls and verification proof |
| P6-03 | Human review | Append-only corrections, saved reply drafts and internal handoff targets; version checks and execution locks |
| P6-04 | Demo without model access | Four cases in one isolated organization, labeled synthetic proposal and zero model requests |
| P6-05 | Verification | Browser interactions, PostgreSQL concurrency checks, real Redis/Celery recovery and Docker asset serving |

The Phase 6 handoff is an internal saved record. S03 corrected-upload linking was subsequently implemented for the Phase 9 self-test. External delivery remains separate work; a saved handoff does not establish delivery.

The Phase 9 prerequisite is implemented through the [corrected-input lifecycle](corrected-input.md): preserved original job, authorized replacement, independently verified new report and replay-safe reconciliation. External handoff/message delivery requires an integration decision and explicit operator authorization.

## Phase 7 implementation record

| ID | Task | Result |
| --- | --- | --- |
| P7-01 | Freeze experiment criteria | Versioned plan committed before measurement; known splits only |
| P7-02 | Instrument and compare context profiles | Per-call bytes; lossless, run-frozen encoders; original evidence/history retained |
| P7-03 | Run controlled offline study | 45 cases, 135 paired trials, zero semantic changes; 0.80% less synthetic context data |
| P7-04 | Account for cost and score live reports | Explicit rate snapshots, cached input, unknown usage handling, paired predeclared gates |
| P7-05 | Live quality/token/cost and independent holdout | Pending; paid requests remain deferred and holdout is untouched |

The [experiment guide](context-experiments.md) and [validation record](phase-7-validation.md) distinguish serialization compatibility from model quality. The offline gate passed; no model benefit or production-profile promotion is claimed. Full Phase 7 completion remains open rather than substituting mock usage for measured token/cost results.

## Phase 8 implementation record

The maintainer selected Docker and CI without hosting/model costs. This container scope is validated; a hosted pilot candidate remains deferred. The [validation record](phase-8-validation.md) and [operational runbook](deployment-runbook.md) state the evidence and remaining gates.

| ID | Task | Result |
| --- | --- | --- |
| P8-01 | Container runtime and request boundary | Non-root Gunicorn, manifest assets, private socket, local TLS and strict production settings |
| P8-02 | Recurring recovery and monitoring | Bounded advisory-locked cycles, fair reconciliation and real worker round-trip freshness |
| P8-03 | Access lifecycle | New scoped operator credentials, exclusive private output, revocation and active-principal rechecks |
| P8-04 | Backup/restore and release operations | Guarded fresh-target PostgreSQL restore, state digest/report checks, release and rollback runbook |
| P8-05 | Real hosting and operational observation | Deferred; public domain/TLS, off-host encrypted retention, alert routing, host recovery and actual usage remain open |

- After Phase 4: investigation demo, with no recovery side effects.
- After Phase 6: end-to-end operator workflow in the controlled environment.
- After Phase 8's hosted gate: a deployed candidate for the pilot; Docker/CI acceptance alone does not establish this.
- After Phase 9: a product with documented real-use evidence.

## Phase 9 scope

Only the maintainer is currently available to participate. The [predeclared self-test](self-pilot.md) provides a fresh isolated fixture, UI correction/history, append-only participant feedback and a sanitized summary. Automated browser/API acceptance uses separate `automated_acceptance` sessions. No automated run counts as participant evidence. Feedback collection and one observation-to-release-to-retest cycle remain pending until the maintainer actually performs them. External users, live model measurements, hosting and the holdout remain deferred gates.

## Phase 10 reviewer package

The maintainer asked to proceed to presentation after automated acceptance. This does not mark the real-user pilot complete. The [reviewer showcase](showcase-reproduction.md) supplies a disposable, no-model reproduction path and source-attributed results. The [architecture](architecture.md), [case study](case-study.md), [English demo script](demo-script.md), [hiring kit](hiring-kit.md) and [preserved CI evidence](evidence/showcase-v1/README.md) are prepared for authorized review. Validation is recorded in [Phase 10 evidence](phase-10-validation.md).

## Multilingual product extension

Arabic was added before C3 with 419 translations, RTL, explicit CSV formatting and a versioned clinical packet schema that preserves earlier approval fingerprints. [Arabic validation](arabic-validation.md) records the six-language API/worker/CI coverage and the native Arabic browser download. The earlier five-language reference below remains historical.

Requested after Phase 10: English plus Persian, Dutch, German and Japanese across UI, errors, authored runbooks, ticket/agent language configuration, native CSV profiles and verified exports. Runtime implementation and zero-model acceptance are complete; [contract and native quickstarts](multilingual-support.md), [validation](multilingual-validation.md). Native-speaker translation review and per-language live model evaluation remain separate release gates. Earlier English evaluation/participant/hosting gates are unchanged.

Public visibility, licensing and an actual recorded public demo remain owner/publication decisions. The repository stays private. The package does not invent user feedback or live-model measurements to close earlier gates.

No release is described as production-proven before real operation has been observed. Broader ticket integrations, autonomous approvals, multi-agent decomposition, and advanced anomaly detection require a later decision informed by pilot findings.

## Clinical C4 evaluation infrastructure

[C4](clinical-c4.md) now provides a separate provisional corpus, independent semantic/source graders, per-language/template reports and bound optional reviewer observations. The [source-context follow-up](clinical-source-context.md) resolves the eighteen original critical cases on the fixed visible corpus, with no lost supported fields and a documented retrieval reduction. Qualified annotation/native-language review and the clinical C4 exit are still open. C5–C7 and support participant/hosting/live-model gates are unchanged.
