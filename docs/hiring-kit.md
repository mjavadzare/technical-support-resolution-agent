# Hiring and interview kit

Use these as project descriptions, not employment history. The owner should adapt them to their actual contribution and review the [evidence ledger](case-study.md) before adding a metric. Repository access is currently private; link only to destinations a reviewer can access. Do not claim a recorded/public demo until one exists.

## Project card

**Resolve — evidence-grounded support automation & bounded clinical referral workflow**

Built a bounded agent integration, durable CSV-report recovery workflow and a separate synthetic six-language clinical referral sandbox (C1–C7 engineering scope) with strict TypeScript/Zod/SHA-256 API boundaries, scoped tools, dual-role human review, immutable history, offline evaluation harnesses, a real zero-cost local open-weight model ablation (`qwen2.5:1.5b`), an AST-verified ISO 14971-style hazard register (`HAZ-01`–`HAZ-12`), pinned FHIR R4 (`4.0.1`) export/two-phase crash-safe reconciliation verified over real loopback TCP sockets, a read-only clinical governance dashboard and operational Docker/CI checks. Includes reproducible zero-model demos and drills.

**Stack:** Python 3.13, Django/DRF, PostgreSQL, Celery, Redis, strict TypeScript/Zod/esbuild, JSON Schema Draft 2020-12, mocked OpenAI Responses adapter, evaluation-only loopback Ollama adapter, FHIR R4 (`4.0.1`) adapter & loopback sandbox HTTP server, Gunicorn, WhiteNoise, Caddy, Docker Compose and GitHub Actions. No paid model API spend or clinical readiness is claimed. See [why the loop is framework-independent](adr/0002-bounded-investigator.md).

## Resume bullets: Applied AI Engineer

- Built a bounded support-investigation agent and a separate synthetic clinical referral extraction/review workflow across six languages (`en`/`fa`/`nl`/`de`/`ja`/`ar`, including Persian/Arabic RTL and Unicode code-point citation offsets), keeping agent proposals strictly isolated from human approval and export authority.
- Designed independent offline evaluation harnesses and paired regression gates: support rules baseline (45/45 on dev/validation, separate unused holdout), clinical C4 source-context follow-up resolving 18/96 observed critical cases with zero lost supported fields (explicitly reporting retrieval coverage falling 93.02% → 83.72%), and a separately-versioned 36-case v2 adversarial challenge suite quantifying both resilience invariants (72/72) and open inline-paraphrase/narrative recall gaps.
- Engineered an evaluation-only loopback Ollama harness with deterministic verbatim Unicode span verification, template-cluster bootstrap (1,000 resamples) and risk-coverage analysis; diagnosed 100% all-null GBNF grammar collapse on local `qwen2.5:1.5b` (`legacy_anyof_v1`), engineered `flat_v2` slim chunks cutting input tokens 50.7% and raising `challenge_v2` recall `0.00% → 65.00%` (`+20/24` narrative-prose fields across all 6 languages) while blocking `22` live hallucinations — and rejected runtime promotion based on critical-case regression (`6 → 9`, 95% bootstrap delta `[+2.8%, +13.9%]`) and uncalibrated flat confidence (`19.6%` selective risk at `0.95`).
- Ran 135 paired context-encoding trials across 45 authored cases (zero semantic changes, 0.80% fewer cumulative synthetic context bytes) and built hash-bound offline verification protocols for C5 multilingual human review (`not_collected`), C7 supervised validation (`not_started`) and an AST-verified ISO 14971-style safety hazard register (`HAZ-01`–`HAZ-12` → 26 code controls / 36 test methods).

## Resume bullets: AI Software Engineer

- Implemented approved retries, immutable corrected inputs, version-bound authorization, replay safety and unknown-outcome reconciliation in Django/PostgreSQL/Celery, plus strict TypeScript/Zod/SHA-256 browser contracts (`455` six-language UI keys, live desktop/mobile RTL/LTR QA) tested against real Django API responses across support, C2/C3 extraction, FHIR R4 export, scoped audit logs and a read-only clinical governance dashboard.
- Built a pinned FHIR R4 (`4.0.1`) synthetic referral export adapter (`ServiceRequest`/`DocumentReference`/`Provenance`) enforcing zero external attachment URL fetches, a two-phase crash-safe `DISPATCHING` outbox reconciled via `GET /Bundle?identifier=...` over real loopback TCP sockets (surviving post-commit TCP drops, HTTP 503, OS read timeouts and process crashes without duplicate POSTs, plus host-proxy bypass `trust_env=False`), host-admin token create/rotate/revoke lifecycle (invalidating in-flight signed download cookies) and append-only redacted audit trails.
- Hardened a Docker production candidate with trusted local TLS, real-worker recovery, scoped access/revocation, fresh-database backup/restore and disabled clinical-route (`404`) enforcement (46 checks defined in `deploy/ci_smoke.py`), alongside one-command isolated zero-model showcase and operational drills.

When mentioning test counts, cite the source release and distinguish local skipped PostgreSQL checks from the PostgreSQL CI suite. Do not translate test coverage into a reliability percentage or production SLO.

## Interview answers grounded in this repository

**Where is the agent useful if the baseline already scores 45/45?**

That score is on a small authored set, and it belongs to rules, not the model. Added model value has not been demonstrated. A credible next step is a fixed live comparison and broader user-derived cases. If deterministic rules remain sufficient, they may be the better product choice.

**What happens if a worker disappears after the request was accepted?**

The committed execution/attempt/outbox or replacement record survives the client. Recovery reconciles that identity and can republish pending work. At the deadline an unknown outcome is escalated and redispatch suspended. Late terminal evidence can still be verified. There is no universal exactly-once claim.

**Why build a small loop instead of adopting a graph framework?**

One bounded investigation and a terminal decision fit the existing Django state model. A second checkpoint store would add a consistency boundary without a demonstrated need for resumable reasoning. Revisit that choice when branching, checkpoints or multiple agents are justified by actual use.

**How do you prevent a model from authorizing its own action?**

The model may propose a retry through a scoped tool. The backend checks stored evidence and current eligibility. Operator review binds the exact action/hash/version and expiry; execution is a service operation, not a model tool. Report verification independently checks identity and content before resolution.

**What did the context experiment save?**

It reduced cumulative synthetic serialized context bytes by 0.80% with no semantic changes in the paired replay. Actual model tokens, cost and inference latency were not measured. The compact encoder was not promoted to production.

**Why didn't you promote `qwen2.5:1.5b` after raising its recall above the rules baseline?**

On the 36-case `challenge_v2` suite, fixing GBNF `anyOf` all-null collapse with `flat_v2` lifted `qwen2.5:1.5b` recall from `0.00%` to `65.00%` (beating the baseline's `60.00%` by recovering `+20/24` narrative-prose fields across six languages) and our verbatim span verifier blocked `22` live hallucinations. Yet critical failures increased from `6` to `9` (template-cluster bootstrap 95% delta `[+2.8%, +13.9%]`), `-13` BiDi spans were lost, and self-reported confidence was completely uncalibrated (`97/97` accepted at threshold `0.95`). Higher headline recall never overrides safety regressions or uncalibrated abstention, so HTTP runtime stayed zero-model.

**How do you prove crash-safe external FHIR delivery beyond unit mocks?**

`execute_fhir_dispatch` commits `state="dispatching"` in Phase 1 before any network I/O, runs delivery outside open DB transactions, and commits the outcome in Phase 2; if a process crashes after remote persistence, recovery reconciles via `GET /Bundle?identifier=...` first instead of blind-POSTing. We verified this over real loopback TCP sockets against `clinical/fhir_sandbox_server.py` (post-commit TCP socket drops, HTTP 503, OS read timeouts, pre-commit HTTP 500 and crash injection), which also caught a real host-proxy leak (`httpx.Client` inheriting Windows proxy settings for loopback Bearer requests, fixed via `trust_env=False`).

**Is this production-ready?**

It is a production-oriented project with an operational Docker candidate validated in CI. Hosted traffic, organizational identity integration, alert routing, off-host encrypted backup retention, real-user behavior, qualified clinical/native-language review and certified EHR conformance remain open. Demonstrate the tested boundary instead of promising deployment-proven reliability.

## Evidence to bring to an interview

Open the [architecture](architecture.md), [showcase reference](evidence/showcase-v1/README.md), [case study](case-study.md), [safety case](clinical-safety-case.md), [C6 FHIR R4 & live sandbox](clinical-c6.md), [local open-weight ablation](clinical-local-model-eval.md), [production validation](phase-9-validation.md) and [English script](demo-script.md). Prepare one approved-recovery failure path, one two-phase FHIR crash-recovery trace and the `legacy_anyof_v1` vs `flat_v2` ablation table to explain from code. Keep raw credentials and private feedback off-screen. A public repository/license decision and recording remain separate publication work.
