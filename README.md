# Resolve · Technical Support Resolution Agent

Evidence-grounded support automation with operator-approved recovery and independently verified outcomes.

Resolve follows a failed CSV upload through investigation, a proposed retry or corrected input, background processing and report verification. A bounded agent can gather evidence and propose an action; the application owns authorization, approval, dispatch and the resolved state. The operator and synthetic clinical workspaces support English, Persian, Dutch, German, Japanese and Arabic, including Persian/Arabic RTL, localized input profiles and report exports.

**Languages:** [فارسی](docs/locales/fa.md) · [Nederlands](docs/locales/nl.md) · [Deutsch](docs/locales/de.md) · [日本語](docs/locales/ja.md) · [العربية](docs/locales/ar.md) · [language/API contract](docs/multilingual-support.md)

**Start here:** [architecture](docs/architecture.md) · [measured case study](docs/case-study.md) · [English demo](docs/demo-script.md) · [hiring/interview kit](docs/hiring-kit.md).

**Continue with another coding assistant:** [project handoff](docs/agent-handoff.md) · [Gemini context](GEMINI.md) · [coding-agent prompt](docs/gemini-start-prompt-fa.txt) · [web-chat package and workflow](docs/gemini-webchat.md).

**Clinical direction:** [Safety case](docs/clinical-safety-case.md) · [Local open-weight ablation](docs/clinical-local-model-eval.md) · [C7 validation protocol](docs/clinical-c7.md) · [C6 FHIR R4 & ops](docs/clinical-c6.md) · [C5 multilingual review](docs/clinical-c5.md) · [C4 evaluation](docs/clinical-c4.md) · [C3 bounded extraction](docs/clinical-c3.md) · [C2 workspace](docs/clinical-c2.md) · [C1 API/demo](docs/clinical-c1.md) · [phases C1 to C7](docs/clinical-direction.md) · [job requirements](docs/job-skills-mapping.md) · [TU/e infrastructure mapping](docs/clinical-data-infrastructure.md). The clinical sandbox has separate roles, immutable document snapshots and reviewed exports. English, Persian, Dutch, German, Japanese and Arabic UI flows use strict TypeScript contracts. Clinical functionality remains disabled in ordinary and production profiles; the separate browser profile is local and synthetic only.

## 30-second reviewer tour

Inspect these five areas first to verify production-engineering and Applied AI rigor directly in code:

1. **Durable two-phase outbox with leases and fencing CAS:** [clinical/fhir_dispatch.py](clinical/fhir_dispatch.py) commits `DISPATCHING` with bounded worker leases (`409 CLINICAL_DISPATCH_LEASE_ACTIVE`) before network I/O and fences stale zombie workers via Phase-2 monotone `attempts` CAS and deterministic `GET /Bundle?identifier=...` reconciliation.
2. **Tamper-evident audit chain (DB triggers + browser verification):** [clinical/audit_chain.py](clinical/audit_chain.py) maintains a per-organization SHA-256 hash chain under a deadlock-free sink lock (`ClinicalOrganization`), protected by PostgreSQL `BEFORE UPDATE OR DELETE` / SQLite `BEFORE UPDATE` triggers and verified independently in TypeScript ([frontend/src/clinical-contracts.ts](frontend/src/clinical-contracts.ts)).
3. **Neuro-symbolic extraction, token logprobs and Split Conformal Risk Control:** [clinical/evaluation/local_model_verifier.py](clinical/evaluation/local_model_verifier.py) and [clinical/evaluation/statistical_rigor.py](clinical/evaluation/statistical_rigor.py) pair deterministic verbatim Unicode code-point span verification + cross-field disjointness with UTF-8 byte-aligned Ollama `logprobs`, exact $2^G$ cluster randomization, Brier/NLL/ECE calibration and Split CRC, keeping HTTP runtime 100% zero-model (`promotion_eligible: false`).
4. **Fail-closed API security and DevSecOps CI:** [support/throttling.py](support/throttling.py) and [support_agent/production_settings.py](support_agent/production_settings.py) enforce Redis-backed DRF throttling (including on invalid-token brute-force probes), anti-`X-Forwarded-For` proxy-aware IP extraction, redacted JSON logs (`SafeJSONFormatter`) and CI security checks (Ruff Bandit `S` SAST + `pip-audit` + `npm audit`).
5. **Executable ISO 14971-style safety traceability:** [clinical/contracts/safety-hazard-log-v1.json](clinical/contracts/safety-hazard-log-v1.json) links `HAZ-01` to `HAZ-12` via AST verification to **29 code controls** and **40 test methods**, keeping open human/clinical gates (`HAZ-05`, C4/C5/C6 EHR/C7) explicitly visible instead of hidden.

### Clinical workspace and governance UI (synthetic local sandbox, 0 model calls)

| Six-language RTL workspace with Unicode `<mark>` citation spans | Read-only Governance & ISO 14971 Safety Case dashboard |
| :---: | :---: |
| ![Persian RTL synthetic clinical referral workspace with Unicode span highlighting](docs/images/clinical-workspace-fa-rtl.png) | ![English Governance and ISO 14971 Safety Case dashboard showing 29 controls, 40 tests, blocked promotion, and HAZ-05 open gap](docs/images/clinical-governance-en.png) |

*Left: Persian RTL `/clinical/` workspace displaying synthetic source text, exact Unicode code-point `<mark>` highlighting and dual-role review stepper across `en`, `fa`, `nl`, `de`, `ja` and `ar`. Right: Hash-sealed Governance & Safety Case panel (`GET /api/clinical/v1/governance/`, disabled `404` in production) surfacing `29 controls · 40 tests`, `0 model calls`, blocked clinical promotion and the transparent `HAZ-05` open gap.*

## Run the reviewer demo

Python 3.13, Git and the pinned dependencies are sufficient. On Windows:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py showcase --settings=support_agent.showcase_settings --output artifacts/showcase
```

Open `artifacts/showcase/report.md` or `report.json`. The demo creates its own disposable database, checks real policy/service paths and produces a verified report: **3 rows, total 30.00; zero extra attempts/jobs on replay**. It uses authored fixtures and a synthetic recovery decision, with **zero model calls**. No API key, `.env`, Docker, Redis or application database is used. [Linux/macOS commands and exact scope](docs/showcase-reproduction.md).

For the interactive UI, follow the [four-case operator demo](docs/operator-workspace.md). For actual Redis/PostgreSQL/TLS operations, use the separate [Docker runbook](docs/deployment-runbook.md).

## Engineering evidence

| What is demonstrated | Evidence and boundary |
| --- | --- |
| Bounded agent integration | Typed tools, evidence citations, budgets and persisted model-call attempts; live model quality is unmeasured |
| TypeScript at the API boundary | Strict browser source, runtime response validation, matched approval/proof checks, actual Django-to-TypeScript contract tests; [design](docs/adr/0004-typescript-api-boundary.md) |
| Durable automation | Approved retry, immutable corrected input, replay safety and unknown-outcome reconciliation; [reproducible reference](docs/evidence/showcase-v1/README.md) |
| Backend, security & CI | 400 Python tests (including 17 PostgreSQL row-lock/trigger concurrency tests), 11 Node tests, 46 production-container checks and dedicated DevSecOps `security-checks` (Ruff Bandit `S` SAST across 300 Python files, `pip-audit` and `npm audit` with 0 advisories) passing in [GitHub Actions CI](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49765115065) (`postgres-tests`, `security-checks`, `compose-smoke`, `production-smoke`), covering Redis-backed DRF rate throttling with brute-force and anti-XFF defense, six language profiles, real-worker recovery, trusted local TLS, fresh-database restore and the closed clinical-sandbox boundary; [prior validation](docs/clinical-c1-validation.md) |
| Evaluation discipline | Rules baseline 45/45 on authored development/validation cases; [raw reference](evaluation/reports/rules-v1-dev-validation.json); holdout untouched |
| Regression review | Matched report/grader fingerprints, critical-failure gates and template-level uncertainty; [collected scorecard](evaluation/reports/review-gates-v1/README.md) correctly blocks eligibility on insufficient evidence |
| Clinical C1 foundation | Separate synthetic referral contracts/roles, source manifests, administrative quality and exact-context review; 15 authored examples and 171 acceptance checks; [reference](docs/evidence/clinical-c1-v1/README.md); medical quality unassessed |
| Clinical C2 workflow | Four literal source-linked administrative fields, immutable correction lineage, separate coordinator/clinician reviews and replay-safe checksummed exports; [implementation and setup](docs/clinical-c2.md); no medical quality or deployment claim |
| C2 reference validation | 294 Python tests, 10 Node tests, five-language automated browser exercise and an actual checksummed native browser download; production/container results and limits in [the validation record](docs/clinical-c2-validation.md) |
| Arabic extension | Six-language support and clinical workflows, 298 Python tests, 11 Node tests, 42 production-container checks and an actual Arabic browser download; [source-specific validation](docs/arabic-validation.md) |
| Clinical C3 extraction | Bounded local retrieval, mocked model adapter, immutable proposals and explicit staging; 309 Python tests, 42 extraction DTO cases, 92 demo checks and 43 production-container checks; [validation](docs/clinical-c3-validation.md); no live-model or clinical-quality claim |
| Clinical C4 evaluation | Separate 96-case / 16-template provisional corpus in six languages, independent semantic/source graders and hash-bound reports; original baseline has 18 critical cases, so quality/promotion gates remain closed; [rubric and reproduction](docs/clinical-c4.md) |
| C4 source-context follow-up | Conservative six-language source exclusion with symmetric Python/TypeScript Unicode `Cf` invisible-control stripping & full case folding, inspectable reasons, strict v2/legacy TypeScript boundaries and paired regression gates; 18 observed critical cases resolved with no lost supported fields, lower retrieval coverage and clinical promotion still blocked; [results and limits](docs/clinical-source-context.md) |
| C4 v2 adversarial challenge | Separately-versioned 36-case / 6-template diagnostic (frozen v1 untouched): 18/18 resilience cases pass (72/72 supported fields, 0 critical), while 18 open-gap cases transparently quantify inline-paraphrase failures (6 critical) and narrative/mixed-doc recall ceilings (0/48); [details](docs/clinical-source-context.md) |
| C5 multilingual review protocol | Offline hash-bound six-language review packages (C4 corpus excerpts, source-context rules, 455-key UI catalog), fail-closed independent human annotation/agreement verifier and RTL/span checks; human review remains `not_collected` for all six languages; [protocol and boundaries](docs/clinical-c5.md) |
| C6 FHIR R4 & operational controls | Pinned FHIR R4 (`4.0.1`) `ServiceRequest`/`DocumentReference`/`Provenance` mapping, Draft 2020-12 profile validation, zero external attachment URLs, durable two-phase outbox with bounded worker leases (`409 CLINICAL_DISPATCH_LEASE_ACTIVE`) & Phase-2 monotone fencing-token CAS, LRU-bounded loopback FHIR R4 sandbox server with live TCP/HTTP fault-injection drill (25 checks across 6 languages + optional HAPI FHIR Docker profile), clinical token rotation/revocation invalidating export download cookies, per-organization SHA-256 hash-chained audit logs with PostgreSQL `BEFORE UPDATE OR DELETE` / SQLite `BEFORE UPDATE` immutability triggers (`manage.py verify_clinical_audit_chain` + independent browser TypeScript SHA-256 verification) and isolated C6 drill; certified EHR conformance and C7 remain open; [contract and drill](docs/clinical-c6.md) |
| C7 supervised study protocol | Offline pre-registered five-task synthetic study contract, consent/governance checklist and fail-closed observed-session/safety-stop verifier; study remains `not_started` (`0` observed sessions, `real_patient_use_authorized: false`); [protocol and boundaries](docs/clinical-c7.md) |
| Safety hazard traceability | Executable ISO 14971-style hazard register (`HAZ-01` to `HAZ-12`) verified offline via AST against 29 code controls and 40 test methods, explicitly documenting open gaps (`HAZ-05`) and non-medical-device boundaries; [safety case](docs/clinical-safety-case.md) |
| Clinical UI & governance dashboard | Six-language RTL/LTR clinical workspace (`/clinical/`, 455 UI keys) with strict Zod/SHA-256 contracts across C2/C3/C6 FHIR R4/hash-chained audit logs and a read-only hash-sealed Evaluation & ISO 14971 Safety Case dashboard (`GET /api/clinical/v1/governance/`, disabled `404` in production), verified live on desktop & mobile browsers |
| Neuro-symbolic cascade, logprobs & CRC eval | Evaluation-only loopback Ollama harness (`local_model_transport.py`, `local_model_verifier.py`, `local_model_benchmark.py`, `statistical_rigor.py`) with two-stage neuro-symbolic cascade, label-scoped cross-field disjoint Unicode span verification (plus `persian_arabic_variant_rejections` telemetry), token-level `logprobs` alignment, exact $2^G$ paired cluster randomization, proper calibration scoring (Brier/NLL/ECE) and template-stratified Split Conformal Risk Control; [archived clean-commit `qwen2.5:1.5b` evidence](docs/evidence/clinical-local-eval-v1/README.md) across all **132 cases**: disjoint-span `c4_v1` cascade (24 calls) eliminates 5/5 `omitted-field` role-swap criticals (`critical: 6 -> 1`, `-83.3%`), achieving `100.00%` safe abstention (`126/126`), `99.07%` precision (`214/216`), `82.95%` recall (`+28 / -0`), `78.9%` lower neural NLL via `token_logprob` and theoretical-minimum Split CRC bound `0.0204` (`heldout_eval_risk = 0.0104 <= 0.05`), while an opt-in Stage-1.5 obsolescence gate ablation honestly documents 100% positive-class collapse at 1.5B scale (kept off by default; HTTP runtime remains zero-model, `promotion_eligible: false`); [protocol & results](docs/clinical-local-model-eval.md) |
| Context experiment | 135 paired trials / 270 replays, zero semantic changes, 0.80% fewer cumulative synthetic context bytes; [reference](evaluation/reports/context-json-v1/README.md); no measured token/cost saving |

```mermaid
flowchart LR
    O[Operator] --> A[Scoped Django APIs]
    L[Bounded agent] --> T[Evidence and proposal tools]
    T --> A
    A --> D[(PostgreSQL business state)]
    A --> Q[Durable dispatch intent]
    Q --> W[Redis and Celery]
    W --> V[Independent report verifier]
    V --> D
    O --> P[Approve exact action]
    P --> A
```

The model cannot approve its own action or declare success through prose. [Architecture and failure paths](docs/architecture.md) explain the consistency boundaries.

## Current scope

The reviewer package is designed for **Applied AI Engineer / AI Software Engineer** discussions and is released under the [MIT License](LICENSE). Any reviewer can reproduce the zero-model showcase and evaluation checks locally. A recorded public walkthrough remains optional.

Docker/CI and automated browser acceptance are validated. The [maintainer self-test](docs/self-pilot.md), external-user feedback/retest cycle, hosted operation, live model comparison and independent holdout remain open gates. Customer replies/handoffs are internal drafts/records. See the [case study](docs/case-study.md) for claims that the current evidence does and does not support.

<details>
<summary>Detailed specifications and implementation records</summary>

## Specifications

| Document | Purpose |
| --- | --- |
| [Product specification](docs/product-spec.md) | Customer, scope, outcomes, and acceptance criteria |
| [Scenario specifications](docs/scenarios.md) | The three initial workflows and their failure cases |
| [CSV and report contract](docs/csv-report-contract.md) | Deterministic input validation, report calculation, and verification |
| [State and data model](docs/state-and-data.md) | Entities, transitions, concurrency, and invariants |
| [Tool contracts](docs/tool-contracts.md) | Agent tools, authorization, and execution rules |
| [Evaluation plan](docs/evaluation.md) | Ground truth, baselines, metrics, and release gates |
| [Roadmap and Phase 2 backlog](docs/roadmap.md) | Implementation order and completion criteria |
| [Architecture decision](docs/adr/0001-product-boundary.md) | Initial stack and product boundaries |
| [Investigator implementation decision](docs/adr/0002-bounded-investigator.md) | Model loop, persistence, replay, and orchestration tradeoff |
| [Approved recovery](docs/recovery.md) | Operator APIs, durable execution, outcome reconciliation and a demo without model access |
| [Operator workspace](docs/operator-workspace.md) | Browser workflow, free demo, human review and internal handoffs |
| [Operator interface decision](docs/adr/0003-operator-workspace.md) | Same-origin buildless UI, authentication boundary and append-only feedback |
| [Context and cost experiments](docs/context-experiments.md) | Offline replay, frozen criteria, per-call telemetry, usage accounting and live-report comparison |
| [Production runtime](docs/production-runtime.md) | Security, token access, logging, maintenance and health boundaries |
| [Docker operational runbook](docs/deployment-runbook.md) | Local TLS, release/rollback, backup/restore and CI reproduction |
| [Corrected input lifecycle](docs/corrected-input.md) | Authorized replacement, immutable history, replay and durable verification |
| [Maintainer self-test](docs/self-pilot.md) | Predeclared tasks, free local setup, honest feedback and measurement boundaries |
| [Reviewer showcase](docs/showcase-reproduction.md) | One-command isolated reproduction, measured report and CI artifact |
| [Multilingual support](docs/multilingual-support.md) | UI, ticket language, explicit CSV profiles, exact formatting and zero-cost validation |

## Machine-readable decision contract

[Investigation result JSON Schema](contracts/investigation-result.schema.json) describes the structured result of an investigation. [Examples](contracts/examples/) illustrate an action proposal, a queue escalation, a request for customer action, and a verified resolution.

The examples are authored specification fixtures. They are not outputs from a deployed agent. Schema validity alone does not establish that evidence exists, an action is authorized, or a report is correct; the backend must verify those facts.

## First release boundary

- One CSV-to-report workflow, with multiple isolated demo organizations.
- A single investigating agent with bounded, typed tools.
- Operator approval for every retry during the initial pilot.
- Draft customer replies reviewed by an operator.
- Resolution based on verified job and artifact state.
- Versioned evaluation cases and recorded model, tool, latency, and cost information.

The [roadmap](docs/roadmap.md) separates implementation milestones from deployment, real-user validation, and portfolio publication.

</details>
