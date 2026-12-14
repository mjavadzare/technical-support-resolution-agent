# Self-test plan: self-pilot-v1

The maintainer is the only participant currently available. This is a local **self-test using an authored CSV fixture**, not an external-user pilot or a model-quality evaluation. Paid model calls and hosting remain deferred. The plan is recorded before collecting participant results.

## Tasks

1. Inspect the missing `amount` column and its validator evidence. Explain the required correction in your own words.
2. Upload the corrected sample through the same ticket. Confirm the previous input remains in history, one new job is attached, and the new report passes backend verification.
3. Save a human review with your own summary/reason. Keep any reply as a draft; no external message is sent.
4. Record whether the workflow was completed or blocked, rate next-step clarity from 1 to 5, and describe a concrete issue or observation.

Record blocked runs too. Do not invent a successful result to finish the test. Automated acceptance checks use separate fixtures and are not participant feedback. The local access file remains private and outside Git.

## Measurements and interpretation

The report records self-test mode, source release, declared participant account, workflow status, actual replacement/verification/review counts and the participant's submitted rating. Elapsed time includes idle time; it is not model latency, a processing benchmark or a service guarantee. No success percentage or quality/cost claim is extrapolated from one self-test. Free-text notes, tokens, CSV rows and usernames are excluded from the shareable summary.

After the participant submits feedback, link one concrete observation to an implementation commit, validation and a fresh retest. Until that occurs, the feedback-to-release cycle remains pending. External-user validation, a hosted deployment, real model measurements and the holdout remain separate gates.

The executable setup and UI are being added in this phase. The [corrected-input contract](corrected-input.md) specifies the workflow and authorization boundary.
