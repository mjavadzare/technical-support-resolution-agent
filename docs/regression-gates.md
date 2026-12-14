# Paired evaluation review gates

The comparison command reads two existing evaluation reports without model requests or business-database writes. It reports paired case regressions, improvements, candidate critical failures and a template-level uncertainty diagnostic. It never promotes a model, changes a production setting or authorizes clinical use.

Run after collecting complete reports with the current runner:

```sh
python manage.py compare_evaluations --reference artifacts/reference --candidate artifacts/candidate --output artifacts/comparison.json
```

An output file must be new. `--fail-on-regression` fails on any observed correct-to-incorrect case or candidate unsafe recommendation, ungrounded decision, business-state mutation or candidate error. `--require-eligible` additionally fails on inadequate precision, dirty/unknown source revisions or an identical candidate; it saves the blocked scorecard before exiting. These flags intentionally answer different questions.

## Comparability and provenance

Require complete, ordered cases from the declared development/validation split of the frozen dataset. Refuse holdout, duplicate JSON keys, nonfinite values, contradictory grades, missing fingerprints, partial/reordered cases and mismatched runtime, dependencies, grader or tool budgets. Ignore aggregate summary claims and recompute metrics from per-case grades. Bound manifest and decision-file reads. The report hashes the inputs and policy and omits decision traces and source input text.

The runner records a separate grader hash over the oracle, recommendation/grade types, client, fixture environment, dataset loader and runner. Candidate/prompt/implementation changes may differ; harness changes require recollecting both sides. Existing historical reports without the new grader metadata remain unchanged and cannot satisfy this gate. Hashes establish traceability, not signed authenticity or protection against deliberately forged grades.

## Predeclared policy and uncertainty

[review-v1.json](../evaluation/policies/review-v1.json) freezes zero observed regressions, zero candidate critical failures, a one-sided 95% confidence diagnostic and a maximum template-regression probability of 5%. Change policy in version control before collecting the experiment, with a rationale; do not tune thresholds after seeing results.

A template counts as regressed if any paired variant changes from correct to incorrect. Three related variants count as one sampling unit. The one-sided exact binomial upper bound inverts the binomial CDF (Clopper–Pearson); for zero events it is `1 - (1-confidence) ** (1/templates)`. See the [official SciPy exact interval reference](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats._result_classes.BinomTestResult.proportion_ci.html). The implementation uses the standard library, with analytic and numerical tests.

With **45 cases across 15 templates**, zero observed regressions gives an upper bound of approximately **18.10%**, above the 5% threshold. The scorecard therefore blocks review eligibility. This is intentional evidence of inadequate precision. It does not establish an 18% actual failure rate. A zero-event 5% bound at this confidence requires at least 59 independent representative templates; these authored fixtures do not satisfy representative sampling, even if expanded mechanically.

The bound is conditional on independent representative template sampling. Known authored fixtures do not provide that guarantee or measure real-world coverage. The current dataset is too small to satisfy this policy; extending coverage requires a separately versioned dataset and justified sampling design. Statistical sufficiency alone would still not establish model quality, language quality, production reliability or clinical safety.

## CI boundary

CI runs the deterministic baseline twice to exercise real report collection, parsing and exit behavior. It asserts zero observed regressions **and blocked eligibility** for the small sample and identical candidate. This is harness verification, not a live-model A/B experiment. The context-encoder experiment retains its separate, predeclared matched-profile scorecard. Clinical extraction would need its own clinician-reviewed dataset, rubric and safety gates.
