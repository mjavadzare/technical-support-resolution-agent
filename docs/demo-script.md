# English demo script

This is a presentation/rehearsal script, not a claim that a video has been recorded. Use the [showcase setup](showcase-reproduction.md) before presenting. Keep the repository at a clean commit and model access disabled. Do not screen-share credential files, database dumps, local environment files or browser developer-network headers.

## Four-minute technical walkthrough

| Time | Show | Suggested narration |
| --- | --- | --- |
| 0:00–0:30 | README and architecture | “Resolve investigates failed report jobs, but the application controls recovery. An agent can gather evidence and propose an action. Operator approval and backend verification determine what actually happens.” |
| 0:30–1:10 | Run the showcase command; open its report | “This demonstration needs no model account or external service. It creates a disposable database, calls authenticated API views and exercises real processing and policy code. The recovery decision is an authored fixture.” |
| 1:10–1:50 | Approved recovery values in report.json; open recovery.py | “A transient failure gets one approved retry. The result is independently verified. Replaying the execution response reuses the existing attempt; it does not create another recovery job.” |
| 1:50–2:30 | Corrected-input values; open replacements.py | “Invalid input is not repaired by retrying the same bytes. A replacement creates a new immutable job under the same case. The previous input stays in history. This three-row fixture totals 30.00, and the backend checks it independently.” |
| 2:30–3:10 | Architecture failure table and production validation | “The database and broker are separate failure domains. A durable dispatch intent survives publication failure. Unknown outcomes are reconciled against the same attempt. Separate CI checks cover PostgreSQL concurrency, real workers, TLS and backup restore.” |
| 3:10–4:00 | Case-study evidence and limits | “The rules baseline is 45 out of 45 on known authored cases; that is not LLM accuracy. The context study saved 0.80 percent of synthetic bytes; model token savings are unmeasured. Live model comparison, real-user feedback and hosted operations are the next evidence gates.” |

Run, with dependencies already installed:

```powershell
.\.venv\Scripts\python.exe manage.py showcase --settings=support_agent.showcase_settings --output artifacts/interview-demo-01
```

Choose a fresh output directory for every rehearsal; the command refuses overwrite. Read the generated source revision and `working_tree_dirty` flag before using a result in a presentation. The [committed reference](evidence/showcase-v1/README.md) provides a stable fallback if package installation or a live screen share is unavailable.

## Optional operator UI segment

Prepare the [four-case operator demo](operator-workspace.md) just before showing it: the synthetic proposal expires after five minutes by default. Connect privately with the generated local token. Avoid copying it into a slide or terminal output.

1. Open the synthetic recovery case. Point out its label, actual dependency event and runbook citations.
2. Approve the proposal, then separately execute it. Show attempt 2, backend verification and the resolved state. State that trusted maintenance may also resume an approval.
3. Open the invalid-CSV case. Collect evidence, inspect the missing `amount` field and save a correction request with **Wait for corrected CSV**.
4. Upload the corrected sample. Show preserved previous/new job history and the passed report checks.
5. Explain that reply drafts and handoff targets are internal records; no external message is sent.

If the model button is disabled, say: “Model access is intentionally disabled in this demonstration. The orchestration and adapter are implemented, but I have not measured a live model's performance.” Do not portray the synthetic proposal as a model-generated result.

## Sixty-second version

“I built Resolve, a support-automation workflow that keeps agent recommendations separate from application authority. It uses Django, PostgreSQL, Celery and Redis, with a bounded investigating agent and typed tools. An operator approves recovery; immutable attempt records, durable queue intent and reconciliation handle failures. A deterministic verifier checks the actual report before the case can close. A one-command disposable demo reproduces approved retry, corrected upload and safe response replay without a model account. Separate CI validates real workers, local TLS and fresh-database restore. The evaluation includes a rules baseline and an offline context experiment. Live model quality, token savings, real-user feedback and hosted reliability remain unmeasured.”
