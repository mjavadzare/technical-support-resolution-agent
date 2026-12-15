# C4 engineering validation

The standalone offline evaluator, separate provisional corpus and independent semantic/source graders are implemented. Qualified clinical/native-language review remains pending, and clinical C4 exit is not claimed. The original local baseline has observed semantic failures; report generation is not a quality pass.

The corpus has 96 authored cases, 16 template clusters, six languages and template-disjoint 48/48 development/validation partitions. It is separate from C1/C3 examples and the untouched support holdout. The [rubric and reproduction guide](clinical-c4.md) define denominators, overlapping error axes, source/result hashes and the optional review-observation boundary.

Fifteen new tests validate corpus/split integrity, semantic attribution independent of literal quoting, unsupported assertions, rehashed corruptions, identity changes, silent missed conflicts, retrieval/abstention separation, null denominators, packet-only extraction input, network blocking, credential/database isolation, immutable output, dirty-run labelling and exact-context reviewer observations.

The clean-source report and CI evidence will be preserved with the measured revision. No paid model calls, human reviewer observations, native-speaker review, clinical population accuracy or deployment evidence is claimed. The earlier C1/C2/Arabic/C3 records remain historical and are not relabelled as C4 evidence.
