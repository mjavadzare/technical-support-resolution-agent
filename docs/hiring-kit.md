# Hiring and interview kit

Use these as project descriptions, not employment history. The owner should adapt them to their actual contribution and review the [evidence ledger](case-study.md) before adding a metric. Repository access is currently private; link only to destinations a reviewer can access. Do not claim a recorded/public demo until one exists.

## Project card

**Resolve — evidence-grounded support automation**

Built a bounded agent integration and a durable CSV-report recovery workflow with scoped tools, operator approval, immutable input history and independent verification. Includes an English operator UI, deterministic evaluation, operational Docker/CI checks and a no-model reproducible reviewer demo.

**Stack:** Python, Django/DRF, PostgreSQL, Celery, Redis, an OpenAI Responses adapter, Gunicorn, WhiteNoise, Caddy, Docker Compose and GitHub Actions. The agent adapter is implemented; no paid model experiment is claimed. See [why the loop is framework-independent](adr/0002-bounded-investigator.md).

## Resume bullets: Applied AI Engineer

- Built a bounded support-investigation agent with typed tools, evidence-linked decisions, policy-checked proposals and persisted model-call/context telemetry; separated model recommendations from application approval and verification.
- Developed an independent evaluation harness and rules baseline scoring 45/45 on authored development/validation cases; preserved a separate unused holdout and explicit live-model evaluation gates.
- Ran 135 paired context-encoding trials across 45 authored cases: zero semantic changes and 0.80% fewer cumulative synthetic context bytes, with token/cost benefits left unclaimed pending live measurements.

## Resume bullets: AI Software Engineer

- Implemented approved retries and corrected-input workflows in Django/PostgreSQL/Celery, with durable dispatch intent, immutable inputs, version-bound authorization, replay safety and unknown-outcome reconciliation.
- Built an English operator workspace for evidence review, separate approval/execution, verified reports, corrected-file history and append-only operator feedback.
- Validated a Docker operational candidate through 33 acceptance checks covering trusted local TLS, real-worker recovery, scoped access/revocation and actual fresh-database backup/restore; added a disposable one-command reviewer demo.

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
