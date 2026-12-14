# Arabic support validation

Arabic now works across the support and synthetic clinical workspaces, API presentation, frozen agent-language configuration, authored runbooks, CSV input/output and browser review/export flows. It is the sixth supported language. The shared catalog has 419 Arabic translations with exact source-key and placeholder checks.

Arabic uses RTL and ar-EG formatting: Arabic-Indic digits and Gregorian dates. The CSV profile accepts explicit Arabic headers and decimal digits while preserving the original file hash and canonical decimal results. Currency symbols, thousands grouping and ambiguous separators remain rejected.

## Version and review compatibility

Arabic clinical packets use packet-v2; v2 accepts all six languages. The original v1 schema and v1 policy/pipeline/evidence source files remain unchanged, so the original five-language input and review fingerprints remain stable. A regression compares the Persian C2 review hash with the archived reference, and the existing completed Persian browser packet was read successfully with both reviews still valid. Existing packets are not silently converted between contract versions.

## Evidence

At source 2f5be8582e80b2c145ec00832f867e5c2d6d55e8:

| Check | Result |
| --- | --- |
| Local Python suite | 298 tests; 14 PostgreSQL-specific tests skipped on local SQLite |
| PostgreSQL CI suite | All 298 tests pass |
| Node/TypeScript | 11 tests pass; strict typecheck and generated-bundle comparison pass |
| Real API/TypeScript clinical boundary | 60 real DTOs and intentional corruptions across six languages |
| Disposable clinical demo | 18 authored cases, 203 checks, zero model/network calls; Arabic summary |
| Docker/production candidate | 42 checks, including six real-worker language profiles, Arabic shell/sample over trusted local TLS and backup/restore |
| Arabic browser exercise | Both RTL shells render without horizontal overflow at the observed viewport; Arabic source highlight and review draft survive a German/Arabic switch |
| Clinical browser delivery | Both automated-role administrative reviews submitted through the Arabic UI; actual 4,816-byte native JSON download matches the stored export and canonical checksum |

All three jobs pass in [the exact source CI run](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49402940668). Raw reports and normalized checksums are preserved in [the Arabic reference](evidence/arabic-v1/README.md). Earlier five-language [C1](evidence/clinical-c1-v1/README.md) and [C2](evidence/clinical-c2-v1/README.md) references remain historical.

The browser used authored synthetic data and automated coordinator/clinician roles, with no real clinician participation. The Arabic support self-pilot fixture is separately classified automated_acceptance; no participant feedback was submitted. These checks do not establish live model language quality, native-speaker translation review, medical quality, real-patient operation or hosted production reliability.

Setup: [Arabic quickstart](locales/ar.md), [language/API contract](multilingual-support.md), [clinical workspace](clinical-c2.md).
