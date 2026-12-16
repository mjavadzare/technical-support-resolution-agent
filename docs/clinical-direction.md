# Clinical referral preparation: proposed next product phase

Status: [C1](clinical-c1.md), [C2](clinical-c2.md) and [C3](clinical-c3.md) are implemented as a synthetic-only domain/API, a separate local browser workspace and bounded source proposals. [C4's independent evaluation infrastructure](clinical-c4.md) is implemented with provisional annotations; qualified clinical/native-language review and its clinical exit remain open. The [source-context follow-up](clinical-source-context.md) removes the original baseline's eighteen observed critical cases on the unchanged visible corpus, without losing supported answers; it does not establish clinical readiness. [C5's offline multilingual review protocol](clinical-c5.md) is implemented with hash-bound per-language review packages and fail-closed verification; human native-language and clinical review remain uncollected (`not_collected`) for all six languages. [C6 interoperability and operational controls](clinical-c6.md) implement pinned FHIR R4 (`4.0.1`) synthetic bundle mapping (`ServiceRequest`/`DocumentReference`/`Provenance`), local profile validation, durable persisted dispatch/reconciliation, clinical token create/rotate/revoke lifecycle, append-only redacted audit logging (`GET /api/clinical/v1/audit/`) and an isolated recovery drill; live external FHIR test-server integration remains open. [C7's offline supervised validation protocol](clinical-c7.md) defines the five-task synthetic study contract, governance checklist and fail-closed session verifier; the study itself remains `not_started` with zero enrolled participants and `real_patient_use_authorized: false`. The C3 model adapter is mocked; the runtime uses a local baseline with zero model calls. No medical-quality result or patient deployment is established. Ordinary/production profiles keep clinical routes disabled.

## Intended user and outcome

Build a workspace for a referral coordinator and reviewing clinician to assemble a complete referral packet. A coordinator imports synthetic referral documents, sees missing administrative fields and conflicting document references, reviews source-linked draft facts and records what needs clarification. A clinician reviews the packet before export. The intended benefit is less manual document chasing; time saved and patient benefit remain hypotheses to measure.

For example, a synthetic referral has a request letter and two attachments, but one attachment identifies another fictional patient. The system flags the identifier mismatch, cites both document locations and blocks packet completion until a person resolves it. It must preserve the original material and correction history. It must not silently merge records or infer the missing identifier.

The initial module checks document completeness against a versioned, explicitly administrative checklist. It does not determine diagnosis, urgency, eligibility for care, treatment or medication. The checklist must not invent clinical prerequisites or become a gate denying care. A reviewer can record uncertainty and refer the packet for manual handling.

## Architecture decisions

Reuse organization scoping, immutable inputs, durable tasks, exact-context review, replay protection and recorded provenance as engineering patterns. Create separate clinical entities, roles, permissions, contracts and evaluation datasets; do not rename CSV amounts into medical values or treat existing report proof as clinical truth. A packet export is a reviewable artifact, not an automatic message or hospital-system write.

Python owns ingestion, evidence indexes, extraction adapters and workflow policy. TypeScript provides the document/source comparison and review interface with runtime-validated responses. Start with structured synthetic JSON and plain text; OCR/PDF processing follows only when source coordinates and extraction uncertainty can be preserved. Retrieved documents are untrusted data, with no authority to alter tool policy.

Use an isolated connector against a pinned FHIR version only when it serves the packet workflow. As a first interoperability target, FHIR R4 provides [ServiceRequest](https://hl7.org/fhir/R4/servicerequest.html) for service/referral requests, [DocumentReference](https://hl7.org/fhir/R4/documentreference.html) for document metadata and [Provenance](https://hl7.org/fhir/R4/provenance.html) for resource origin/activity. These are candidate mappings, not implemented conformance. Validate against the chosen profile and document unsupported fields; R4 is a deliberate compatibility target, not a claim that it is the latest release.

A single bounded extraction agent plus deterministic checks is the starting design. Add specialized extraction and contradiction-review agents only if an ablation beats this baseline on the same frozen cases and budget. Multiple agents sharing a model are not independent clinical verification. Knowledge graphs can be justified by cross-document identity/relationship queries; building physics, GNNs and reinforcement learning have no present requirement here.

## Phases and exit evidence

| Phase | Concrete deliverable | Required exit evidence |
| --- | --- | --- |
| C1: Domain contract | Separate module skeleton, intended-use statement, roles, packet schema and authored synthetic examples | Scope/permission tests; missing fields remain unknown; identifier mismatch blocks completion; no real patient data |
| C2: Traceable document workflow | Source-linked fields, immutable document versions, coordinator review and replay-safe packet export | Every accepted fact resolves to an exact document version and location; replacements invalidate affected reviews |
| C3: Bounded extraction and retrieval | Structured model adapter, local retrieval and deterministic fallback to manual review | Mocked provider timeout/malformed-output/injection cases pass; no model may export, send or approve a packet |
| C4: Clinical evaluation design | Separate versioned dataset/rubric with clinician review and template-disjoint partitions | Unsupported assertions, missed document conflicts, incorrect attribution and reviewer overrides measured separately; unknowns preserved |
| C5: Multilingual operator quality | English, Persian, Dutch, German, Japanese and Arabic review flows; language-specific extraction cases | Human language/clinical review and per-language measurements; translated UI alone is insufficient |
| C6: Interoperability and operations | Profile-validated FHIR sandbox adapter, access lifecycle, audit/export controls and recovery drills | Test-server contract checks; no arbitrary attachment URL fetches; scoped access and logging checks; failed exports reconcile without duplicates |
| C7: Supervised validation | Observed workflow study with consenting qualified reviewers and a defined deployment setting | Measured task completion, corrections, failure response and review time; real-data/privacy/security/clinical approvals resolved before any patient use |

C1 includes source manifests, quality counters and versioned pipeline provenance. Registry/multimodal and federated processing remain later, separately validated extensions.

C1–C3 development can use synthetic fixtures, scripted model responses and local Docker with no API or hosting spend. Actual model-language quality and clinician usefulness require later measurements; mocks cannot close those gates. Do not consume or relabel the support benchmark holdout for clinical tuning.

## Evaluation and operational boundaries

Document-level facts need both structural validity and source entailment; a schema-valid extraction can still be false. Predeclare critical failures such as cross-patient attribution, unsupported assertions or bypassed review, and stop candidate promotion on any observed occurrence. Score retrieval coverage, evidence attribution, unsupported facts and abstentions separately from administrative completeness. Freeze rubric and model configuration before comparing candidates. Record unknown model usage as unknown, and compare latency/cost only after actual instrumentation.

Keep synthetic fixtures in the repository and test exports visibly marked synthetic. A later patient deployment needs a separate data-flow, access, retention, provider and oversight review for its actual setting. Current support tokens, logs and CI artifacts must not become stores for patient records. The current repository establishes no HIPAA/GDPR compliance or medical-device status.

The design choices around human accountability, intended use, validation and privacy are informed by [WHO guidance on generative AI in health](https://www.who.int/news/item/18-01-2024-who-releases-ai-ethics-and-governance-guidance-for-large-multi-modal-models). They are engineering decisions for this proposed workflow, not an endorsement or a determination that it is safe for clinical use.
