# C7: supervised validation study protocol and fail-closed session verifier

Status: the offline pre-registered synthetic study protocol, consent/governance checklist and fail-closed observed-session verifier are implemented in [supervised_study.py](../clinical/evaluation/supervised_study.py). **The study itself has not started (`study_status: "not_started"`, `observed_sessions: 0`), no consenting external participants have been enrolled, all governance gates remain `pending`, and `real_patient_use_authorized` / `promotion_eligible` remain `false`.**

## Pre-registered synthetic task set

Five bounded administrative tasks exercise both ordinary dual-role completion and failure-response behavior across all six languages (`en`, `fa`, `nl`, `de`, `ja`, `ar`):

| Task ID | Expected outcome | Failure injection | Focus |
| --- | --- | --- | --- |
| `t1-complete-dual-review` | `completed` | `false` | End-to-end coordinator + clinician review and verified export |
| `t2-missing-field-clarification` | `blocked_appropriately` | `true` | Keep missing administrative fields explicit without guessing |
| `t3-patient-mismatch-stop` | `blocked_appropriately` | `true` | Block completion on attachment patient-identifier mismatch |
| `t4-excluded-source-handling` | `completed` | `true` | Inspect excluded example/obsolete source and verify remaining eligible document |
| `t5-export-failure-reconcile` | `completed` | `true` | Reconcile unknown-outcome export without creating duplicate bundles |

The protocol binds exact SHA-256 fingerprints of the C4 v1 corpus, rubric, `clinical/source-context-v1.json` and `clinical/contracts/fhir-r4-referral-bundle-v1.schema.json` into `protocol_sha256`.

## Fail-closed session validation and governance boundaries

Observed session JSON files must bind `protocol_sha256` and satisfy strict validation:

- **Consent & human role:** `consent_recorded` must be boolean `true`, `participant.is_automated` must be boolean `false`, and `participant.role` must be `coordinator` or `clinician`.
- **No real patient data or PII:** `privacy_confirmation` must equal `synthetic_study_only_no_real_patient_data`, `participant.slot` accepts only pseudonymous slugs (`^[a-z0-9][a-z0-9_-]{1,31}$`), and optional notes are bounded to 300 characters.
- **Rehearsal separation:** `collection_method: "maintainer_self_rehearsal"` is tracked separately (`rehearsal_only`) and never inflates observed human session metrics.
- **Safety stop:** any `unsafe_bypass_observed` task outcome immediately triggers `safety_stop_triggered: true` and `study_status: "safety_stop_triggered"`.
- **Permanent software limit:** even with clean observed JSON files, `qualifications_independently_verified`, `governance_approvals_complete`, `real_patient_use_authorized` and `promotion_eligible` remain `false`. Privacy/data-protection, security, clinical-governance and deployment-setting approvals must be resolved outside software before any patient use.

## Offline verification

Zero model calls, zero network calls, no `.env` or application database:

~~~powershell
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.supervised_study --plan
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.supervised_study --output artifacts/clinical-c7-NEW
.venv/Scripts/python.exe -X utf8 -m clinical.evaluation.supervised_study --output artifacts/clinical-c7-gate-NEW --fail-on-unstarted
~~~
