# Multilingual validation record

Date: 2026-12-14. Languages: English, Persian, Dutch, German and Japanese. Scope: application behavior and language configuration with authored inputs, scripted providers and mocked SDK transport. No paid model calls, hosting purchase or external message delivery.

## Source and CI evidence

Runtime source: [`d75bec2abb67aa607ac5c68e21930bc68d764b88`](https://github.com/mjavadzare/technical-support-resolution-agent/commit/d75bec2abb67aa607ac5c68e21930bc68d764b88). [CI run 49283369517](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49283369517) passed all three jobs:

| Check | Observed result |
| --- | --- |
| PostgreSQL suite | 240 tests passed, including concurrency checks; Ruff, migration drift, isolated showcase and offline evaluation passed |
| JavaScript | Syntax checks and 2 Node tests passed; exact large decimal formatting and language-switch formatting tested across all five locales |
| Development Docker Compose | Real Celery worker processed all five native CSV profiles; all reports independently verified; approved retry/replay and offline evaluation passed |
| Production Docker Compose | 39 checks passed, including all five profiles through the worker, localized shells/samples over trusted TLS, request/auth boundaries, scheduled reconciliation and guarded backup/restore |
| Model access | Zero model requests in language smoke; production acceptance confirmed zero persisted model calls |

The historical [showcase-v1 artifacts](evidence/showcase-v1/README.md) retain their original 222-test/33-check English reference and source hashes. They were not overwritten or relabeled as multilingual model evidence.

## Local checks

Windows/Python 3.13.9: 240 tests passed with 10 PostgreSQL-only skips. The dedicated multilingual module contains 18 tests; its cases cover every supported language. Ruff lint/format, Django checks, migration-drift check, and the two Node tests passed. Both existing local application/evaluation databases received migrations `0011` and `0012` without replacing the databases.

Coverage includes native headers/decimal notation, Unicode identifiers/categories, invalid format rejection, alias collisions, original-byte hash preservation, localized API/CSV errors with stable codes, report export authentication and spreadsheet formula neutralization, exact canonical JSON, Unicode search, native runbook preference/English fallback, frozen per-run language and instructions, mocked Responses requests, replacement-profile idempotency, and localized server replies after approved retry.

## Automated browser acceptance

Browser runtime source: `0b85a44f` (the workspace implementation included in the later CI source above). A fresh Persian `automated_acceptance` session was used, separate from the maintainer's real self-test. The automated fixture performed:

1. Persian login and RTL workspace, translated labels, localized states, Persian dates/digits and zero-model status.
2. Evidence collection and a mixed Persian/Japanese/German review draft.
3. Native file selection, then switches through German, Dutch, Japanese, English and back to Persian. The draft and Persian CSV profile remained intact.
4. Submission of that selected Persian file after switching languages. The resulting new job independently verified three rows and canonical total `30.00`; the UI displayed `۳۰٫۰۰`.
5. A saved Persian operator review, then verified-report display in Japanese (`30.00`) and German (`30,00`) while the authored Persian review remained unchanged.
6. Japanese feedback text stored in the explicitly automated fixture, marked as automated test text rather than a real participant opinion.

A read-only database follow-up confirmed verified totals/row count, preserved previous input hash, Persian ticket/job profile, stored Unicode feedback and zero model-call records. The maintainer's real self-test still had zero replacement uploads and no submitted feedback. The fixture rating is synthetic and supplies no usability score or participant evidence.

The browser file-chooser tool incurred a long automation delay before returning. This is not application latency or a performance measurement. Completion was confirmed by the actual upload, durable report proof and database checks, rather than by the chooser action alone. Visual inspection of the resulting Persian report showed the RTL layout and exact localized total.

## Remaining quality gates

Live model output quality and task accuracy in these languages are unmeasured. Mocked and scripted runs validate instruction delivery, budgeting, persistence and policy enforcement, not the model's linguistic performance. Native-speaker terminology/translation review, representative language-specific live evaluations and mixed-language adversarial cases remain pending. Existing English benchmark results, the untouched holdout, real participant feedback and hosted operation retain their previous scope and status.
