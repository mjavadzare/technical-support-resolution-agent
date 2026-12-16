# Hiring and interview kit

Use these as project descriptions, not employment history. The owner should adapt them to their actual contribution and review the [evidence ledger](case-study.md) before adding a metric. Released under the [MIT License](../LICENSE). Do not claim a recorded demo until one exists.

## Project card

**Resolve — evidence-grounded support automation & bounded clinical referral workflow**

Built a bounded agent integration, durable CSV-report recovery workflow and a separate synthetic six-language clinical referral sandbox (C1–C7 engineering scope) with strict TypeScript/Zod/SHA-256 API boundaries, scoped tools, dual-role human review, immutable history, offline evaluation harnesses, a real zero-cost local open-weight neuro-symbolic cascade & `logprobs`/Conformal Risk Control ablation (`qwen2.5:1.5b`), an AST-verified ISO 14971-style hazard register (`HAZ-01`–`HAZ-12`), pinned FHIR R4 (`4.0.1`) export with bounded-lease/fencing-token-CAS reconciliation verified over real loopback TCP sockets, tamper-evident SHA-256 hash-chained audit logs with PostgreSQL `BEFORE UPDATE OR DELETE` triggers, a read-only clinical governance dashboard and operational Docker/CI checks (391 PostgreSQL tests + 11 Node tests + 46 production-smoke checks green in GitHub Actions). Includes reproducible zero-model demos and drills.

**Stack:** Python 3.13, Django/DRF, PostgreSQL, Celery, Redis, strict TypeScript/Zod/esbuild, JSON Schema Draft 2020-12, mocked OpenAI Responses adapter, evaluation-only loopback Ollama adapter, FHIR R4 (`4.0.1`) adapter & loopback sandbox HTTP server, Gunicorn, WhiteNoise, Caddy, Docker Compose and GitHub Actions. No paid model API spend or clinical readiness is claimed. See [why the loop is framework-independent](adr/0002-bounded-investigator.md).

## Resume bullets: Applied AI Engineer

- Built a bounded support-investigation agent and a separate synthetic clinical referral extraction/review workflow across six languages (`en`/`fa`/`nl`/`de`/`ja`/`ar`, including Persian/Arabic RTL, Unicode code-point citation offsets and symmetric Python/TypeScript `Cf` invisible-control anti-bypass hardening), keeping agent proposals strictly isolated from human approval and export authority.
- Designed independent offline evaluation harnesses and paired regression gates: support rules baseline (45/45 on dev/validation, separate unused holdout), clinical C4 source-context follow-up resolving 18/96 observed critical cases with zero lost supported fields (explicitly reporting retrieval coverage falling 93.02% → 83.72%), and a separately-versioned 36-case v2 adversarial challenge suite quantifying both resilience invariants (72/72) and open inline-paraphrase/narrative recall gaps.
- Engineered an evaluation-only loopback Ollama harness featuring a two-stage neuro-symbolic cascade, deterministic verbatim Unicode span verification (with distinct `persian_arabic_variant_rejections` telemetry), token-level `logprobs` alignment, exact $2^G$ paired cluster randomization, proper calibration scoring (Brier/NLL/ECE) and template-stratified Split Conformal Risk Control; across three zero-cost `qwen2.5:1.5b` ablations on `challenge_v2`, fixed `legacy_anyof_v1` all-null collapse (`0.00%`) → `flat_v2` `llm_only` (`65.00%`, `22` hallucinations blocked) → **`neuro_symbolic_cascade` (`76.67%` recall, `+20 / -0`, `-80%` LLM calls, `-84.8%` input tokens, `85.5%` lower neural NLL via `token_logprob` with `100%` separation of the 2 Arabic errors from all 20 correct prose extractions vs degenerate `1.0` verbalized confidence)** — while exact $2^G$ (`p = 1.0` single-cluster) and Split CRC honestly blocked runtime promotion (`promotion_eligible: false`).
- Ran 135 paired context-encoding trials across 45 authored cases (zero semantic changes, 0.80% fewer cumulative synthetic context bytes) and built hash-bound offline verification protocols for C5 multilingual human review (`not_collected`), C7 supervised validation (`not_started`) and an AST-verified ISO 14971-style safety hazard register (`HAZ-01`–`HAZ-12` → 26 code controls / 40 test methods).

## Resume bullets: AI Software Engineer

- Implemented approved retries, immutable corrected inputs, version-bound authorization, replay safety and unknown-outcome reconciliation in Django/PostgreSQL/Celery, plus strict TypeScript/Zod/SHA-256 browser contracts (`455` six-language UI keys, live desktop/mobile RTL/LTR QA) tested against real Django API responses across support, C2/C3 extraction, FHIR R4 export, hash-chained audit logs and a read-only clinical governance dashboard.
- Built a pinned FHIR R4 (`4.0.1`) synthetic referral export adapter (`ServiceRequest`/`DocumentReference`/`Provenance`, zero external attachment URLs) and hardened its two-phase crash-safe `DISPATCHING` outbox with Kleppmann-style bounded worker leases (`409 CLINICAL_DISPATCH_LEASE_ACTIVE`) and Phase-2 monotone fencing-token CAS (`attempts`), verified via deterministic zombie-worker interleaving, stateful random property tests, PostgreSQL `Barrier(2)` concurrency tests and an LRU-bounded loopback FHIR R4 TCP sandbox (`25`-check drill + `trust_env=False` host-proxy bypass).
- Engineered tamper-evident per-organization SHA-256 hash-chained `ClinicalAuditEvent` logs serialized under deadlock-free `ClinicalOrganization` row locks, enforced by PostgreSQL `BEFORE UPDATE OR DELETE` / SQLite `BEFORE UPDATE` immutability triggers, verified via `manage.py verify_clinical_audit_chain` and independent client-side TypeScript SHA-256 verification (`verifyAuditList`), alongside host-admin token rotation/revocation invalidating in-flight signed download cookies.
- Hardened a Docker production candidate with trusted local TLS, real-worker recovery, scoped access/revocation, fresh-database backup/restore and disabled clinical-route (`404`) enforcement (`46` checks in `deploy/ci_smoke.py`), passing all `391` PostgreSQL tests, `11` Node tests and Docker/production-smoke CI jobs in GitHub Actions.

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

**Why didn't you promote `qwen2.5:1.5b` even after the neuro-symbolic cascade reached 76.67% recall with zero lost fields?**

Moving from `llm_only` (`flat_v2`) to our two-stage `neuro_symbolic_cascade` eliminated all 14 lost fields (`lost: 14 → 0`), cut LLM calls by 80% (`30 → 6`) and input tokens by 84.8%, lifted recall from `60.00%` (baseline) / `65.00%` (`llm_only`) to `76.67%`, and showed real Ollama `token_logprob` reducing neural NLL by 85.5% while cleanly separating all 20 correct prose fields (`>= 0.9286`) from the 2 Arabic errors (`0.8428`, `0.8604`) whereas verbalized confidence collapsed to a constant `1.0`. Even so, exact $2^G$ cluster randomization honestly reported `p = 1.0` because all `+20` gains came from a single template cluster (`narrative-multi-sentence`), and template-stratified Split Conformal Risk Control failed closed at `alpha = 0.05` (`1/19 > 0.05`) and exposed cross-template distribution shift (`0.3333` held-out risk) at `alpha >= 0.10`. Single-template gains and non-exchangeable synthetic suites never justify runtime promotion.

**How do you prove crash-safe and concurrency-safe external FHIR delivery beyond unit mocks?**

`execute_fhir_dispatch` acquires a `SELECT ... FOR UPDATE` row lock in Phase 1, rejects concurrent workers with `409 CLINICAL_DISPATCH_LEASE_ACTIVE` whenever an unexpired lease is held, and commits `state="dispatching"` with a bounded lease (`lease_owner`, `lease_expires_at`) and strictly monotone fencing token (`attempts`) before any network I/O. Network delivery runs outside open DB transactions, and expired leases always reconcile via `GET /Bundle?identifier=...` first instead of blind-POSTing. Phase 2 enforces a strict Compare-And-Swap on `(state == "dispatching", attempts == expected_attempt, lease_owner == owner)` so stale zombie workers waking up after lease expiry are fenced out and audited (`fhir_dispatch_stale_attempt_ignored`). This is verified across deterministic zombie-worker interleavings, stateful random property tests, real PostgreSQL `Barrier(2)` thread races in CI, and live loopback TCP fault injection against `clinical/fhir_sandbox_server.py`.

**Is this production-ready?**

It is a production-oriented project with an operational Docker candidate validated in CI. Hosted traffic, organizational identity integration, alert routing, off-host encrypted backup retention, real-user behavior, qualified clinical/native-language review and certified EHR conformance remain open. Demonstrate the tested boundary instead of promising deployment-proven reliability.

## Evidence to bring to an interview

Open the [architecture](architecture.md), [showcase reference](evidence/showcase-v1/README.md), [case study](case-study.md), [safety case](clinical-safety-case.md), [C6 FHIR R4 & live sandbox](clinical-c6.md), [local open-weight ablation](clinical-local-model-eval.md), [production validation](phase-9-validation.md) and [English script](demo-script.md). Prepare one approved-recovery failure path, one two-phase FHIR crash-recovery trace and the `legacy_anyof_v1` vs `flat_v2` ablation table to explain from code. Keep raw credentials and private feedback off-screen.
