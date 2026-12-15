# Source-context follow-up reference

Clean offline report source: **0d9e91b93b2e9859de47bd67fc2df954962e04c5**. [Exact CI run](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49528426600). The local report and CI use the same unchanged 96-case / 16-template C4 corpus, rubric and paired reference.

The report resolves all eighteen previously observed critical cases, introduces none and loses no previously supported field. Supported proposals remain 186/258 known fields; precision among 186 retained proposals and required-field safe abstention are 100% on these visible examples. Retrieval coverage falls from 240/258 to 216/258 because mixed documents are excluded. These are development regression measurements, not clinical accuracy or independent validation.

Files: report.json contains full proposals, source decisions, independent grades and paired field-level differences; report.md is the count/comparison summary; review-template.json is an empty observation envelope; browser-report.json records separate fictional QA UI checks; source.json binds normalized UTF-8/LF checksums and exact CI job identities.

Browser actions were verified at e66fe7b4c71c938bf92d42f3e9a301b3e66c3707 in Persian and Arabic. The later measured commit adds only the missing shared rule file to the Docker frontend build stage; browser/extraction code is identical. The browser record preserves that distinction. It verifies a blocked educational source, an obsolete attachment beside valid proposals, original-source inspection, explicit staging, language preservation and Discard. The two saved packets remain revision 1 with no reviews or exports; no participant feedback was created.

The first e66fe7b CI run (49525425740) passed the 337-test PostgreSQL job but failed both container builds because their frontend stage lacked the shared JSON input. The Dockerfile copy was corrected before the measured source. This failed build is not relabelled as successful acceptance.

No C4 gold/rubric, earlier evidence, C2 approval fingerprint or support holdout was modified. No paid model API, hosting, native-speaker review, qualified clinician participation or medical outcome measurement was used. Clinical promotion remains false. [Protocol and limitations](../../clinical-source-context.md), [validation](../../clinical-source-context-validation.md).
