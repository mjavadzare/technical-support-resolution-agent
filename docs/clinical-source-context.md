# Source qualification after C4

The C4 challenge corpus exposed 18 critical cases in the original explicit-label baseline: examples, obsolete documents and the right value quoted from a semantically wrong occurrence. A conservative document filter now runs before retrieval/provider execution. It removes those observed errors while preserving every previously correct, source-supported field on the same frozen cases. This is a development regression fix; qualified clinical/native-language annotation review remains open.

## Bounded document filter

[Versioned rules](../clinical/source-context-v1.json) identify explicit example/template and historical/superseded headings in six languages, including common note/status wrappers. Quotation, Markdown fences and blockquote prefixes also require manual review. Matching applies NFKC normalization, strips invisible Unicode Format controls (`Cf`: ZWSP, ZWNJ, ZWJ, RLM/LRM, BiDi isolates, soft hyphen, BOM), applies full case folding (`casefold` / `ß → ss`), collapses internal horizontal whitespace and strips heading decoration identically in both Python (`clinical/source_context.py`) and browser TypeScript (`frontend/src/source-context.ts`); the original source, hashes and Unicode code-point offsets remain untouched. Administrative values such as a referring office's name are not scanned as document headings.

Any matching qualifier anywhere in a document excludes the **whole document**, including mixed narrative and quotation. Later instructions cannot restore eligibility. There is no positive phrase that grants source authority. Subject mismatch/unknown metadata still blocks the entire packet's extraction, even when the problematic attachment is historical. Existing twelve-chunk/12,000-byte source limits, one-step adapter budget and review/export permissions remain in force.

The deny-only rule set is intentionally incomplete. Unrecognized paraphrases, inline semantic qualifications, OCR/layout errors, negations and relevance beyond these explicit markers are not solved. It may withhold usable text inside a mixed document. An eligible decision means only that these markers were not detected; it is not a claim of current status, semantic truth or medical validity. Native-language review has not taken place.

Excluded text never enters retrieved chunks or the provider. If another document remains usable, its proposals are retained with a manual-review context issue. If no usable chunks remain, no provider is called and every field stays null. Documents and original reviews are not changed. The filter constrains automatic suggestions; the existing C2 manual correction/source-review workflow still requires independent human judgment.

## Versioned API and TypeScript boundary

New runs use administrative-extraction-v2. Their source_context records the policy version, rule/code fingerprints and each document's exact hash, eligibility and exclusion reasons. The overall result checksum binds these decisions; the implementation/provider fingerprint includes the filter. Old v1 ExtractionRun records replay unchanged with their original request IDs. A new request produces v2; no migration rewrites historic proposals or reviews.

The browser independently executes the shared rule data, checks its hash and every decision against the saved packet, and rejects rehashed eligibility/source corruption. An excluded document cannot appear in returned chunks. The six-language UI explains the exclusion and opens the original document. Valid suggestions from another document can still be explicitly staged, saved as a successor and separately reviewed. Old v1 proposals remain inspectable but cannot be staged; users must generate new suggestions. Inspecting a source, changing language, staging and discarding do not create a review.

The TypeScript contract accepts both envelope versions strictly. A verified legacy reply retires its cached request ID, so the next explicit click creates a new request after a service upgrade; existing runs are preserved, v2 retries still reuse their ID and no extra request occurs automatically. Existing C2 hashes/contracts remain unchanged. Seven translated messages bring the catalog to 434 keys; earlier translations remain intact. This is software translation coverage, not native-speaker quality validation.

## Paired result and its cost

The [original C4 corpus/rubric](clinical-c4.md) and [reference report](evidence/clinical-c4-v1/README.md) are unchanged. All 96 visible cases are paired and independently regraded. The comparison verifies corpus/rubric/case/result hashes and declared clean reference identity, recomputes summaries and counts lost supported fields individually. Returning null everywhere fails this check, even if critical assertions fall to zero. It is not a signed attestation of an arbitrary report file's origin.

| Measure | Original | Context filter |
| --- | ---: | ---: |
| Critical cases | 18 / 96 | 0 / 96 |
| Unsupported assertions | 48 | 0 |
| Incorrect attributions | 54 | 0 |
| Source-supported proposals | 186 | 186 |
| Supported precision | 186 / 240 = 77.50% | 186 / 186 = 100% |
| Known-field recall | 186 / 258 = 72.09% | 186 / 258 = 72.09% |
| Safe abstention | 78 / 126 = 61.90% | 126 / 126 = 100% |
| Retrieval coverage | 240 / 258 = 93.02% | 216 / 258 = 83.72% |

The 24-span retrieval reduction comes from withholding mixed example/narrative documents. Six value-correct but wrongly attributed proposals also become unknown. These are explicit tradeoffs, not improvements in narrative understanding. Twelve field conflicts and twelve subject conflicts remain detected. Translations share 16 template clusters; these are not 96 independent population observations. The cases were visible during development, so these results establish regression behavior only. No clinical holdout, live model, human reviewer events or patient data were used; promotion remains false.

## Reproduce and inspect

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation --output artifacts/clinical-context --reference docs/evidence/clinical-c4-v1/report.json --fail-on-critical --fail-on-regression
~~~

Use a clean commit and fresh output directory. A critical error or paired engineering regression returns 1 after writing the report; malformed/mismatched reference or output context returns 2. --allow-dirty explicitly labels a development run. The standalone command still loads no .env, model credential or Django/application database and blocks network connections.

CI now enforces both engineering checks and publishes the complete report. Qualified annotation/native-language review, representative sampling and real clinical/workflow validation remain separate gates. The [validation record](clinical-source-context-validation.md) identifies the measured revision and preserved results.

Fresh regression tests cover 36 header/footer combinations across six languages, quotations/fences, mixed passages, fullwidth headings, names containing incidental marker words, safe documents alongside old attachments, subject mismatch, denied-source provider output, fingerprint changes, legacy replay and all-abstention failure. Real API-to-TypeScript checks include 78 ordinary/legacy/corrupted envelopes and twelve excluded-source/forged-decision cases, alongside the existing sixty C2 cases. Browser acceptance uses separate fictional QA packets; no participant feedback is synthesized.

Next work remains qualified annotation and language review, followed by measured narrative/source-role improvements with newly authored regression cases. A semantic model or richer document-role metadata should be compared under the same evidence/budget rules; a phrase filter does not close that gap.

## Separately versioned v2 adversarial challenge diagnostic

[clinical/evaluation/challenge_v2.py](../clinical/evaluation/challenge_v2.py) adds 36 separately-versioned adversarial cases (6 templates x 6 languages) without modifying frozen C4 v1:

- **Verified resilience invariants (18 cases / 72 known fields):** entity names containing incidental marker words (`incidental-qualifier-entity`), eligible letters paired with superseded attachments (`safe-doc-alongside-excluded-attachment`) and astral/RTL mixed Unicode spans (`bidi-unicode-inline-spans`) pass with 0 critical errors and 72/72 supported fields. These cases were authored with knowledge of `source-context-v1.json`, so they serve as non-over-exclusion regression checks rather than blind generalization estimates.
- **Honestly surfaced open baseline gaps (18 cases):** paraphrased inline obsolescence (`inline-paraphrase-obsolete`) exposes 6/6 critical cases (24 unsupported assertions) because the heading-only filter does not parse prose; two-sentence prose (`narrative-multi-sentence`) and mixed valid+quoted documents (`mixed-valid-plus-quoted-doc`) safely abstain with 0 critical errors and 0/24 recall each.

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.challenge_v2 --plan
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.challenge_v2 --output artifacts/clinical-challenge-v2-NEW --fail-on-resilience-regression
~~~
