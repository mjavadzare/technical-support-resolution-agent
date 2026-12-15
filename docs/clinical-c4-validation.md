# C4 engineering validation

The standalone offline evaluator, separate provisional corpus and independent semantic/source graders are implemented. Qualified clinical/native-language review remains pending, and clinical C4 exit is not claimed. The original local baseline has observed semantic failures; report generation is not a quality pass.

The corpus has 96 authored cases, 16 template clusters, six languages and template-disjoint 48/48 development/validation partitions. It is separate from C1/C3 examples and the untouched support holdout. The [rubric and reproduction guide](clinical-c4.md) define denominators, overlapping error axes, source/result hashes and the optional review-observation boundary.

Fifteen new tests validate corpus/split integrity, semantic attribution independent of literal quoting, unsupported assertions, rehashed corruptions, identity changes, silent missed conflicts, retrieval/abstention separation, null denominators, packet-only extraction input, network blocking, credential/database isolation, immutable output, dirty-run labelling and exact-context reviewer observations.

Measured source: **135bf0d6f8045e158dcfe14761679622fee1b647**, clean checkout. [Its exact CI run](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49520864274) passed PostgreSQL, Docker Compose and production-container jobs. Full results and normalized checksums are preserved in [the C4 reference](evidence/clinical-c4-v1/README.md).

| Check | Source-specific result |
| --- | --- |
| Local Python suite | 324 tests pass; 15 PostgreSQL-only checks skipped on SQLite |
| PostgreSQL CI | 324 tests pass, including the existing concurrency checks |
| Node / TypeScript | 11 tests pass; strict typecheck and committed bundle comparison pass |
| Production container | 43 checks; zero model requests; backup/restore passes |
| Existing C1 / C3 demonstrations | 18 authored examples / 203 checks; six languages / 92 checks |
| New C4 offline run | 96 cases, 16 template clusters; 18 critical cases; quality gate fails and promotion remains false |
| Source / attribution errors | 48 unsupported assertions and 54 incorrect attributions; overlapping axes |
| Supported precision / recall | 186/240 (77.50%) / 186/258 (72.09%) |
| Safe abstention / retrieval | 78/126 (61.90%) / 240/258 (93.02%) |
| Conflict / subject detection | All twelve required field conflicts and twelve subject conflicts identified |
| Reviewer observations | Not collected; overrides/rate remain null |

Software CI success verifies the evaluation machinery and existing application checks. It does not turn the observed baseline failures into a clinical quality pass. The --fail-on-critical exit-code behavior is exercised in the new CLI test; the regular CI run publishes the failing baseline scorecard as an informational artifact.

No paid model calls, human reviewer observations, native-speaker review, clinical population accuracy or deployment evidence is claimed. The earlier C1/C2/Arabic/C3 records remain historical and are not relabelled as C4 evidence. No browser changes or additional browser/native-download acceptance were needed for this standalone evaluator.
