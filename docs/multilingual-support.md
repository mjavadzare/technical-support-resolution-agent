# Multilingual support

Resolve supports English, Persian, Dutch, German, Japanese and Arabic throughout the operator workflow, API error presentation, ticket output configuration, authored runbooks, CSV processing and display exports. English remains the default for existing records and API clients. Native quickstarts: [فارسی](locales/fa.md), [Nederlands](locales/nl.md), [Deutsch](locales/de.md), [日本語](locales/ja.md), [العربية](locales/ar.md).

## Three explicit choices

| Choice | Scope and persistence |
| --- | --- |
| Interface language | `?lang=fa` on the workspace or weighted `Accept-Language`; the selector updates the URL and current page without reload, cookies, browser storage or an authenticated preference write |
| Ticket language | `language` on `POST /api/uploads/`; defaults to the negotiated request language; stored on the ticket and frozen in each investigation configuration |
| CSV format | `csv_locale` on an upload or replacement; stored on the immutable job, independent of interface and ticket language; defaults to `en` for new uploads and to the replaced job's profile for corrections |

Changing the interface does not translate customer text, rewrite saved reviews, change an existing ticket's output language, or reinterpret an uploaded file. Tokens remain in tab memory. Selected files, unsaved review text, feedback text, filters and pending request IDs survive language changes. Both Persian and Arabic use right-to-left layout. Persian uses the browser's Persian calendar and Arabic uses Gregorian dates and Arabic-Indic digits with display locale ar-EG. This formatting locale does not imply a patient's country. API timestamps and machine contracts remain UTC/canonical.

## CSV profiles

| `csv_locale` | Native headers in order | Example amount | Default downloadable sample delimiter |
| --- | --- | --- | --- |
| `en` | `record_id, category, amount` | `12.50` | comma |
| `fa` | `شناسه_رکورد, دسته, مبلغ` | `۱۲٫۵۰` or `١٢٫٥٠` | comma |
| `nl` | `recordnummer, categorie, bedrag` | `12,50` | semicolon |
| `de` | `datensatz_id, kategorie, betrag` | `12,50` | semicolon |
| `ja` | `レコードID, カテゴリ, 金額` | `１２．５０` or `12.50` | comma |
| `ar` | `معرف_السجل, الفئة, المبلغ` | `١٢٫٥٠` or `12.50` | comma |

Canonical English headers are accepted in every profile. Native header aliases are accepted only for the explicitly selected profile. Non-English profiles accept comma or semicolon, determined from the header, never guessed from numeric rows. When using comma as delimiter, quote decimal-comma amounts. No profile accepts currency symbols or thousands grouping; `1.234,50` and `1,234.50` are rejected. The decimal-point form `1.23` always means one and twenty-three hundredths, including in `de`/`nl`; it is never treated as a thousands separator. Amount limits remain ten integer digits and two fractional digits.

Unicode identifiers and categories retain their exact text. NFC/NFD-equivalent identifiers remain distinct if their code points differ; there is no silent identity normalization. Search uses a separate NFKC/casefold projection with Persian/Arabic yeh/kaf compatibility; original messages and file hashes remain unchanged.

`GET /api/samples/ar/` downloads an authored UTF-8/BOM correction sample. All six samples have three rows, total `30.00`; two book rows total `20.00` and one tool row totals `10.00`. The replacement form's sample follows its **CSV format**, which can differ from the interface language.

## API and evidence

```text
POST /api/uploads/
Accept-Language: fa-IR
Content-Type: multipart/form-data

file=<UTF-8 CSV>
message=<customer text>
language=fa
csv_locale=fa
```

`language` and `csv_locale` accept only en/fa/nl/de/ja/ar. `GET /api/i18n/ar/` is a public, bounded translation catalog. Explicit workspace `?lang=` takes precedence over supported, nonzero weighted `Accept-Language` entries; unsupported preferences fall back to English.

Error codes, JSON keys, enum values, IDs, hashes and report schema `1.0` remain stable. Errors gain a localized human `message`; validation details and operator CSV issues are localized without changing stored canonical validator evidence. Tool observations use the frozen investigation language. Runbooks are scoped by organization and include the ticket language or English fallback, preferring the native language. Runbook language is part of the revision uniqueness key.

A replacement's idempotency identity includes its CSV profile. Reusing its request ID with another profile conflicts. Correcting only a misselected format can reuse the same bytes with an explicit different profile; this creates a new job with preserved input lineage, and still requires successful processing and verification. Existing retry/approval/reconciliation safeguards apply unchanged.

`GET /api/jobs/<job_id>/report/` remains canonical JSON. The authenticated `report.csv` sibling independently verifies again and returns UTF-8/BOM with localized headings and decimal notation. It uses the same organization scope and no-store response policy. Spreadsheet formula prefixes in category display cells are apostrophe-neutralized; canonical category identity is unchanged. UI decimal rendering uses `BigInt` for integer grouping so large aggregate amounts never lose cents through floating point.

## Agent output and evaluation boundary

Each investigation freezes the ticket language and the exact localized instruction hash. The same instructions are sent on every Responses request and counted in the context-byte budget. Human-readable summaries, proposal reasons and reply drafts are requested in that language; function/JSON contracts remain unchanged. Server-authored recovery summaries are localized as well. Customer messages and runbooks remain untrusted observations. Instructions follow the existing [OpenAI instruction-priority contract](https://developers.openai.com/api/docs/guides/text#message-roles-and-instruction-following).

Mocked SDK requests and scripted investigations test this plumbing in all six languages without network model calls. They do **not** establish live model language quality, correct native terminology, translation-review completion or measured model task accuracy. A future explicitly funded release gate should use native-speaker review and representative per-language live evaluations, including mixed-language and prompt-injection cases. Existing English baseline/holdout results must not be advertised as multilingual model evidence.

## Local reproduction

Keep model access disabled as in the free demo. Run migrations before starting the upgraded server:

```bash
python manage.py migrate --noinput
python manage.py prepare_operator_demo --language de --credentials-file artifacts/operator-de.json
python manage.py prepare_self_pilot --language fa --credentials-file artifacts/self-pilot-fa.json
python manage.py runserver 127.0.0.1:8001
```

Both preparation commands use authored fixtures. The self-pilot command requires a clean committed revision, fresh output paths, and model access disabled. For automated browser QA, add `--automated-fixture` so its records cannot count as participant evidence. Open `http://127.0.0.1:8001/?lang=fa` and enter the locally provisioned token; never put it in a URL or commit credentials.

```bash
python manage.py test support.tests.test_multilingual
node --test tests/locale.test.cjs
# Isolated simulator only; use --broker when eager execution is disabled:
python manage.py smoke_languages
```

Container CI exercises all profiles through the real worker with PostgreSQL and Redis. The production candidate also checks localized shells/samples over trusted TLS. [Validation record](multilingual-validation.md) distinguishes these checks from model quality and participant feedback. Earlier [showcase-v1 evidence](evidence/showcase-v1/README.md) remains a historical English reference.

## Translation maintenance

The original [catalog](../support/locales/messages.json) maps English source keys to fa/nl/de/ja, in that fixed order. The separate [Arabic catalog](../support/locales/ar.json) maps the same English source keys to Arabic; loading rejects missing or extra keys. C3 adds eight translated source-suggestion labels without rewriting the original 419 entries. The merged runtime order is fa/nl/de/ja/ar. Product text is rendered with Django escaping or DOM textContent; user/model-authored text never enters the translator. Add every UI key in all five translations with identical named placeholders. Tests enforce catalog and placeholder coverage. Technical CLI diagnostics and machine keys stay English/canonical. For updated authored runbooks, publish a new revision rather than rewriting existing evidence.

## Clinical packet compatibility

Arabic synthetic examples use the new [v2 packet schema](../clinical/contracts/packet-v2.schema.json), which accepts all six languages. The original v1 schema still accepts its original five languages. The version dispatcher leaves v1 assessment fingerprints unchanged; tests compare an existing Persian C2 review hash with the archived evidence. No saved packet or approval is silently migrated. Arabic source text, citations and Unicode offsets remain literal. Clinical language is document metadata; changing the interface does not translate source material.

The combined disposable clinical demo now exercises 18 authored cases and 203 checks. These extend the original 15-case evidence without replacing the archived C1/C2 reports. Re-running the isolated clinical browser seed adds examples only for missing languages and preserves existing snapshots and reviews.
