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

## Free local setup

From a clean committed checkout with dependencies installed, run in PowerShell:

```powershell
$env:CELERY_TASK_ALWAYS_EAGER = 'true'
$env:SIMULATOR_ENABLED = 'false'
$env:OPENAI_API_KEY = ''
$env:OPENAI_MODEL = ''
.\.venv\Scripts\python.exe manage.py migrate --noinput
.\.venv\Scripts\python.exe manage.py prepare_self_pilot
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Preparation refuses configured model access, an uncommitted source tree, or existing output files. It creates a new isolated organization/operator, an authored missing-column case already waiting on correction, and a session bound to the committed source release. It does **not** create participant feedback. The setup review is excluded from participant-review counts. Local inline execution needs no Docker, Redis, paid API or hosting; it is a development self-test, not a production deployment. Keep model settings disabled in the server process too.

Privately open ignored `artifacts/self-pilot-access.json` and paste `operator_token` into the password field at `http://127.0.0.1:8000/`. Never put it in chat or a commit. The same file gives the session ID and corrected CSV path. If a session was already prepared, reuse its file; for a fresh retest pass a new `--credentials-file artifacts/self-pilot-retest-02.json`. Existing business history is preserved.

The **Your self-test** panel lists the tasks and actual counts. Open its case, collect evidence, inspect the validation error and upload `artifacts/self-pilot-access-corrected.csv` (or use the sample download). The three authored amounts are 12.50, 7.50 and 10.00: the expected report has 3 rows and total 30.00. Inspect verification and input history, then save your own summary/reason in **Human review**. A manual review with no model finding is supported.

Choose completed or blocked, rate next-step clarity and write a concrete observation. After changes, choose **Load current feedback context** before submitting. Completed requires a passed current report, verified replacement, your review after session creation and zero model calls. Blocked does not require successful completion. Feedback cannot be edited; identical request replay is safe. Only the declared operator can read/submit the session, including within its organization.

To export a summary, replace the example ID with the private file's `session_id`:

```powershell
.\.venv\Scripts\python.exe manage.py export_self_pilot SESSION_UUID --output artifacts/self-pilot-summary.json
```

Export refuses overwrite, includes a feedback-pending state if unsubmitted and excludes notes, names, credentials, CSV rows and the ticket ID. Measurements freeze when feedback is submitted. The summary explicitly disclaims external users and model-quality measurement. `participant_evidence` means declared maintainer feedback exists, including a blocked result; it is not evidence of success or independent user validation.

## Acceptance fixtures and next release

Automation must prepare its own session using `--automated-fixture --credentials-file artifacts/qa-self-pilot.json`. Such a session always exports `participant_evidence: false`, even if automation submits a rating to verify the API contract. Do not use the maintainer's session for automated UI actions or feedback.

After actual maintainer feedback, record one entry containing: session/release, private observation reference, issue and expected behavior, implementation commit, regression check, fresh retest session/release and the participant's verdict. Keep raw notes private unless the participant explicitly chooses to publish them. The current report leaves `feedback_to_release_cycle: pending`; this cycle is documented separately when it actually occurs. Do not infer completion from an automated test or the mere presence of a feedback row.

The [corrected-input contract](corrected-input.md) specifies workflow and authorization. Background worker mode additionally uses the maintenance loop's `recover_replacements` reconciliation; see the [production runbook](deployment-runbook.md).
