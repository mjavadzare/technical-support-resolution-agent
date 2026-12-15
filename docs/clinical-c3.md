# C3: Bounded administrative extraction

C3 proposes the same four administrative fields reviewed in C2: patient identifier, referrer, receiving service and authored date. The browser/API uses an explicit-label baseline with local retrieval and zero model requests. A separate OpenAI Responses adapter is exercised with an injected mock transport; no HTTP option or environment setting enables paid clinical extraction.

## Source boundary

Retrieval scans only the selected immutable packet. It selects lines containing multilingual field labels or retrieval cues, retaining exact document hashes and Unicode code-point ranges. It has no external search, attachment fetch, vector service or cross-packet index. The canonical source-context JSON is limited to 12,000 UTF-8 bytes, twelve chunks and 500 code points per line. Retrieval overflow, a missing/mismatched document subject or absent relevant text produces a manual-review result without a provider step.

The local baseline reads explicit label/value lines in all six languages. It does not read the packet's existing structured field answers as extraction input. Unknown markers, conflicting explicit values and invalid dates remain unresolved. It deliberately abstains on narrative text it cannot parse; this creates a concrete baseline for later comparisons.

Every non-null proposal must be an exact substring within a retrieved chunk from the same declared synthetic patient, with the complete document hash and valid bounds. Patient identity cannot be changed. Source instructions cannot invoke tools, approve, export, send or modify records. Literal attribution is not semantic entailment: a correctly quoted line can still be irrelevant or incorrect.

## Reviewable proposals

POST /api/clinical/v1/packets/{id}/extractions/ accepts only a request UUID and the current packet version, input hash and assessment hash. Fresh coordinator membership and packet scope are rechecked. Packet row locks serialize identical requests; a unique constraint and request fingerprint give identical retries one immutable ExtractionRun. Replay checks the stored result checksum. Superseded, stale or corrupted contexts fail closed.

A run records retrieved chunks, normalized suggestions/unknowns, provider and implementation fingerprints, limits, status, issues and usage. Raw invalid provider output and private upstream exception text are not persisted. Failed model attempts count as attempts; unavailable token usage remains null rather than zero. Trusted database administrators remain outside the ORM integrity boundary.

The API never writes suggestions into a packet or creates a review. In the browser, Find source suggestions displays proposals, Inspect suggested source highlights their literal location, and Add suggestions to draft explicitly stages them. Saving requires a correction reason and creates an immutable successor. Both C2 role reviews are still required before export. Unknown fields remain for manual clarification. Discard, disconnect, packet changes and stale asynchronous results cannot carry a proposal into another packet.

The strict TypeScript boundary verifies exact packet/review context, source and result hashes, retrieval limits, source substrings and immutable patient identity before staging. It tests real API responses plus deliberately rehashed corruptions across all six languages.

## Model adapter

The injected OpenAI adapter makes at most one Responses SDK call with strict structured output, no tools, no retries, a five-second timeout and a 900-token output cap. It rejects refusals, incomplete responses, malformed JSON, tool output and unsupported source attribution. Its fingerprint binds the selected model, instructions, output schema and adapter source. The adapter's SDK request shape follows [official OpenAI structured-output documentation](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses); schema adherence still requires the application's independent source/business validation.

The HTTP runtime always calls the offline baseline. Actual model selection, provider credentials, egress and clinical source-entailment evaluation require a later explicit, funded release decision. Mocked narrative extraction demonstrates the adapter seam, not measured live model quality.

## Reproduction

~~~powershell
npm test
python manage.py test
python manage.py clinical_extract_demo --settings=support_agent.clinical_demo_settings --output artifacts/clinical-c3-demo --language fa
~~~

The demo requires a clean commit and fresh output directory. It skips .env, uses a disposable in-memory database, blocks network connections, exports no credentials and exercises 92 checks across six languages: proposal/replay, unchanged original, blocked early completion, explicit correction, stale-proposal rejection, both role reviews and checksummed export. These are automated synthetic roles, with no human clinician or medical-quality measurement.

For the local browser, rerun seed_clinical_browser with support_agent.clinical_browser_settings and restart the loopback server as described in [C2 setup](clinical-c2.md#local-browser-setup). The new SYN-REFERRAL-EXTRACT-* examples contain labelled source text and deliberately null structured fields/citations. Existing packets and reviews are preserved. Ordinary and production profiles keep clinical routes disabled.

No asynchronous model worker, OCR parser or semantic database was added: the current source is bounded inline text and the public path performs no network inference. Durable source jobs and backpressure belong to a measured later workload, rather than an unused infrastructure layer.

The [validation record](clinical-c3-validation.md) separates the browser workflow, mocked adapter checks and source-specific CI evidence.
