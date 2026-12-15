# C4 provisional administrative evaluation

Source: 0d9e91b93b2e9859de47bd67fc2df954962e04c5; dirty: False

96 authored cases; 16 template clusters; model/network calls: 0.

| Metric | Count |
| --- | ---: |
| fields | 384 |
| known_fields | 258 |
| abstention_required | 126 |
| suggested | 186 |
| correct_value | 186 |
| correct_supported | 186 |
| correct_abstentions | 126 |
| unnecessary_abstentions | 72 |
| unsupported_assertions | 0 |
| incorrect_attributions | 0 |
| required_conflicts | 12 |
| missed_conflicts | 0 |
| false_conflicts | 0 |
| required_subject_conflicts | 12 |
| missed_subject_conflicts | 0 |
| identity_changes | 0 |
| retrieved_gold | 216 |
| invalid_results | 0 |

Critical cases: 0. Promotion eligible: false.

Gold and translations have no qualified/native-language review. This is engineering evaluation, not medical accuracy or production readiness. No holdout or live model was used. Rates and per-language/template denominators are in report.json.

Reviewer overrides are uncollected unless explicitly supplied and hash-bound. Populate events with case_id, field and decision (accepted/corrected/abstained) in a copy of review-template.json, then rerun with --reviews and a fresh output directory. Observations do not certify reviewer qualifications or change gold.

Paired reference: 135bf0d6f8045e158dcfe14761679622fee1b647

Resolved critical cases: 18; new critical cases: 0; lost supported fields: 0; retrieved known-field delta: -24.

This is a visible development regression comparison. A passing engineering check does not establish clinical quality or independent validation.
