# C5: multilingual quality review protocol

Status: the offline reviewer-ready workflow and fail-closed verification protocol are implemented for English (`en`), Persian (`fa`), Dutch (`nl`), German (`de`), Japanese (`ja`) and Arabic (`ar`). **Human native-language and qualified clinical review remain uncollected (`not_collected`) for all six languages.** Software translation coverage and zero observed C4 local-baseline critical cases are technical parity checks only; they do not establish native terminology quality, medical accuracy or clinical promotion eligibility.

## Scope and three bound multilingual surfaces

C5 separates software multilingual parity from human language review across three hash-bound surfaces:

1. **C4 synthetic administrative corpus** ([manifest](../clinical/evaluation/data/v1/manifest.json)): 16 scenario templates per language (8 `dev`, 8 `validation`), preserving original Unicode text and code-point citation offsets. Each language package includes literal code-point excerpts verified directly against the source documents.
2. **Source-context exclusion rules** ([clinical/source-context-v1.json](../clinical/source-context-v1.json)): six-language example/template headings, non-current/obsolete markers, wrappers and quotation prefixes.
3. **UI translation catalog** ([messages.json](../support/locales/messages.json) and [ar.json](../support/locales/ar.json)): 440 UI keys across all six languages, checked programmatically for key parity, `{placeholder}` parity and RTL configuration (`fa`, `ar`).

Changing any corpus case, rubric rule, source-context rule or language catalog changes the package fingerprint and invalidates stale review files fail-closed. C4 v1 frozen gold is never modified by review ingestion.

## Offline package generation and verification

From a clean committed checkout with installed dependencies (zero model calls, zero network calls, no `.env` or application database):

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.language_review --plan
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.language_review --output artifacts/clinical-c5-NEW
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.language_review --output artifacts/clinical-c5-gate-NEW --fail-on-incomplete-reviews
~~~

- `--plan` prints the six-language scope, UI catalog key count, fingerprints and honest `not_collected` status without writing files.
- `--output <fresh_dir>` writes `report.json`, `report.md` and one folder per selected language (`<lang>/package.json`, `<lang>/ui-catalog.json`, `<lang>/review-template.json`, `<lang>/worksheet.md`). Existing output directories are never overwritten (exit `2`).
- `--allow-dirty` explicitly labels a development run; clean commits are required by default.
- `--fail-on-incomplete-reviews` writes the complete report and exits `1` when any selected language lacks complete independent review coverage or fails software parity. Right now it exits `1` because human reviews have not been collected.

## Independent per-language annotation contract

To record human review observations for a language, a reviewer copies `<lang>/review-template.json` into a separate submissions directory (for example `artifacts/c5-submissions/fa-reviewer-1.json`) and verifies with:

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.language_review --output artifacts/clinical-c5-verified-NEW --reviews-dir artifacts/c5-submissions
~~~

Fail-closed rules enforced by [language_review.py](../clinical/evaluation/language_review.py):

- **Exact fingerprint binding**: `package_sha256`, `dataset_sha256`, `rubric_sha256`, `source_context_rules_sha256` and `ui_catalog_sha256` must all match the current checkout.
- **No automated reviewers**: `reviewer.is_automated` must be boolean `false` and `reviewer.role` must be one of `native_language_reviewer`, `clinical_domain_reviewer` or `bilingual_clinical_reviewer`.
- **No personal data or real patient records**: `reviewer.slot` accepts only bounded pseudonymous identifiers (`^[a-z0-9][a-z0-9_-]{1,31}$`), `privacy_confirmation` must equal `no_personal_data_or_real_patient_records`, and optional notes are bounded to 300 characters.
- **Per-language isolation**: cross-language case IDs, duplicate case IDs, duplicate `(language, reviewer.slot)` submissions, extra JSON keys and empty submissions are rejected.
- **Mandatory RTL checks for Persian and Arabic**: for `fa` and `ar`, `rtl_and_span_integrity` cannot be `not_applicable`, and accepting the UI catalog requires `rtl_layout_checked: true`.
- **Author self-review separation**: submissions with `independent_from_author: false` are counted separately (`author_self_review_only`) and never inflate independent reviewer coverage or inter-reviewer agreement.
- **Inter-reviewer agreement**: computed only on cases overlapped by at least two independent human reviewers; remains `null` when fewer than two independent reviewers overlap.

## Honest gate boundaries

Even if two independent reviewers submit complete, agreeing JSON files for every language, the verifier reports `status: "complete_unverified_pending_external_signoff"`, keeps `qualifications_independently_verified: false`, `c5_human_review_complete: false` and `promotion_eligible: false`. Software cannot certify a reviewer's clinical or linguistic credentials from a JSON file; closing C5 requires real human participation, external adjudication of flagged items and documented sign-off outside automated scripts.
