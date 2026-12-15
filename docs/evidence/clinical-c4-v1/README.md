# C4 provisional evaluation reference

Measured implementation: **135bf0d6f8045e158dcfe14761679622fee1b647**, clean checkout. [Exact CI run](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49520864274). The report is a complete local offline reproduction; CI runs the same corpus/protocol and its test counts are recorded in source.json. Normalized UTF-8/LF checksums bind the preserved files.

- report.json: full synthetic results, source/dataset/rubric/result hashes, per-case error axes and language/split/template denominators.
- report.md: short machine-generated count table and scope.
- review-template.json: empty observation envelope; no reviewer events or qualifications are supplied.
- source.json: file hashes and exact CI job identities/results.

There are 96 provisional authored examples, 16 template clusters and six language variants per template. Development and validation were both visible during engineering. Neither is an independent clinical holdout. Six translations of a template are correlated examples. No C1/C3 demonstration or support holdout is relabelled as a clinical benchmark.

Observed baseline: 18 critical cases across three template clusters, 48 unsupported assertions and 54 attribution errors (overlapping axes). Supported precision 186/240, known-field recall 186/258, safe abstention 78/126 and retrieval coverage 240/258. Twelve field conflicts and twelve subject conflicts are identified. The baseline fails the provisional quality rubric; promotion remains false.

The rubric/gold and translations require qualified clinical/native-language review. There were no model calls, paid hosting, human reviewer observations, browser acceptance changes, population performance estimates or medical outcome measurements in this phase. [Protocol, interpretation and reproduction](../../clinical-c4.md), [validation](../../clinical-c4-validation.md). Earlier evidence directories retain their original source identities.
