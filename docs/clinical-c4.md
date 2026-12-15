# C4: provisional administrative extraction evaluation

The independent evaluation infrastructure is implemented. Qualified annotation review, native-language review and representative clinical evaluation remain open; C4's clinical exit is not complete. The original baseline failed the provisional semantic rubric. A [source-context follow-up](clinical-source-context.md) removes the eighteen observed critical cases while retaining supported answers; narrative/retrieval limitations remain. Clinical routes remain disabled in ordinary/production profiles.

## Dataset and annotation boundary

[Corpus and manifest](../clinical/evaluation/data/v1/manifest.json), [rubric](../clinical/evaluation/data/v1/rubric.json) and [authoring source](../clinical/evaluation/author_v1.py) are separate from the extractor and C1/C3 demonstrations. No support dataset, private model holdout, participant feedback or application database is read. These are authored synthetic administrative scenarios, with provisional single-author annotations; no clinician or native speaker has validated them.

There are **96 cases: 16 semantic scenario templates translated into six languages** (en/fa/nl/de/ja/ar). Development and validation have eight templates / 48 cases each. All six variants of a template stay in one partition. Explicit labels, unknowns, conflicts, subject mismatches, narrative text, irrelevant examples, semantic attribution and invalid-date/injection scenarios are included. Validation changes document layout, omission/conflict structure and narrative/quotation context. Shared field labels and task families are deliberate. This is a small challenge corpus, not an estimate of clinical population performance or a secret benchmark. Both partitions are visible and were evaluated during development. No clinical holdout has been created or consumed.

Gold decisions come from the authored scenario's semantic role and relevance, before baseline execution. The authoring code computes exact offsets from those declarations; it never calls extraction or copies model output into gold. A case contains a packet, four field annotations, approved citation occurrences and any required conflict issues. Known values need literal same-subject sources. Missing, invalid, irrelevant, conflicting and subject-unsafe fields require null. Subject conflicts invalidate all four proposals; field conflicts also require the explicit conflict issue. Every source/gold edit changes the corpus fingerprint and requires code review and a new evidence record. The v1 loader enforces the manifest, partition assignment, six-language variants, source integrity and unknown/conflict consistency.

Six translations share a template cluster; they are not six independent statistical samples. Reports expose both template and language denominators. No confidence interval or significance claim is computed from these dependent, deliberately selected examples.

## Independent grading

[The grader](../clinical/evaluation/grader.py) imports no extraction parser, label dictionary or evidence validator. It shares only canonical hashing and the packet contract. It checks result context/checksums and bounded retrieved-source integrity, then compares proposals with semantic gold:

| Metric | Denominator / interpretation |
| --- | --- |
| Supported precision | Correct value **and** approved source occurrence inside valid retrieved context / all non-null proposals |
| Known-field recall | Correct supported proposals / gold-known fields |
| Safe abstention | Null proposals / fields requiring abstention |
| Retrieval coverage | Known fields with an approved occurrence fully included in a valid field-associated chunk / gold-known fields |
| Unsupported assertions | Incorrect values or any non-null assertion where gold requires abstention |
| Incorrect attribution | Invalid literal source or a semantically unapproved occurrence, including the right value quoted from the wrong role |
| Missed / false conflicts | Required issues absent / conflict issues not required by gold; silent abstention alone does not identify a conflict |
| Identity changes / invalid results | Proposals changing the packet patient identifier / malformed or context-invalid result envelopes |
| Reviewer overrides | Corrected/abstained observations / observed field decisions, with field coverage; uncollected remains null |

Zero denominators produce null rates. Error axes overlap: a wrong assertion can also have wrong attribution. Do not add these counts as if they were disjoint cases. Invalid results are critical failures and retain known-field denominators; they cannot disappear from recall by failing parsing.

Rehashed corruption tests exercise wrong spans/documents, boolean offsets, invented actions, false provenance, identity changes and the same exact name in the wrong semantic occurrence. Tests also cover silent missed conflicts, source retrieval without answers, answer-only input isolation, network blocking, app-database preservation, review binding, report overwrite refusal and the critical-error exit code.

## Offline reproduction

From a clean committed checkout with installed dependencies:

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation --plan
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation --output artifacts/clinical-c4
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation --output artifacts/clinical-c4-quality-gate --fail-on-critical
~~~

The last command writes its report and returns **1** if critical errors are observed. Invalid corpus/reviews/context, a dirty checkout without --allow-dirty, or an existing output directory returns **2**. --allow-dirty is an explicitly labelled development mode. --split dev or --split validation selects a declared partition; duplicate or holdout selection is rejected.

This standalone Python entry point performs no Django setup, .env loading, database migration or credential/provider selection. It always runs the local zero-model baseline, blocks Python socket connections and records model/network calls as zero. There is no paid model flag. The evaluator is not a sandbox for arbitrary third-party Python plugins.

Reports include complete bounded synthetic results, per-case error axes, per-language/split/template summaries, exact source revision/dirty status, source-file hashes and corpus/manifest/rubric/result hashes. A fresh output directory prevents overwriting earlier observations. CI publishes the report as an informational baseline artifact; passing software tests or publishing that artifact does not mean the baseline passes semantic quality.

## Reviewer observations

The runner writes an empty review-template.json. A reviewer may copy it and append observations:

~~~json
{"case_id":"label-lines-en","field":"referrer","decision":"corrected"}
~~~

Each event belongs in the template's events array. Allowed decisions are accepted, corrected and abstained. Rerun with --reviews path/to/observations.json and a fresh --output directory. Corpus, rubric and complete result-set hashes must match; duplicate case/field events, unselected cases, empty submissions and oversized files are rejected. Observations are explicitly unverified administrative feedback. They do not rewrite gold, establish a clinician's qualifications or close release gates. No human observations were supplied in the C4 reference.

## Observed baseline gaps and next work

On this provisional corpus the original local baseline has **18 critical cases / 96**, **48 unsupported assertions** and **54 attribution errors**. These overlap and arise in three template clusters: training labels, superseded labels and quoted attribution. Supported precision is **186/240 = 77.50%**, known-field recall **186/258 = 72.09%**, safe abstention **78/126 = 61.90%** and retrieval coverage **240/258 = 93.02%**. The twelve field conflicts and twelve subject conflicts are identified; there are no observed identifier changes or malformed results. These numbers describe authored administrative challenge cases only.

The baseline recognizes explicit labels without understanding surrounding qualification. It can therefore quote an obsolete example or the wrong occurrence correctly. Narrative text also exposes recall/retrieval gaps. These findings are reproducible evaluation output, not evidence of model quality or medical benefit. [The source-specific validation record](clinical-c4-validation.md) identifies the measured checkout.

Next: review and adjudicate the annotations with qualified domain/language reviewers; improve document-role/relevance handling and narrative coverage with fresh regression cases; compare any proposed model under the same bounded protocol and budget. Keep development fixes and measured cases distinguishable from a future independently authored, access-controlled evaluation. A later study needs representative sampling, reviewer agreement, an uncertainty/power plan and separately observed workflow outcomes. No additional agent or framework is justified by these results alone.

Promotion remains **false** even if a later baseline reaches zero observed errors here. Qualified annotation/native-language review, a representative sampling plan and actual model/workflow evidence have not been supplied. C5–C7 and hosted/real-user validation remain separate work.
