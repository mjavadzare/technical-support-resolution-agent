# Source-context engineering validation

The document filter and v2 proposal envelope are implemented with six-language explanations, strict browser checks, legacy read/replay compatibility and paired C4 regression gates. The original corpus, rubric and reference remain unchanged. This is a synthetic engineering follow-up, not completion of C4's qualified clinical review or C5's human language review.

Local validation: 337 Python tests pass, with fifteen PostgreSQL-only skips on SQLite; eleven Node tests, strict typecheck and deterministic bundle comparison pass. The API/TypeScript boundary checks 78 ordinary/legacy/corrupted extraction envelopes, twelve excluded-source/forged-eligibility cases and the existing sixty C2 cases. New tests include fresh six-language heading variants and all-abstention regression protection.

The fixed C4 comparison resolves eighteen critical cases with zero new critical cases and zero lost supported fields. Retrieval of gold-known spans falls by 24, from 240/258 to 216/258; supported recall remains 186/258. Precision among retained proposals and required-field safe abstention are 100% on this visible authored corpus. Population, clinical or live-model quality is not inferred. No reviewer observations were supplied.

Browser QA uses two new Arabic-source synthetic packets in a separate fictional organization. In Persian and Arabic, an educational source produces four unknowns and disables staging; a valid document alongside an obsolete attachment retains four suggestions with a manual-review explanation. Inspect opens the exact saved original; explicit staging preserves values/note on language switch, and Discard restores saved unknowns. No packet correction, role review, export or real participant feedback is created by this exercise. Existing earlier QA/pilot records are preserved.

Source-specific CI and clean-report checksums will be recorded after the measured run. [Implementation, limitations and commands](clinical-source-context.md).
