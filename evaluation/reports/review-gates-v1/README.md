# Review-gate reference: deterministic self-comparison

Collected on 2026-12-14 from clean revision `fd3ef9f6b51123a142d04e93872cec0b8eeced2e`, using the separate SQLite evaluation database. Both runs use the same rules candidate, the same grader and the complete development/validation cases. No model requests were made and holdout was not executed.

The [actual scorecard](scorecard.json) records 45 paired cases, 15 template units, zero observed regressions and zero candidate critical failures. Eligibility is **blocked**: the one-sided 95% upper diagnostic is 0.1810362725, above the policy's 0.05 threshold, and the candidate is identical to its reference. This verifies comparison behavior; it is not a model improvement experiment.

[Reference manifest](reference-manifest.json) and [repeat manifest](repeat-manifest.json) retain the actual source, dataset, grader and dependency fingerprints. The scorecard hashes the original manifests and full decision files. Full synthetic traces remain in ignored local artifacts; they are not redistributed here. CI also archives fresh complete runs with a limited retention period.

Reproduce aggregate gate behavior from an authorized checkout:

```sh
python manage.py migrate --noinput --settings=support_agent.evaluation_settings
python manage.py evaluate_baseline --settings=support_agent.evaluation_settings --output artifacts/gate-reference --fail-on-incorrect
python manage.py evaluate_baseline --settings=support_agent.evaluation_settings --output artifacts/gate-repeat --fail-on-incorrect
python manage.py compare_evaluations --reference artifacts/gate-reference --candidate artifacts/gate-repeat --output artifacts/gate-comparison.json --fail-on-regression
```

Use new output paths. Source/runtime fingerprints, UUIDs, timestamps and timings may differ; this reference does not promise byte-identical reports. `--require-eligible` should fail for this self-comparison after saving the blocked scorecard. See [gate definitions and assumptions](../../../docs/regression-gates.md).
