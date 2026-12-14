import * as z from "zod";

export const languageSchema = z.enum(["en", "fa", "nl", "de", "ja", "ar"]);
export type Language = z.infer<typeof languageSchema>;
const count = z.number().int().nonnegative().max(Number.MAX_SAFE_INTEGER);
const version = count.positive();
const id = z.uuid();
const hash = z.string().regex(/^[a-f0-9]{64}$/);
const timestamp = z.iso.datetime({ offset: true });
const text = z.string().max(8000);
const code = z.string().max(100);
export const ticketStates = ["open", "investigating", "awaiting_approval", "executing", "verifying", "waiting_on_customer", "resolved", "escalated"] as const;
export const jobStates = ["queued", "running", "succeeded", "failed"] as const;
const ticketState = z.enum(ticketStates);
const jobState = z.enum(jobStates);
const verdict = z.enum(["accept", "correct", "handoff"]);
const disposition = z.enum(["keep", "waiting_on_customer", "escalated"]);

const formatLocales = { en: "en-US", fa: "fa-IR", nl: "nl-NL", de: "de-DE", ja: "ja-JP", ar: "ar-EG" } as const;
export const catalogSchema = z.object({
  language: languageSchema, direction: z.enum(["rtl", "ltr"]), format_locale: z.enum(["en-US", "fa-IR", "nl-NL", "de-DE", "ja-JP", "ar-EG"]),
  languages: z.record(languageSchema, z.string().max(30)), messages: z.record(z.string().max(500), z.string().max(2000)),
}).refine(value => value.direction === (["fa", "ar"].includes(value.language) ? "rtl" : "ltr") && value.format_locale === formatLocales[value.language]);
export type Catalog = z.infer<typeof catalogSchema>;

export const identitySchema = z.object({ username: text, organization: text, role: z.literal("operator"), model_configured: z.boolean(), simulator_enabled: z.boolean(), execution_mode: z.enum(["inline", "worker"]), csv_max_bytes: count.positive(), self_pilot_id: id.nullable() });
export type Identity = z.infer<typeof identitySchema>;
const ticket = z.object({ ticket_id: id, job_id: id, state: ticketState, version, message: text, language: languageSchema, created_at: timestamp, requester: text, job_state: jobState });
export const queueSchema = z.object({ results: z.array(ticket).max(50), total: count, offset: count, limit: count.positive().max(50), counts: z.partialRecord(ticketState, count) });

const result = z.object({ summary: text, uncertainty: text, outcome: z.enum(["action_proposed", "waiting_on_customer", "escalated", "resolved"]), job_version: version, customer_reply_draft: text });
const run = z.object({ run_id: id, is_current: z.boolean(), state: z.enum(["pending", "running", "paused", "completed", "failed"]), model: text, created_at: timestamp, result: z.object({ investigation_result: result.nullable() }).nullable(), synthetic: z.boolean(), error_code: code, dispatch_error: code, tool_calls: count, usage: z.object({ calls: count, input_tokens: count.nullable(), output_tokens: count.nullable() }) });
const approval = z.object({ decision: z.enum(["approve", "reject"]), request_hash: hash, expected_job_version: version, expires_at: timestamp, comment: text });
const action = z.object({ action_id: id, ticket_id: id, job_id: id, run_id: id, operation: z.literal("retry_job"), state: z.enum(["pending_approval", "invalidated", "expired", "authorized", "dispatching", "succeeded", "failed", "unknown", "rejected"]), expected_job_version: version, request_hash: hash, expires_at: timestamp, evidence_ids: z.array(id).min(1).max(8), reason: text, error_code: code.nullable(), approval: approval.nullable(), execution: z.object({ execution_id: id, deadline_at: timestamp, finished_at: timestamp.nullable(), dispatch: z.object({ state: z.enum(["pending", "sent", "held", "suspended"]) }), result: z.unknown() }).nullable() }).superRefine((value, ctx) => {
  if (value.state === "authorized" && (!value.approval || value.approval.decision !== "approve" || value.approval.request_hash !== value.request_hash || value.approval.expected_job_version !== value.expected_job_version)) ctx.addIssue({ code: "custom", message: "Authorization must match the exact approved proposal." });
});
const evidence = z.object({ id, run_id: id.nullable(), tool_name: code, job_version: version, observation: z.unknown(), status: code, created_at: timestamp });
const feedback = z.object({ verdict, disposition, operator: text, summary: text, reason: text, handoff_target: text, customer_reply_draft: text, created_at: timestamp });
const replacement = z.looseObject({ replacement_id: id, previous_job_id: id, job_id: id, outcome: z.enum(["processing", "unknown", "resolved", "waiting_on_customer", "escalated"]), created_at: timestamp });
const verification = z.object({
  verification_id: id, passed: z.boolean(), created_at: timestamp,
  checks: z.object({ job_succeeded: z.boolean(), artifact_exists: z.boolean(), schema_valid: z.boolean(), request_matches: z.boolean(), content_valid: z.boolean() }),
}).refine(value => value.passed === Object.values(value.checks).every(Boolean));
export const detailSchema = z.object({
  ticket,
  job: z.object({ job_id: id, state: jobState, version, input_sha256: hash, csv_locale: languageSchema, simulated: z.boolean(), attempt_number: count.positive().nullable(), failure_code: code.nullable(), validation_errors: z.array(z.object({ code, message: text, row: count.positive().optional(), field: code.optional() })).max(100) }),
  investigations: z.array(run).max(10), investigation_count: count, actions: z.array(action).max(10),
  evidence: z.object({ results: z.array(evidence).max(50), offset: count, limit: count.positive().max(50), total: count }),
  verification: verification.nullable(),
  report_summary: z.object({ row_count: count, total_amount: z.string().regex(/^[0-9]+\.[0-9]{2}$/).max(40) }).nullable(),
  feedback: z.array(feedback).max(20), feedback_count: count, replacements: z.array(replacement).max(5), replacement_pending: z.boolean(),
  attempts: z.array(z.object({ number: version, state: jobState, queued_at: timestamp })).max(10),
}).superRefine((value, ctx) => {
  if (value.ticket.job_id !== value.job.job_id) ctx.addIssue({ code: "custom", message: "Ticket and current job must match." });
  for (const item of value.actions) if (item.ticket_id !== value.ticket.ticket_id || (["pending_approval", "authorized", "dispatching"].includes(item.state) && item.job_id !== value.job.job_id)) ctx.addIssue({ code: "custom", message: "Active action belongs to another job or ticket." });
  if (value.report_summary && (!value.verification?.passed || !Object.values(value.verification.checks).every(Boolean))) ctx.addIssue({ code: "custom", message: "Report summary requires a passed proof." });
});
export type Detail = z.infer<typeof detailSchema>;
export type Queue = z.infer<typeof queueSchema>;
export const pilotSchema = z.object({ session_id: id, ticket_id: id, collection_method: z.enum(["self_test", "automated_acceptance"]), release_id: z.string().regex(/^[a-f0-9]{40}$/), feedback_submitted: z.boolean(), outcome: z.enum(["completed", "blocked"]).nullable(), clarity_rating: z.number().int().min(1).max(5).nullable(), feedback_notes: text, measurements: z.object({ replacement_uploads: count, verified_replacements: count, participant_reviews: count, model_calls: count }) });
export type Pilot = z.infer<typeof pilotSchema>;
export const errorSchema = z.object({ error: z.object({ code, message: text.optional() }) });

export function decode<T>(schema: z.ZodType<T>, value: unknown): T {
  const result = schema.safeParse(value);
  if (!result.success) throw new Error("The service returned an incompatible response. Refresh the page or contact the maintainer.");
  return result.data;
}
