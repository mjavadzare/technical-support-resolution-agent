# Source-context engineering validation

The document filter and v2 proposal envelope are implemented with six-language explanations, strict browser checks, legacy read/replay compatibility and paired C4 regression gates. The original corpus, rubric and reference remain unchanged. This is a synthetic engineering follow-up, not completion of C4's qualified clinical review or C5's human language review.

Local validation: 337 Python tests pass, with fifteen PostgreSQL-only skips on SQLite; eleven Node tests, strict typecheck and deterministic bundle comparison pass. The API/TypeScript boundary checks 78 ordinary/legacy/corrupted extraction envelopes, twelve excluded-source/forged-eligibility cases and the existing sixty C2 cases. New tests include fresh six-language heading variants and all-abstention regression protection.

The fixed C4 comparison resolves eighteen critical cases with zero new critical cases and zero lost supported fields. Retrieval of gold-known spans falls by 24, from 240/258 to 216/258; supported recall remains 186/258. Precision among retained proposals and required-field safe abstention are 100% on this visible authored corpus. Population, clinical or live-model quality is not inferred. No reviewer observations were supplied.

Browser QA uses two new Arabic-source synthetic packets in a separate fictional organization. In Persian and Arabic, an educational source produces four unknowns and disables staging; a valid document alongside an obsolete attachment retains four suggestions with a manual-review explanation. Inspect opens the exact saved original; explicit staging preserves values/note on language switch, and Discard restores saved unknowns. No packet correction, role review, export or real participant feedback is created by this exercise. Existing earlier QA/pilot records are preserved.

Measured report/build source: **0d9e91b93b2e9859de47bd67fc2df954962e04c5**, clean checkout. [Its exact CI run](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49528426600) passed all three jobs: 337 Python tests on PostgreSQL, eleven Node tests and 43 production-container checks, with backup/restore and zero model requests. Existing C1/C3 demonstrations retain 203/92 checks. Full results and normalized checksums are preserved in [the source-context reference](evidence/clinical-context-v1/README.md).

Browser verification belongs to e66fe7b4c71c938bf92d42f3e9a301b3e66c3707; the measured commit changes only the Docker frontend stage's missing rule-file copy. The earlier CI run 49525425740 passed PostgreSQL but failed both container builds; it is retained as a failed observation. It is not counted as successful acceptance.

A subsequent client-only adjustment retires a completed legacy v1 request ID, so the next explicit click can obtain a new v2 run after a service upgrade. Existing v1 results remain immutable, v2 retries remain replay-safe and there is no automatic extra extraction request. Its strict typecheck/build and eleven Node tests pass; the source-qualified extraction behavior and archived measurements are unchanged.

[Implementation, limitations and commands](clinical-source-context.md). Qualified clinical/native-language review and C4's clinical exit remain open.
