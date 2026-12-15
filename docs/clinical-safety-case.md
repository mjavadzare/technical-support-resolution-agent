# Clinical engineering safety case and hazard traceability

> [!IMPORTANT]
> **Regulatory boundary:** Resolve is a synthetic-data engineering portfolio and local sandbox. It is **not** a medical device, carries **no** ISO 14971, IEC 62304, HIPAA, GDPR, EU MDR or EU AI Act certification, and must not be used for real patients. The structures below apply medtech risk-traceability engineering discipline strictly to the bounded synthetic administrative referral workflow.

## Intended-use boundary (non-SaMD administrative scope)

- **In scope:** Synthetic administrative referral completeness preparation (`patient_id`, `referrer`, `receiving_service`, `authored_on`), immutable document versioning, literal Unicode code-point source citations, separate coordinator and clinician administrative reviews, and profile-validated synthetic FHIR R4 (`4.0.1`) export preparation/reconciliation.
- **Explicitly out of scope:** Diagnosis, clinical urgency/triage, treatment or medication recommendation, patient eligibility or care-denial decisions, real patient records (PHI/PII), autonomous approval or export by any AI/model component, and live EHR writes.
- **EU MDR / EU AI Act positioning:** Clinical routes stay disabled (`404`) in ordinary and production profiles. Any future transition toward real-patient clinical workflow assistance would require formal regulatory classification, a quality management system (QMS), clinical evaluation, data-protection impact assessment (DPIA) and qualified clinical governance outside this repository.

## Executable ISO 14971-style hazard register

[safety-hazard-log-v1.json](../clinical/contracts/safety-hazard-log-v1.json) binds **12 domain hazards (`HAZ-01`–`HAZ-12`)** directly to their code controls, exact automated verification test methods, residual risks and open external/human gates. [safety_traceability.py](../clinical/evaluation/safety_traceability.py) parses the repository AST offline and fails closed in CI if any referenced code file or verification test method is deleted or renamed:

| ID | Hazard | Control status | Residual risk / open gate |
| --- | --- | --- | --- |
| `HAZ-01` | Cross-patient attribution or mismatched attachment | `verified_in_code` | Submitted metadata only; no live MPI verification |
| `HAZ-02` | Fabricated or unsupported administrative field values | `verified_in_code` | Literal match is not semantic entailment; C4 clinician review open |
| `HAZ-03` | Unicode code-point offset drift across RTL/CJK/astral scripts | `verified_in_code` | C5 native-speaker terminology review open across 6 languages |
| `HAZ-04` | Extraction from explicit example, obsolete or quoted documents | `verified_in_code` | Whole-document exclusion lowers C4 v1 retrieval 93.02% → 83.72% |
| `HAZ-05` | Paraphrased inline obsolescence evading heading-only filter | `partial_known_gap` | **Open gap:** 6/6 critical on v2 challenge; requires human review / future semantic model |
| `HAZ-06` | Bypassed dual-role review or autonomous agent approval/export | `verified_in_code` | Software checks separate accounts, not real clinician credentials |
| `HAZ-07` | Stale-context approval or silent mutation of reviewed history | `verified_in_code` | DB superusers bypass ORM hooks; external WORM archive not deployed |
| `HAZ-08` | Cross-org leakage or clinical sandbox exposure in production | `verified_in_code` | Hosted perimeter / pen-testing open; CI verifies production `404` |
| `HAZ-09` | Arbitrary remote attachment URL fetch (SSRF) in FHIR R4 export | `verified_in_code` | Local Draft 2020-12 schema only; official HL7 Validator open |
| `HAZ-10` | Duplicate FHIR R4 bundle after timeout or hard worker crash | `verified_in_code` | Two-phase `dispatching` outbox tested via mocks; live FHIR server open |
| `HAZ-11` | Stale token/cookie reuse after rotation/revocation or log leakage | `verified_in_code` | Downloaded local files cannot be remotely wiped; endpoint DLP open |
| `HAZ-12` | Premature clinical promotion or fabricated human validation | `verified_in_code` | C4/C5 human review and C7 observed study remain open (`not_started`) |

## IEC 62304-style software lifecycle artifact map

| Lifecycle activity | Repository artifacts |
| --- | --- |
| Software requirements & scope | [product-spec.md](product-spec.md), [clinical-direction.md](clinical-direction.md), [clinical-c1.md](clinical-c1.md)–[clinical-c7.md](clinical-c7.md) |
| Architecture & design decisions | [architecture.md](architecture.md), [docs/adr/](adr/) (`0001`–`0004`), JSON Schemas in [clinical/contracts/](../clinical/contracts/) |
| Risk management & traceability | [safety-hazard-log-v1.json](../clinical/contracts/safety-hazard-log-v1.json), [safety_traceability.py](../clinical/evaluation/safety_traceability.py) |
| Verification (unit, contract, crash, browser, container) | 360+ Python tests, 11 Node/TS tests, real Django-to-TS contract suite, `clinical_c6_drill`, `deploy/ci_smoke.py` |
| Configuration & release provenance | Canonical SHA-256 input/assessment/corpus/bundle digests, pinned dependencies, clean-commit evaluation guards, CI artifacts |

## Offline verification

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.safety_traceability --check
.venv/Scripts/python.exe -X utf8 manage.py test clinical.tests.test_safety_traceability --verbosity 2
~~~
