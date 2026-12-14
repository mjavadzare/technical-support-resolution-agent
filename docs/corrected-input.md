# Corrected CSV lifecycle

S03 now supports a new immutable input for the **same ticket**. The previous job, bytes, attempts, observations and results remain stored. A `ReplacementUpload` links the old job to one new job/attempt and records the actual uploader. The current ticket points to the new job; its job version starts above the previous version so old evidence cannot accidentally become current again. Old findings remain historical. Historical job identifiers are not accepted as current tool/API targets; scoped lineage metadata is available through the ticket.

Only the ticket's customer or an operator in its organization can submit a replacement. When an operator submits on behalf of the customer, the new job still belongs to the original requester. The ticket must be waiting on a real terminal `INPUT_VALIDATION_FAILED` attempt with validation evidence. Active investigations, uncertain executions and unfinished replacements block replacement. The bytes must differ and fit the upload limit. There are at most five replacements per ticket in this initial workflow.

`POST /api/tickets/TICKET/replacements/` uses authenticated multipart form data:

| Field | Meaning |
| --- | --- |
| `file` | Corrected CSV; no simulator/fault argument is accepted |
| `request_id` | Client-generated UUID retained for response-loss replay |
| `expected_job_id` | The current job UUID reviewed by the uploader |
| `expected_job_version` | Its current version |
| `expected_ticket_version` | Current ticket version |

The service locks job then ticket, rechecks identity/versions and creates the job, attempt, lineage and outbox atomically. Nonexecuted proposals are invalidated with `INPUT_REPLACED`. Replaying an identical request returns the same record even after completion; changed bytes, actor or arguments conflict. Concurrent different requests cannot fork the lineage. Input is validated by the normal product worker, not by an LLM.

The ticket enters `verifying`. Completion runs the same independent report verifier used by recovery. A passed report resolves it; another validation failure waits for another correction; other failures or invalid artifacts escalate. Backend verification binds organization, requester, job, attempt, schema, immutable input hash and independently calculated content.

`recover_replacements --limit 20` is included in recurring maintenance. It reconciles existing attempts and republishes the same task/attempt within the recorded deadline, never making another job to recover a response. A default 120-second deadline stops publication and marks the outcome unknown/escalated; it does not assert that accepted work was cancelled. A late known result can still be verified. Recovery uses fair bounded batches. CSV calculation may repeat after a crash, but terminal persistence and final reconciliation are idempotent.

`GET /api/tickets/TICKET/replacements/` returns scoped, bounded lineage metadata without raw CSV bytes. Operator detail includes this history, current-only verification and explicit current/historical finding flags. Read projections do not create verification or observation records. Browser and pilot instructions are in the [self-test guide](self-pilot.md).

These are product-workflow guarantees exercised with deterministic CSV processing. They are not evidence of live-model quality, external message delivery or a real-user pilot.
