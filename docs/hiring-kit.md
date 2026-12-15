# Hiring and interview kit

Use these as project descriptions, not employment history. The owner should adapt them to their actual contribution and review the [evidence ledger](case-study.md) before adding a metric. Repository access is currently private; link only to destinations a reviewer can access. Do not claim a recorded/public demo until one exists.

## Project card

**Resolve — evidence-grounded support automation & bounded clinical referral workflow**

Built a bounded agent integration, durable CSV-report recovery workflow and a separate synthetic six-language clinical referral sandbox (C1–C7 engineering scope) with strict TypeScript/Zod API boundaries, scoped tools, dual-role human review, immutable history, offline evaluation harnesses, pinned FHIR R4 export/reconciliation and operational Docker/CI checks. Includes reproducible zero-model demos and drills.

**Stack:** Python 3.13, Django/DRF, PostgreSQL, Celery, Redis, strict TypeScript/Zod/esbuild, JSON Schema Draft 2020-12, mocked OpenAI Responses & FHIR R4 (`4.0.1`) adapters, Gunicorn, WhiteNoise, Caddy, Docker Compose and GitHub Actions. No paid model experiment or clinical readiness is claimed. See [why the loop is framework-independent](adr/0002-bounded-investigator.md).

## Resume bullets: Applied AI Engineer

- Built a bounded support-investigation agent and a separate synthetic clinical referral extraction/review workflow across six languages (`en`/`fa`/`nl`/`de`/`ja`/`ar`, including Persian/Arabic RTL and Unicode code-point citation offsets), keeping agent proposals strictly isolated from human approval and export authority.
- Designed independent offline evaluation harnesses and paired regression gates: support rules baseline (45/45 on dev/validation, separate unused holdout), clinical C4 source-context follow-up resolving 18/96 observed critical cases with zero lost supported fields (explicitly reporting retrieval coverage falling 93.02% → 83.72%), and a separately-versioned 36-case v2 adversarial challenge suite quantifying both resilience invariants (72/72) and open inline-paraphrase/narrative recall gaps.
- Ran 135 paired context-encoding trials across 45 authored cases (zero semantic changes, 0.80% fewer cumulative synthetic context bytes) and built hash-bound offline verification protocols for C5 multilingual human review (`not_collected`) and C7 supervised validation (`not_started`) with explicit safety-stop and governance gates.

## Resume bullets: AI Software Engineer

- Implemented approved retries, immutable corrected inputs, version-bound authorization, replay safety and unknown-outcome reconciliation in Django/PostgreSQL/Celery, plus strict TypeScript/Zod browser contracts tested against real Django API responses.
- Built a pinned FHIR R4 (`4.0.1`) synthetic referral export adapter (`ServiceRequest`/`DocumentReference`/`Provenance`) enforcing zero external attachment URL fetches, durable persisted export dispatch/reconciliation without duplicate POSTs, host-admin token create/rotate/revoke lifecycle (invalidating in-flight signed download cookies) and append-only redacted audit trails.
- Hardened a Docker production candidate with trusted local TLS, real-worker recovery, scoped access/revocation, fresh-database backup/restore and disabled clinical-route (`404`) enforcement, alongside one-command isolated zero-model showcase and operational drills.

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

**Is this production-ready?**

It is a production-oriented project with an operational Docker candidate validated in CI. Hosted traffic, organizational identity integration, alert routing, off-host encrypted backup retention, real-user behavior and model quality remain open. Demonstrate the tested boundary instead of promising deployment-proven reliability.

## Evidence to bring to an interview

Open the [architecture](architecture.md), [showcase reference](evidence/showcase-v1/README.md), [case study](case-study.md), [production validation](phase-9-validation.md) and [English script](demo-script.md). Prepare one approved-recovery failure path and one stale-input race to explain from code. Keep raw credentials and private feedback off-screen. A public repository/license decision and recording remain separate publication work.
