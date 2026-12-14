# Reviewer evidence reference

This directory preserves bounded artifacts from successful [GitHub Actions run 49260571217](https://github.com/mjavadzare/technical-support-resolution-agent/actions/runs/49260571217), source commit `94333c654ad5c4d721c4437c67af17c3ce6d1813`, on 2026-12-14. It is a fixed historical reference; subsequent commits do not silently replace it.

| File | Meaning |
| --- | --- |
| [report.md](report.md) | Readable output of the isolated reviewer command |
| [report.json](report.json) | Raw bounded workflow results, clean source identity, versions and explicit measurement scope |
| [production-smoke.json](production-smoke.json) | Separate real-worker/TLS/PostgreSQL container acceptance: 33 named checks, zero model requests |
| [ci-source.json](ci-source.json) | Run URL, source SHA, downloaded artifact IDs, archive checksums and copied-file checksums |

The showcase ran in disposable SQLite with inline tasks and authenticated in-process API requests. Its synthetic decision and authored CSVs exercise real policy, processing and verification. It establishes neither LLM quality nor user feedback. The separate production artifact checks actual containers, queue delivery, local TLS and backup/restore; it establishes neither hosted operation nor an availability SLO.

The PostgreSQL job at the same source passed **222 tests** and reproduced the showcase from a clean checkout. Development Compose and production Compose also passed. CI additionally reproduced the 45/45 authored rules baseline and the offline context checks without consuming the holdout. These are different populations and execution modes; do not combine them into an agent success percentage.

Only the allowlisted report files were copied from the two sanitized CI artifacts after checking the source revision, clean-tree flag, zero-model/participant scope and production check count. No credential file, database, dump, free-text private feedback or signed download URL is included. Checksums in `ci-source.json` identify the copied bytes; a fresh run may have different source/runtime metadata.

Reproduce with the [showcase guide](../../showcase-reproduction.md). A local clean-source run of the same command also passed on Windows/Python 3.13.9. The preserved CI reference reports its own Linux/Python 3.13.18 environment. Generated evidence is a correctness demonstration, not a latency or throughput benchmark.
