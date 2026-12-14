# Resolve: reproducible workflow demonstration

Source: `94333c654ad5c4d721c4437c67af17c3ce6d1813`; dirty tree: `False`.

| Observed check | Result |
| --- | --- |
| Approved recovery | One retry, two attempts, verified report |
| Retry response replay | Zero new attempts |
| Corrected input | One linked new job, preserved original, verified report |
| Upload response replay | Zero extra jobs |
| Report reference | 3 rows; books 20.00 + tools 10.00 = 30.00 |
| Access and review | Foreign reads, stale context and conflicting replay refused |
| Model calls / holdout execution | 0 / none |

Authored fixtures and a synthetic recovery decision; automated acceptance only. In-process API requests and inline processing in disposable SQLite do not establish LLM quality, human feedback, real queue delivery, PostgreSQL concurrency, TLS, hosted operation or performance. See report.json for measured values.
