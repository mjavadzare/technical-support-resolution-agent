# Agent handoff: Resolve

Snapshot date: 2026-12-16. This file records the project before the documentation handoff commit; inspect git status and git log for subsequent work. It is sufficient to resume without the previous chat transcript.

## Repository and purpose

- Repository: https://github.com/mjavadzare/technical-support-resolution-agent (MIT License; prepared for public publication)
- Local checkout: C:/Users/acer/Documents/ChatGPT/AAA; PowerShell on Windows. Branch at handoff: `main` (merged fast-forward through `codex/modularize-eval-and-operations`).
- Latest verified implementation commits: **codex/modularize-eval-and-operations** (split monolithic `clinical/operations.py` into `clinical/audit_chain.py`, `clinical/access_lifecycle.py` and `clinical/fhir_dispatch.py`, and split `clinical/evaluation/local_model_eval.py` into `local_model_transport.py`, `local_model_verifier.py` and `local_model_benchmark.py`, preserving 100% backward-compatible facades/patch targets and updating `safety-hazard-log-v1.json` to 29 verified code controls); **ff4c931**, **65902dd** (configurable DRF API rate throttling with shared Redis cache in production + `ThrottledAPIViewMixin` enforcing `429 RATE_LIMITED` + `Retry-After` before permission denial and on invalid-token brute-force probes + `API_NUM_PROXIES` anti-XFF-spoofing protection + `X-Content-Type-Options: nosniff`/`Referrer-Policy: no-referrer` API header parity + `RequestBoundaryMiddleware`/`SafeJSONFormatter` parity in `clinical_browser_settings.py` + Ruff Bandit `S` SAST rules enabled across all Python files + `npm audit`/`pip-audit` DevSecOps CI job); **fe41fda**, **a782554** (label-scoped disjoint spans eliminating 5/5 `omitted-field` role-swap criticals on `c4_v1` + opt-in Stage-1.5 obsolescence gate negative-result ablation archived in `docs/evidence/clinical-local-eval-v1/`); **be62845** (archived clean-commit live `qwen2.5:1.5b` cascade benchmark across all 132 cases); **1f8b705** (symmetric Unicode `Cf` invisible-control stripping + full casefold + horizontal-space normalization in `clinical/source_context.py` and `frontend/src/source-context.ts`, fail-closed `persian_arabic_variant_rejections` diagnostic telemetry in `local_model_eval.py`, and bounded `OrderedDict` LRU bundle cap + `deque(maxlen=...)` request log on `clinical/fhir_sandbox_server.py`); **ee348b6** (per-organization SHA-256 hash chain `sequence`/`prev_event_sha256`/`event_sha256` on `ClinicalAuditEvent`, migration `0007` with DB immutability triggers, `manage.py verify_clinical_audit_chain`, client-side TypeScript SHA-256 verification in `verifyAuditList`); **22c172d** (bounded worker lease `lease_owner`/`lease_expires_at` + `409 CLINICAL_DISPATCH_LEASE_ACTIVE` + Phase-2 monotone fencing-token CAS on `FhirExportDispatch`, migration `0006`); **78dd15b**, **a831d7c** (two-stage neuro-symbolic cascade, real Ollama UTF-8 token-level `logprobs`, exact $2^G$ paired cluster randomization, proper calibration scoring Brier/NLL/ECE, template-stratified Split Conformal Risk Control, plus live zero-cost `qwen2.5:1.5b` cascade benchmark); **b4adfa9**, **a613b0e** (`README.md`, `docs/hiring-kit.md`, MIT `LICENSE`); **8511a85**, **2ac1805** (`flat_v2` ablation); **3aa38ef**, **580af04**, **21af52f**, **bb08091** (Phase F4 Governance & Safety Case dashboard); **a23f32b**, **d29f9e8**, **3fa5a75**, **4388491** (loopback FHIR R4 sandbox server + live TCP/HTTP reconciliation); **f2a7017**, **44e0b82**, **1e17966**, **39939cf** (LF banner fix + evaluation-only loopback Ollama harness). Earlier `main` implementation commit: **35399603f7100f9a49a50bde905ac02c0b7b6eb4**.
- [Latest confirmed full CI run on `1f8b705`](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49740516423): `postgres-tests` (all 391 Python tests including 17 PostgreSQL row-lock/concurrency/trigger tests + 11 Node tests + all C1–C7/safety/mock-eval gates), `compose-smoke` and `production-smoke` (46 checks) all completed with `success`. Local SQLite runs on Windows still skip the 17 PostgreSQL-only checks and do not run Docker/Compose locally.
- Maintainer wants hiring evidence for Applied AI Engineer / AI Software Engineer, incremental commits/pushes, practical TypeScript and no forced frameworks. Communicate in Persian.
- No paid model API calls or hosting. Only the maintainer is available for a personal pilot; no qualified clinician/native-language review has been supplied.

Git is the source of truth. On the same computer, open this checkout in the next coding tool. On another computer, clone the repository normally and install dependencies from the pinned files. No project secrets or local databases are stored in Git.

## Read in this order

1. [GEMINI.md](../GEMINI.md) and [README](../README.md).
2. [Clinical direction and C1–C7 exits](clinical-direction.md).
3. [Current source-context implementation](clinical-source-context.md) and [validation](clinical-source-context-validation.md).
4. [C4 corpus/rubric/protocol](clinical-c4.md), [C5 multilingual review protocol](clinical-c5.md), [C6 FHIR R4 & ops](clinical-c6.md), [C7 supervised validation protocol](clinical-c7.md), [safety case & hazard traceability](clinical-safety-case.md) and [local open-weight eval protocol](clinical-local-model-eval.md); read dataset structure, not every archived result initially.
5. [Architecture](architecture.md), [C2 local workspace](clinical-c2.md), [job-skill mapping](job-skills-mapping.md), [TU/e mapping](clinical-data-infrastructure.md) as needed.

The root GEMINI.md is a Gemini CLI context entry point, per [official documentation](https://geminicli.com/docs/cli/gemini-md/). Other Gemini hosts may require manually attaching/reading these files. This package does not assume a particular Neon host, subscription, model identifier or integration.

The maintainer currently has web-chat access. Use the [web-chat export and patch workflow](gemini-webchat.md) and its separate Persian prompt for that environment. The exporter creates a committed partial snapshot with file hashes, excluding local runtime files and support holdout inputs/reports; it performs no upload. Web chat must not assume local execution or Git write access. Application status and implementation measurements below are unchanged by this handoff tooling.

## What already exists

Support: Django/DRF token authentication, organization scoping, Celery/PostgreSQL/Redis, bounded evidence tools, human-approved recovery, durable dispatch, retries/reconciliation, immutable corrected inputs and independent report verification. Docker uses a non-root runtime, with TLS/recovery/backup-restore checks. Strict TypeScript/Zod/esbuild bundles are committed.

Clinical: separate organizations/roles, synthetic administrative referral packets, exact document hashes and Unicode code-point spans for patient_id/referrer/receiving_service/authored_on. Corrections create immutable successors and restart both reviews. Export requires separate coordinator and clinician-role approvals. No agent can approve or send a packet. The local browser profile is separate from the support application database.

C3: bounded packet-local retrieval (12 chunks / 12,000 UTF-8 bytes), a literal-label baseline and an injected OpenAI Responses adapter tested through mocks. HTTP always uses the zero-model baseline. There is no runtime provider selection. Model output never writes a packet or records a review.

C4: independent provisional authored corpus, 96 cases / 16 template clusters / six languages, split 48 dev + 48 validation with translations kept together. Both splits were visible during development. No clinical holdout exists; the separate support holdout is untouched. Gold and translations have no qualified human review.

Latest follow-up (C4 source-context): deny-only six-language example/obsolete/quote heading checks exclude an entire document before retrieval. A missing marker does not establish relevance or authority. New extraction envelopes are v2 with per-document decisions and rule/code fingerprints. The browser independently checks decisions and shows exclusion reasons/original text. Legacy v1 runs replay unchanged, are inspectable but cannot be staged; a subsequent explicit click can request a new run. Safe v2 retries retain their UUID.

Latest milestone (C5 multilingual review protocol): offline hash-bound per-language review package generator and fail-closed annotation verifier (`clinical/evaluation/language_review.py`). Binds the frozen C4 v1 corpus (16 cases/language with verified literal Unicode code-point excerpts), `clinical/source-context-v1.json` and the 434-key six-language UI catalog (`messages.json` + `ar.json`). Rejects stale hashes, automated/AI roles, PII-like slots, cross-language case leakage, duplicate slots, empty submissions and missing RTL/span checks for `fa`/`ar`. Separates author self-reviews from independent reviewers, computes exact inter-reviewer agreement only on overlapping independent cases, and keeps `qualifications_independently_verified`, `c5_human_review_complete` and `promotion_eligible` strictly `false`.

Latest milestone (C6 FHIR R4 & operational controls): pinned FHIR R4 (`4.0.1`) synthetic referral bundle adapter (`clinical/fhir_r4.py`), strict Draft 2020-12 profile schema (`clinical/contracts/fhir-r4-referral-bundle-v1.schema.json`), scoped clinician-only export route (`POST /api/clinical/v1/packets/<uuid:packet_id>/export/fhir-r4/`), durable two-phase persisted FHIR export dispatch & reconciliation (`FhirExportDispatch` + `clinical/operations.py`), loopback-only local FHIR R4 sandbox HTTP server & live TCP/HTTP fault-injection drill (`clinical/fhir_sandbox_server.py` + `test_fhir_sandbox_live.py` + optional loopback HAPI FHIR Docker profile `deploy/docker-compose.fhir-sandbox.yml`), host-admin clinical access lifecycle (`manage.py clinical_access create|rotate|revoke` — rotating tokens invalidates both old API tokens and in-flight export download cookies while preserving immutable history), append-only redacted audit events (`ClinicalAuditEvent`, `GET /api/clinical/v1/audit/`) and an isolated operational drill (`manage.py clinical_c6_drill`, 27 checks). Clinical routes stay `404` when `CLINICAL_SANDBOX_ENABLED` is `False`.

Latest milestone (C7 supervised validation protocol): offline pre-registered five-task synthetic study contract, consent/governance checklist and fail-closed observed-session verifier (`clinical/evaluation/supervised_study.py`). Binds C4 corpus/rubric, source-context rules and FHIR R4 schema hashes into `protocol_sha256`; enforces explicit consent, human coordinator/clinician role, pseudonymous slots, rehearsal separation and immediate `safety_stop_triggered` on any `unsafe_bypass_observed`. Study status remains honestly `not_started` (`0` observed sessions, `real_patient_use_authorized: false`, `promotion_eligible: false`).

Latest milestones (Safety Case, Clinical UI Phases F3+F4 & Local Open-Weight Eval Harness): added an executable AST-verified ISO 14971-style hazard register (`clinical/contracts/safety-hazard-log-v1.json`, `clinical/evaluation/safety_traceability.py`, `docs/clinical-safety-case.md`) linking `HAZ-01`–`HAZ-12` to 26 code controls and 36 test methods without any regulatory certification claim; wired clinician-only FHIR R4 bundle preparation/preview/download plus organization-scoped audit log viewing (Phase F3) and a toggleable read-only Evaluation, Governance & Safety Case dashboard (`GET /api/clinical/v1/governance/`, `clinical/governance.py`, Phase F4) into `/clinical/` with strict client-side Zod/SHA-256 verification (`frontend/src/clinical-contracts.ts`, `frontend/src/clinical.ts`, 455 six-language UI keys, 26 C6 + 9 governance real Django-to-TS contract checks); fixed cross-platform CRLF/LF banner determinism in `frontend/build.mjs`; and added an evaluation-only loopback Ollama harness (`clinical/evaluation/local_model_eval.py`, `docs/clinical-local-model-eval.md`) with JSON-schema constrained decoding, deterministic verbatim Unicode span resolution, 1,000-resample template-cluster bootstrap comparator and risk-coverage curve. The HTTP/browser clinical runtime remains 100% zero-model (`LiteralLabelProvider`).

## Current measurements and remaining limits

- 400 Python tests (including DRF per-user/anonymous/brute-force rate throttling, anti-XFF-spoofing `NUM_PROXIES` checks, API security headers & production Redis-cache/throttle fail-closed configuration tests, C5, C6 FHIR R4, C6 crash-injection/bounded-lease/fencing-token-CAS/stateful-interleaving/audit-hash-chain-triggers/lifecycle/drill, C6 live loopback TCP/HTTP FHIR sandbox integration & LRU memory-cap tests, C7 study protocol, C4 v2 challenge, Unicode `Cf` anti-bypass tests, ISO 14971 safety traceability, evaluation-only local open-weight model harness across `neuro_symbolic_cascade`/`llm_only`, label-scoped disjoint spans, Stage-1.5 obsolescence gate & `flat_v2`/`legacy_anyof_v1`, exact $2^G$ cluster permutation / calibration / Split CRC unit tests, and clinical browser/TS contract + governance dashboard tests); local SQLite skips 17 PostgreSQL-only checks. CI covers PostgreSQL.
- Live browser visual QA on `http://127.0.0.1:8002` (`support_agent.clinical_browser_settings`, inspection-only, commits `a0facc1` and `580af04`): verified Phases F1–F4 across `fa` (RTL), `en` (LTR), `ar` (RTL) and `ja` (LTR) on desktop (`1440x900`) and mobile (`390x844`) with 0 console/page errors, 0 failed HTTP requests, 0 horizontal overflow, clean RTL pill/details alignment inside `#governance-panel` (filtering `HAZ-05` + live i18n switching + `#load-audit`), and consistent `<mark>` citation highlighting. Local dev server was stopped and temporary staged QA credentials were removed after verification.
- 11 Node tests; strict typecheck/bundle comparison (`npm run build` + `npm run check:build` + `npm test`, LF-deterministic across Windows/Linux); `npm audit --audit-level=high` reports 0 vulnerabilities across 49 dependencies. `ruff check .` (including Bandit `S` SAST rules) and `ruff format --check .` pass across all 300 Python files. `manage.py check` and `makemigrations --check --dry-run` pass (`clinical/migrations/0007_clinicalauditevent_hash_chain_and_triggers.py`). Real API-to-TS checks: 78 extraction envelopes + 16 exclusion/Unicode-Cf/forgery cases + 60 C2 cases + 29 C6 FHIR/Audit-chain cases + 9 governance/safety cases. `pip-audit` runs in the GitHub Actions `security-checks` job (not installed in local `.venv`).
- 46 production-container checks defined in `deploy/ci_smoke.py` (43 verified on prior `main` + 3 new `404` checks for C6/governance clinical routes; local Docker/Compose/production-smoke not rerun in this session).
- C1 demo: 18 authored cases / 203 checks. C3 demo: six languages / 92 checks.
- On the unchanged visible C4 v1 corpus (re-verified on clean commit `21af52f`): critical cases 18 -> 0; unsupported assertions 48 -> 0; attribution errors 54 -> 0; previously correct supported fields lost: 0; `engineering_non_regression: true`.
- Supported proposals remain 186/258 known fields (72.09% recall). Precision among retained proposals is 186/186; required-field safe abstention is 126/126. Retrieval coverage falls 240/258 -> 216/258 (93.02% -> 83.72%). This tradeoff is intentional and reported, not hidden.
- Separately-versioned C4 v2 adversarial challenge (re-verified on clean commit `21af52f`): 36 cases / 6 templates x 6 languages; resilience invariants pass 18/18 (72/72 supported fields, 0 critical; authored with knowledge of `source-context-v1.json` as non-over-exclusion checks), while open baseline gaps honestly surface 6 critical cases (inline paraphrase) and 0.00% recall across prose & mixed-quote cases.
- C5 multilingual parity (re-verified on clean commit `21af52f`): English/Persian/Dutch/German/Japanese/Arabic UI catalog has 455 keys with exact placeholder parity, RTL configured for `fa`/`ar`, and 0 C4 local-baseline critical cases across all 6 languages; human language review status is honestly `not_collected` for all 6 languages. Human language quality remains unvalidated.
- C6 offline & live loopback FHIR R4 checks (re-verified on clean commit `21af52f`): all 6 languages verified with deterministic SHA-256 bundle digests, zero remote attachment URLs, 25/25 real loopback TCP/HTTP sandbox drill checks (`stored_bundle_count: 6`, post-commit TCP drop / post-commit HTTP 503 / pre-commit HTTP 500 / 401 / 422 / UTF-8 round-trip, using `trust_env=False` so host proxies never intercept loopback Bearer traffic), 27/27 isolated operational drill checks plus two-phase crash-injection tests over both mocked transport and live loopback TCP, `external_network_calls: 0`, `model_calls: 0`, `clinical_validity: "not_assessed"`. Docker is not installed on this Windows host, so `deploy/docker-compose.fhir-sandbox.yml` (HAPI FHIR R4) was not executed locally.
- C7 supervised validation protocol (re-verified on clean commit `21af52f`): 5 pre-registered synthetic tasks bound by `protocol_sha256`, `study_status: "not_started"`, `observed_sessions: 0`, `real_patient_use_authorized: false`, `promotion_eligible: false`.
- Safety hazard traceability (verified via `safety_traceability --check`): 12 hazards (`HAZ-01`–`HAZ-12`), 29 verified code controls, 40 verified test methods, `partial_known_gap_hazards: ["HAZ-05"]`, `clinical_certification_claimed: false`.
- Local open-weight eval harness (`local_model_eval.py` + `statistical_rigor.py`): CI mocked verification passes across `--architecture neuro_symbolic_cascade | llm_only` and `--schema-mode flat_v2 | legacy_anyof_v1`. Verbatim clean-commit CPU reports on `qwen2.5:1.5b` ($0 API spend, commits `bb08091`, `2ac1805`, `7aec092`) are archived in `docs/evidence/clinical-local-eval-v1/`:
  - `llm_only` + `legacy_anyof_v1` (`bb08091`, 108 calls across 132 cases): 100% all-null GBNF grammar collapse (`0/186` on `v1`, `0/72` on `challenge_v2`).
  - `llm_only` + `flat_v2` (`2ac1805`, 30 calls on `challenge_v2`): cut input tokens 50.7% (`20,902 -> 10,295`), raised recall `0.00% -> 65.00%`, caught `22` live hallucinations — failed promotion (`critical: 6 -> 9`, `-13` BiDi spans lost, degenerate verbalized confidence `1.0`).
  - `neuro_symbolic_cascade` + disjoint spans (`a782554`, **24 calls on `c4_v1`**): scoping labelled lines to their matched field & enforcing cross-field span disjointness eliminated all `5/5` `omitted-field` role-swap criticals (`critical: 6 -> 1`, `-83.3%`), raising `c4_v1` safe abstention to **`100.00%` (`126/126`)**, precision to **`99.07%` (`214/216`)**, recall to **`82.95%` (`+28 / -0`)**, neural `token_logprob` NLL `-78.9%`, and Split CRC calibration bound to the theoretical minimum `0.0204` (`heldout_eval_risk = 0.0104 <= 0.05`).
  - `neuro_symbolic_cascade` + `--semantic-obsolescence-gate` (`a782554`, 60 calls across 132 cases): honest negative result — `qwen2.5:1.5b` suffered 100% positive-class mode collapse (`30/30` predicted `obsolete_or_disregard` at `0.993–0.999` logprob), clearing `6/6` `HAZ-05` criticals ONLY by falsely withholding `17` valid documents (`-68` lost fields; verbatim-quote verifier rejected `7` ungrounded flags). Gate stays off by default; HTTP runtime stays zero-model (`runtime_provider_changed: false`, `promotion_eligible: false`).
- Clinical promotion stays false. No live model quality, patient benefit, observed clinical workflow time, external-user validation, regulatory certification or hosted production operation is established.

Evidence: [original C4](evidence/clinical-c4-v1/README.md), [context follow-up](evidence/clinical-context-v1/README.md). The follow-up's clean measured source is 0d9e91b93b2e9859de47bd67fc2df954962e04c5; browser checks belong to e66fe7b4c71c938bf92d42f3e9a301b3e66c3707. The final implementation adds the legacy request-ID fix. Keep these source identities distinct; do not relabel historical evidence as a new execution.

## Code map and compatibility constraints

| Area | Entry points |
| --- | --- |
| Extraction/filter | clinical/extraction.py; clinical/source_context.py; clinical/source-context-v1.json |
| Provider and immutable runs | clinical/extraction_provider.py; clinical/extraction_service.py; clinical/models.py |
| Independent evaluation, C5, C7, safety & local eval | clinical/evaluation/dataset.py; grader.py; comparison.py; runner.py; challenge_v2.py; language_review.py; supervised_study.py; safety_traceability.py; local_model_eval.py (facade + CLI); local_model_transport.py; local_model_verifier.py; local_model_benchmark.py; statistical_rigor.py; __main__.py |
| C6 FHIR R4 & operational controls | clinical/fhir_r4.py; clinical/fhir_sandbox_server.py; clinical/operations.py (facade); clinical/audit_chain.py; clinical/access_lifecycle.py; clinical/fhir_dispatch.py; clinical/contracts/fhir-r4-referral-bundle-v1.schema.json; deploy/docker-compose.fhir-sandbox.yml; clinical/management/commands/clinical_access.py; clinical_c6_drill.py |
| Browser contracts/workflow | clinical/governance.py; frontend/src/clinical-contracts.ts; clinical.ts; source-context.ts |
| Locales | support/locales/messages.json (fa/nl/de/ja arrays); support/locales/ar.json |
| CI/build | .github/workflows/ci.yml; Dockerfile; frontend/build.mjs |

Legacy approval fingerprints bind **clinical/contracts/packet-v1.schema.json, clinical/policy.py, clinical/pipeline.py and clinical/evidence.py**. Do not edit them casually. Packet v2 and clinical/ingestion.py preserve v1 assessment hashes. New extraction v2 is an extraction envelope, separate from packet schema versions. Source citations use Python/Unicode code points, not UTF-16 indices or UTF-8 byte offsets. Browser validation independently hashes canonical JSON.

Do not change frozen clinical/evaluation/data/v1 cases/rubric to make a candidate pass; add separately versioned, honestly labelled material when needed. Preserve docs/evidence and evaluation/reports. Do not run the support holdout as a routine check. Do not synthesize real reviewer qualifications, participant feedback or approvals.

## Verification from the repository root

Python 3.13 and Node 24–26. Reuse the existing .venv and node_modules on this computer; on a fresh checkout create a virtual environment, install requirements.txt and run npm ci --ignore-scripts --no-audit --no-fund. On this Windows host use C:/Program Files/nodejs/npm.cmd if PowerShell blocks npm.ps1. Commands below assume npm resolves normally:

~~~powershell
npm run check:build
npm test
.venv/Scripts/ruff.exe check .
.venv/Scripts/ruff.exe format --check .
.venv/Scripts/python.exe -X utf8 manage.py test --verbosity 1
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation --plan
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation --output artifacts/handoff-eval-NEW --reference docs/evidence/clinical-c4-v1/report.json --fail-on-critical --fail-on-regression
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.challenge_v2 --plan
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.challenge_v2 --output artifacts/handoff-v2-NEW --fail-on-resilience-regression
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.language_review --plan
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.language_review --output artifacts/handoff-c5-NEW
.venv/Scripts/python.exe -X utf8 -m clinical.fhir_r4 --check
.venv/Scripts/python.exe -X utf8 -m clinical.fhir_sandbox_server --drill
.venv/Scripts/python.exe -X utf8 manage.py clinical_c6_drill --settings=support_agent.clinical_demo_settings --output artifacts/handoff-c6-NEW
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.supervised_study --plan
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.supervised_study --output artifacts/handoff-c7-NEW
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.safety_traceability --check
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --plan --model qwen2.5:1.5b
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.local_model_eval --check-mock
~~~

Use a new output directory for every report. A clean commit is required; --allow-dirty is explicitly labelled development only. The evaluator loads no .env or Django/application database and blocks networking. Exit 1 means observed critical/regression failures; exit 2 means invalid input/reference/source/output context. All-abstention candidates fail the paired supported-field gate. Clinical promotion remains false even when engineering gates pass.

After frontend edits run npm run build and commit the generated bundle; npm run check:build only verifies it. In Docker, the frontend stage must copy clinical/source-context-v1.json before building. This omission caused a real failed CI build that was corrected. Do not hide CI failures by weakening typechecking.

Optional disposable demos (fresh directories):

~~~powershell
.venv/Scripts/python.exe -X utf8 manage.py clinical_demo --settings=support_agent.clinical_demo_settings --output artifacts/handoff-c1-NEW --language fa
.venv/Scripts/python.exe -X utf8 manage.py clinical_extract_demo --settings=support_agent.clinical_demo_settings --output artifacts/handoff-c3-NEW --language fa
~~~

For browser setup follow clinical-c2.md. Seed with support_agent.clinical_browser_settings and serve only 127.0.0.1:8002. The seed creates new local synthetic credentials in ignored artifacts/clinical-browser-credentials.json; never put them in chat or Git. Port 8002 may already be running. Verify the exact workspace/profile command before stopping a process. Restart after Python/catalog changes, reload after bundle changes. Port 8001 belongs to the earlier support workspace; do not reuse its personal pilot data for automated QA.

## What transfers and what is intentionally local

Git carries source, pinned dependencies, fixtures, reports and history. It excludes .env, local databases, browser credentials, node_modules, .venv and runtime artifacts. Recreate those from documented profiles on another machine. No secret, personal-pilot feedback, local token or real patient record is ever committed or included in a handoff. Do not run two coding agents writing the same checkout concurrently.

## Next work

All offline, zero-spend software engineering milestones across C1–C7, the separately-versioned v2 adversarial challenge diagnostics, production-smoke route hardening and the refreshed hiring kit are complete, verified and wired into CI. Remaining open items require external human, clinical, linguistic, security or live-infrastructure participation (never fabricate or mark them complete in software):

1. **Verify GitHub Actions CI run on `main`** (PostgreSQL tests, Compose smoke, 46 production-container checks, C1/C3/C4/v2-challenge/C5/C6/live-loopback-FHIR/C7/safety/local-eval artifacts).
2. **Optional additional local open-weight runs:** run `qwen2.5:1.5b --schema-mode flat_v2 --suite v1` (~22 min on CPU) or compare a larger local open-weight model (e.g. `qwen2.5:3b` / `llama3.2:3b`) under the identical harness to test whether BiDi/paraphrase errors and confidence calibration improve.
3. **Human & governance gates:** C4 qualified annotation review, C5 native-language review across all six languages, C7 observed study with consenting qualified reviewers in a defined setting, and privacy/security/clinical governance approvals.
4. **Optional future extensions (when prioritized or funded):**
   - Run `deploy/docker-compose.fhir-sandbox.yml` (HAPI FHIR R4) + `python -m clinical.fhir_sandbox_server --check-target http://127.0.0.1:8088/fhir` on a host with Docker installed.

Choose one small deliverable from the roadmap and implement it with meaningful tests; do not mark human gates complete because the software exists. FHIR live-server conformance, OCR, multimodal processing or additional agents require their own justified scope and tests.

At session end update this handoff with the new commit, actual checks, remaining gaps and a small next task. Commit incrementally and push verified work as requested. Avoid dumping all reports/chat history into model context; read this file first and retrieve only relevant modules.
