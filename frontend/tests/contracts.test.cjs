"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { randomUUID: uuid } = require("node:crypto");
const { detailSchema, queueSchema, pilotSchema, catalogSchema, decode } = require("../../.frontend-test/contracts.cjs");
const now = "2026-12-14T12:00:00Z", hash = "a".repeat(64);
function fixture() {
  const ticketId = uuid(), jobId = uuid(), runId = uuid();
  return {
    ticket: { ticket_id: ticketId, job_id: jobId, state: "awaiting_approval", version: 3, message: "بررسی 日本語", language: "fa", created_at: now, requester: "tester", job_state: "failed" },
    job: { job_id: jobId, state: "failed", version: 3, input_sha256: hash, csv_locale: "fa", simulated: true, attempt_number: 1, failure_code: "DEPENDENCY_UNAVAILABLE", validation_errors: [] },
    investigations: [{ run_id: runId, is_current: true, state: "paused", model: "synthetic", created_at: now, result: { investigation_result: null }, synthetic: true, error_code: "", dispatch_error: "", tool_calls: 1, usage: { calls: 0, input_tokens: null, output_tokens: null } }],
    investigation_count: 1,
    actions: [{ action_id: uuid(), ticket_id: ticketId, job_id: jobId, run_id: runId, operation: "retry_job", state: "authorized", expected_job_version: 3, request_hash: hash, expires_at: now, evidence_ids: [uuid()], reason: "reviewed", error_code: null, execution: null, approval: { decision: "approve", request_hash: hash, expected_job_version: 3, expires_at: now, comment: "" } }],
    evidence: { results: [], offset: 0, limit: 20, total: 0 }, verification: null, report_summary: null,
    feedback: [], feedback_count: 0, replacements: [], replacement_pending: false, attempts: [],
  };
}
test("real workflow nulls and additive history fields remain readable", () => {
  const data = fixture();
  data.replacements.push({ replacement_id: uuid(), previous_job_id: uuid(), job_id: data.job.job_id, outcome: "resolved", created_at: now, previous_input_sha256: hash, verification_id: uuid() });
  const decoded = decode(detailSchema, data);
  assert.equal(decoded.investigations[0].result.investigation_result, null);
  assert.equal(decoded.replacements[0].previous_input_sha256, hash);
  const pilot = { session_id: uuid(), ticket_id: data.ticket.ticket_id, release_id: "b".repeat(40), collection_method: "automated_acceptance", feedback_submitted: false, outcome: null, clarity_rating: null, feedback_notes: "", measurements: { replacement_uploads: 0, verified_replacements: 0, participant_reviews: 0, model_calls: 0 } };
  assert.equal(decode(pilotSchema, pilot).outcome, null);
});
test("authorization is bound to an approving decision, exact hash and version", () => {
  for (const changes of [{ decision: "reject" }, { request_hash: "b".repeat(64) }, { expected_job_version: 4 }]) {
    const data = fixture(); Object.assign(data.actions[0].approval, changes);
    assert.throws(() => decode(detailSchema, data), /incompatible response/);
  }
});
test("cross-ticket and active cross-job actions fail closed; invalidated history stays readable", () => {
  const data = fixture();
  data.actions[0].ticket_id = uuid();
  assert.equal(detailSchema.safeParse(data).success, false);
  data.actions[0].ticket_id = data.ticket.ticket_id; data.actions[0].job_id = uuid();
  assert.equal(detailSchema.safeParse(data).success, false);
  data.actions[0].state = "invalidated";
  assert.equal(detailSchema.safeParse(data).success, true);
  data.ticket.job_id = uuid();
  assert.equal(detailSchema.safeParse(data).success, false);
});
test("verification cannot hide missing or false checks behind a passed flag", () => {
  const data = fixture();
  data.verification = { verification_id: uuid(), passed: true, created_at: now, checks: { job_succeeded: true, artifact_exists: true, schema_valid: true, request_matches: true, content_valid: false } };
  assert.equal(detailSchema.safeParse(data).success, false);
  data.verification.checks.content_valid = true;
  data.report_summary = { row_count: 3, total_amount: "99999999999999.99" };
  assert.equal(detailSchema.safeParse(data).success, true);
  delete data.verification.checks.schema_valid;
  assert.equal(detailSchema.safeParse(data).success, false);
  data.verification = null;
  assert.equal(detailSchema.safeParse(data).success, false);
});
test("coerced versions, unknown states and invalid counters are rejected", () => {
  for (const change of [d => d.job.version = "3", d => d.ticket.state = "probably_done", d => d.job.version = Infinity]) {
    const data = fixture(); change(data);
    assert.equal(detailSchema.safeParse(data).success, false);
  }
  assert.equal(queueSchema.safeParse({ results: [], total: 0, offset: 0, limit: 25, counts: { resolved: -1 } }).success, false);
});
test("catalog formatting and direction must match the selected language", () => {
  const catalog = { language: "fa", direction: "rtl", format_locale: "fa-IR", languages: { en: "English", fa: "فارسی", nl: "Nederlands", de: "Deutsch", ja: "日本語", ar: "العربية" }, messages: {} };
  assert.equal(catalogSchema.safeParse(catalog).success, true);
  for (const changes of [{ direction: "ltr" }, { format_locale: "xx_@invalid" }, { format_locale: "de-DE" }]) {
    assert.equal(catalogSchema.safeParse({ ...catalog, ...changes }).success, false);
  }
  const arabic = { ...catalog, language: "ar", format_locale: "ar-EG" };
  assert.equal(catalogSchema.safeParse(arabic).success, true);
  assert.equal(catalogSchema.safeParse({ ...arabic, direction: "ltr" }).success, false);
  assert.equal(catalogSchema.safeParse({ ...arabic, format_locale: "fa-IR" }).success, false);
});
