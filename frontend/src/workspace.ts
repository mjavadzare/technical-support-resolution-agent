import type * as z from "zod";
import { createResolveLocale } from "./locale";
import { $, detailsElement } from "./dom";
import { catalogSchema, decode, detailSchema, errorSchema, identitySchema, pilotSchema, queueSchema, ticketStates } from "./contracts";
import type { Detail, Identity, Pilot, Queue } from "./contracts";

type ReviewContext = { ticketId: string; ticketVersion: number; jobVersion: number; runId: string | null };
type PilotContext = { expected_job_id: string; expected_ticket_version: number; expected_job_version: number };
type RequestOptions = { method?: "GET" | "POST"; body?: FormData | Record<string, unknown> };
class ApiError extends Error { constructor(message: string, readonly code: string) { super(message); } }


(() => {
  const locale = createResolveLocale(decode(catalogSchema, JSON.parse($("locale-catalog").textContent || "{}")));
  const t = locale.t, num = locale.number, date = locale.date;
  let lastCounts: Queue["counts"] = {};
  const states = ticketStates;
  const human = (value: unknown) => {
    const raw = String(value ?? "Unknown"), key = raw.replaceAll("_", " ");
    return locale.pack.messages[key] ?? (/^[A-Z0-9_]+$/.test(raw) ? raw : key);
  };
  const short = (value: unknown) => String(value ?? "").slice(0, 8);
  const node = <K extends keyof HTMLElementTagNameMap>(tag: K, text?: string | number, className?: string) => {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = String(text);
    if (className) item.className = className;
    return item;
  };
  const badge = (state: string) => node("span", human(state), `badge ${["resolved", "succeeded", "authorized"].includes(state) ? "good" : ["failed", "escalated", "unknown", "invalidated"].includes(state) ? "bad" : ["pending_approval", "awaiting_approval", "waiting_on_customer", "expired"].includes(state) ? "warn" : "live"}`);
  const errorMessages: Record<string, string> = {
    UNAUTHENTICATED: "Your operator token is invalid or has been revoked. Connect again.",
    NOT_FOUND_OR_FORBIDDEN: "This case or operation is unavailable to your operator account.",
    STALE_REVIEW: "This case changed while you were reviewing it. Your draft is preserved. Load current context, review the changes, then save again.",
    IDEMPOTENCY_CONFLICT: "A different decision was already recorded for this request. Refresh the case before continuing.",
    EXECUTION_UNRESOLVED: "Recovery is still unresolved. Wait for reconciliation before changing the disposition.",
    INVESTIGATION_ACTIVE: "An investigation is running. Review its result before saving a correction.",
    VALIDATION_EVIDENCE_REQUIRED: "Waiting for a corrected CSV requires an actual input-validation failure.",
    MODEL_NOT_CONFIGURED: "AI investigation is unavailable. Evidence collection and operator review still work without a model.",
    APPROVAL_EXPIRED: "This approval expired. Investigate again to obtain a fresh proposal.",
    ACTION_EXPIRED: "This proposal expired. Investigate again to obtain a fresh proposal.",
    INVALID_ARGUMENT: "Check the required fields and selected disposition, then try again.",
    STALE_REPLACEMENT: "This case changed. Refresh and check its current input before submitting another correction.",
    INPUT_UNCHANGED: "This is the same input as the failed CSV. Choose a corrected file.",
    REPLACEMENT_PENDING: "A corrected upload is still being reconciled. Follow its status in case history before continuing.",
    SELF_TEST_INCOMPLETE: "First complete the corrected upload, check its verification, and save your own human review. Choose ‘I was blocked’ if you could not finish.",
    REPLACEMENT_LIMIT_REACHED: "This case has reached its correction limit. Record the issue and ask engineering to review it.",
  };
  let token = "", epoch = 0, controller = new AbortController();
  let identity: Identity | null = null;
  let selected: string | null = null, detail: Detail | null = null;
  let detailSequence = 0, queueSequence = 0;
  let queueOffset = 0, evidenceOffset = 0, queueTotal = 0, busy = false;
  let queueRows: Queue["results"] = [], reviewContext: ReviewContext | null = null, reviewRequest: Record<string, unknown> | null = null, noticeTimer: ReturnType<typeof setTimeout> | undefined;
  let filterState = "all", filterQuery = "";
  let queueSignature = "", actionsRenderedAt = 0;
  let replacementRequest: FormData | null = null, pilot: Pilot | null = null, pilotContext: PilotContext | null = null, pilotRequest: Record<string, unknown> | null = null, pilotSequence = 0;
  const approvalComments = new Map<string, string>(), openEvidence = new Set<string>();
  // An incompatible read must never leave an old proposal actionable.
  const contractFaults = new Set<z.ZodType>();

  function notice(message: string, error = false) {
    clearTimeout(noticeTimer);
    $("notice").textContent = t(message);
    $("notice").className = error ? "error" : "";
    $("notice").hidden = !message;
    if (!error) noticeTimer = setTimeout(() => { $("notice").hidden = true; }, 9000);
  }

  function disconnect() {
    epoch += 1;
    controller.abort();
    controller = new AbortController();
    token = ""; identity = null; selected = null; detail = null; busy = false;
    reviewContext = null; reviewRequest = null; queueRows = []; queueSignature = "";
    lastCounts = {}; queueTotal = 0;
    replacementRequest = null; pilot = null; pilotContext = null; pilotRequest = null;
    approvalComments.clear(); openEvidence.clear();
    contractFaults.clear();
    $("token").value = "";
    $("connect").disabled = false;
    $("language").disabled = false;
    $("workspace").hidden = true;
    $("access").hidden = false;
    $("disconnect").hidden = true;
    $("environment").hidden = true;
    $("identity").textContent = "";
    // Remove private data from the DOM as well as the in-memory state.
    for (const id of ["queue-list", "queue-summary", "metrics", "finding", "actions", "evidence-list", "verification", "review-history", "attempt-history", "run-history", "job-facts", "validation-errors", "case-title", "case-meta", "ticket-reference", "ticket-state", "review-context", "updated"]) $(id).replaceChildren();
    $("review-form").reset();
    $("replacement-form").reset(); $("pilot-form").reset(); $("pilot-panel").hidden = true;
    for (const id of ["replacement-history", "replacement-context", "pilot-description", "pilot-progress", "pilot-context", "pilot-result"]) $(id).replaceChildren();
    $("case-detail").hidden = true;
    $("empty-case").hidden = false;
    $("token").focus();
  }

  function api<T>(path: string, options: RequestOptions, schema: z.ZodType<T>): Promise<T>;
  function api(path: string, options?: RequestOptions): Promise<unknown>;
  async function api(path: string, { method = "GET", body }: RequestOptions = {}, schema?: z.ZodType): Promise<unknown> {
    const session = epoch;
    const multipart = body instanceof FormData;
    const response = await fetch(path, {
      method, credentials: "omit", cache: "no-store", signal: controller.signal,
      headers: { Accept: "application/json", "Accept-Language": locale.pack.language, Authorization: `Token ${token}`, ...(body === undefined || multipart ? {} : { "Content-Type": "application/json" }) },
      ...(body === undefined ? {} : { body: multipart ? body : JSON.stringify(body) }),
    });
    if (session !== epoch) throw new DOMException("Session changed", "AbortError");
    const data: unknown = await response.json();
    if (session !== epoch) throw new DOMException("Session changed", "AbortError");
    if (!response.ok) {
      const parsed = errorSchema.safeParse(data);
      const code = parsed.success ? parsed.data.error.code : "REQUEST_FAILED";
      if (response.status === 401) disconnect();
      const error = new ApiError(t(errorMessages[code] || (parsed.success ? parsed.data.error.message : undefined) || "The request could not be completed. Check the details and try again."), code);
      throw error;
    }
    if (!schema) return data;
    try {
      return decode(schema, data);
    } catch (error) {
      contractFaults.add(schema);
      updateButtons();
      throw error;
    }
  }

  function acceptContract(schema: z.ZodType) {
    // Call only after the request's case/sequence guard has accepted this response.
    contractFaults.delete(schema);
    updateButtons();
  }

  function report(value: unknown) {
    const error = value instanceof Error ? value : new Error("Connection failed. Check the service and refresh.");
    if (error.name !== "AbortError") notice(["TypeError", "SyntaxError"].includes(error.name) ? "Connection failed. Check the service and refresh." : error.message || "Connection failed. Check the service and refresh.", true);
  }

  async function loadQueue() {
    const sequence = ++queueSequence;
    const query = new URLSearchParams({ state: filterState, q: filterQuery, offset: String(queueOffset), limit: "25" });
    const result = await api(`/api/operator/tickets/?${query}`, {}, queueSchema);
    if (sequence !== queueSequence) return;
    acceptContract(queueSchema);
    const signature = JSON.stringify(result);
    if (signature === queueSignature) return;
    queueSignature = signature;
    queueRows = result.results; queueTotal = result.total;
    lastCounts = result.counts;
    renderMetrics();
    renderQueueSummary();
    renderQueue();
    $("queue-prev").disabled = queueOffset === 0;
    $("queue-next").disabled = queueOffset + 25 >= queueTotal;
  }

  function renderMetrics() {
    const result = { counts: lastCounts };
    $("metrics").replaceChildren(...([
      [Object.values(result.counts).reduce((a, b) => a + b, 0), "Total cases"],
      [result.counts.awaiting_approval || 0, "Awaiting approval"],
      [result.counts.resolved || 0, "Verified resolutions"],
    ] as const).map(([value, title]) => { const item = node("div", undefined, "metric"); item.append(node("span", t(title)), node("strong", num(value))); return item; }));
  }

  function renderQueueSummary() {
    $("queue-summary").textContent = queueTotal ? t("{start}–{end} of {total} matching cases", { start: num(queueOffset + 1), end: num(queueOffset + queueRows.length), total: num(queueTotal) }) : t("No matching cases. Try another filter.");
  }

  function renderQueue() {
    $("queue-list").replaceChildren(...queueRows.map((row) => {
      const button = node("button", undefined, "queue-card");
      button.setAttribute("aria-current", String(selected === row.ticket_id));
      button.setAttribute("aria-label", `${row.message}, ${human(row.state)}`);
      button.append(badge(row.state), node("p", row.message), node("small", `${short(row.ticket_id)} · ${date(row.created_at)}`));
      button.addEventListener("click", () => { if (!busy) selectCase(row.ticket_id).catch(report); });
      button.disabled = busy;
      return button;
    }));
  }

  async function selectCase(id: string) {
    selected = id; detail = null; evidenceOffset = 0; reviewContext = null; reviewRequest = null;
    approvalComments.clear(); openEvidence.clear();
    replacementRequest = null; $("replacement-form").reset();
    $("case-detail").hidden = true; $("empty-case").hidden = false;
    $("empty-case").replaceChildren(node("p", t("Loading case…"), "muted"));
    renderQueue();
    await loadDetail();
    if (selected === id && detail) { resetReview(); $("case-title").focus({ preventScroll: true }); }
  }

  async function loadDetail() {
    if (!selected) return;
    const id = selected, sequence = ++detailSequence;
    const result = await api(`/api/operator/tickets/${id}/?offset=${evidenceOffset}`, {}, detailSchema);
    if (selected !== id || sequence !== detailSequence) return;
    acceptContract(detailSchema);
    if (detail && JSON.stringify(result) === JSON.stringify(detail)) {
      const now = Date.now();
      if (detail.actions.some((action) => {
        const deadline = new Date(action.state === "authorized" && action.approval ? action.approval.expires_at : action.expires_at).getTime();
        return ["authorized", "pending_approval"].includes(action.state) && deadline > actionsRenderedAt && deadline <= now;
      })) { renderActions(); updateButtons(); }
      $("updated").textContent = t("Updated {time} · Refreshes every 5 seconds while this tab is visible", { time: new Date().toLocaleTimeString(locale.pack.format_locale) });
      return;
    }
    if (!detail) $("csv-locale").value = result.job.csv_locale;
    detail = result;
    renderDetail();
    if (!reviewContext) resetReview();
  }

  function fact(label: string, value: string | number) {
    const item = node("div", undefined, "fact"); item.append(node("span", t(label)), node("strong", value)); return item;
  }

  function rawDetails(label: string, data: unknown) {
    const item = node("details"); item.append(node("summary", t(label)), node("pre", JSON.stringify(data, null, 2))); return item;
  }

  function renderDetail() {
    if (!detail || !identity) return;
    const { ticket, job, investigations, evidence, feedback } = detail;
    const latest = investigations.find((run) => run.is_current), result = latest?.result?.investigation_result;
    $("empty-case").hidden = true; $("case-detail").hidden = false;
    $("ticket-reference").textContent = t("CASE {id}", { id: short(ticket.ticket_id) });
    $("case-title").textContent = ticket.message;
    $("case-meta").textContent = t("{user} · Opened {date} · Ticket v{version}", { user: ticket.requester, date: date(ticket.created_at), version: num(ticket.version) });
    $("ticket-state").replaceChildren(badge(ticket.state));
    const finding = $("finding"); finding.replaceChildren();
    if (latest) {
      const source = node("div", undefined, "source-label");
      source.append(badge(latest.state), node("span", latest.synthetic ? t("Synthetic control-plane fixture · zero model requests") : latest.model, "muted small"));
      finding.append(source);
      if (result) {
        finding.append(node("p", result.summary, "finding-summary"));
        finding.append(node("p", t("Uncertainty: {value}", { value: result.uncertainty }), "context-note"));
        finding.append(node("p", t("Recorded outcome: {outcome} · Job v{version}", { outcome: human(result.outcome), version: num(result.job_version) }), "muted small"));
        if (result.job_version !== job.version) finding.append(node("p", t("Historical finding: the job has changed since this investigation."), "context-note"));
      } else {
        finding.append(node("p", latest.error_code ? human(latest.error_code) : latest.state === "paused" ? t("Processing is still within its waiting window.") : t("Waiting for an investigation result."), "muted"));
      }
      if (latest.dispatch_error) finding.append(node("p", t("The investigation is waiting for dispatch. Check worker and broker recovery."), "context-note"));
      finding.append(node("p", t("{tools} tool calls · {calls} model calls · Input tokens: {input} · Output tokens: {output}", { tools: num(latest.tool_calls), calls: num(latest.usage.calls), input: latest.usage.input_tokens == null ? t("unmeasured") : num(latest.usage.input_tokens), output: latest.usage.output_tokens == null ? t("unmeasured") : num(latest.usage.output_tokens) }), "muted small"));
    } else finding.append(node("p", t("No investigation yet. Collect the current evidence to review this case without a model call."), "muted"));
    $("job-facts").replaceChildren(fact("Job status", human(job.state)), fact("Current attempt", job.attempt_number ? num(job.attempt_number) : t("None")), fact("Job version", num(job.version)), fact("Failure", job.failure_code ? human(job.failure_code) : t("None")), fact("Input SHA-256", short(job.input_sha256)), fact("Environment", job.simulated ? t("Simulated fault") : t("No injected fault")));
    $("validation-errors").replaceChildren();
    if (job.validation_errors.length) $("validation-errors").append(rawDetails("CSV validation errors", job.validation_errors));
    $("replacement-panel").hidden = ticket.state !== "waiting_on_customer" || job.failure_code !== "INPUT_VALIDATION_FAILED";
    $("replacement-context").textContent = t("Current input {hash} · Maximum {limit} KiB. A failed connection can be retried with the same file and request.", { hash: short(job.input_sha256), limit: num(Math.floor(identity.csv_max_bytes / 1024)) });
    $("replacement-history").replaceChildren(...detail.replacements.map((replacement) => {
      const item = node("article", undefined, "history-item");
      item.append(node("h4", t("Corrected upload")), badge(replacement.outcome), node("p", t("Previous job {previous} → New job {current} · {date}", { previous: short(replacement.previous_job_id), current: short(replacement.job_id), date: date(replacement.created_at) }), "small"));
      item.append(rawDetails("Input history and verification reference", replacement));
      if (replacement.outcome === "unknown") item.append(node("p", t("Processing outcome is unknown. Do not upload again; engineering must reconcile this attempt."), "context-note"));
      return item;
    }));
    renderActions(); renderVerification(); renderEvidence();
    $("review-history").replaceChildren();
    if (!feedback.length) $("review-history").append(node("p", t("No operator reviews recorded."), "muted small"));
    for (const review of feedback) {
      const item = node("article", undefined, "history-item");
      item.append(node("h4", `${human(review.verdict)} · ${review.operator}`), node("small", `${date(review.created_at)} · ${human(review.disposition)}`), node("p", review.summary), node("p", t("Reason: {value}", { value: review.reason })));
      if (review.handoff_target) item.append(node("p", t("Handoff target: {value}", { value: review.handoff_target })));
      if (review.customer_reply_draft) {
        item.append(rawDetails("Saved customer reply draft", review.customer_reply_draft));
        const copy = node("button", t("Copy saved draft"), "quiet");
        copy.addEventListener("click", async () => { try { await navigator.clipboard.writeText(review.customer_reply_draft); notice("Saved draft copied. No message was sent."); } catch { notice("Copy is unavailable in this browser. Open the saved draft and select its text.", true); } });
        item.append(copy);
      }
      $("review-history").append(item);
    }
    if (detail.feedback_count > feedback.length) $("review-history").append(node("p", t("Showing the latest {shown} of {total} reviews. Older reviews remain stored.", { shown: num(feedback.length), total: num(detail.feedback_count) }), "muted small"));
    $("attempt-history").replaceChildren(...detail.attempts.map((attempt) => {
      const item = node("div", undefined, "attempt-row");
      item.append(node("span", t("Attempt {number} · {date}", { number: num(attempt.number), date: date(attempt.queued_at) })), badge(attempt.state)); return item;
    }));
    $("run-history").replaceChildren(...investigations.map((run) => {
      const item = node("p", `${run.is_current ? t("Current input") : t("Historical input")} · ${short(run.run_id)} · ${human(run.state)} · ${run.model} · ${date(run.created_at)}`, "small"); return item;
    }), node("p", t("Showing {shown} of {total} runs.", { shown: num(investigations.length), total: num(detail.investigation_count) }), "muted small"));
    $("updated").textContent = t("Updated {time} · Refreshes every 5 seconds while this tab is visible", { time: new Date().toLocaleTimeString(locale.pack.format_locale) });
    updateButtons();
    if (reviewContext) $("review-context").textContent = t("Reviewing ticket v{ticket}, job v{job}.", { ticket: num(reviewContext.ticketVersion), job: num(reviewContext.jobVersion) }) + (reviewContext.ticketVersion !== ticket.version || reviewContext.jobVersion !== job.version ? " " + t("This case changed. Your draft is preserved; load current context after reviewing the changes.") : "");
    $("evidence-summary").textContent = t("{total} stored observations", { total: num(evidence.total) });
    renderPilot(); updateSampleLink();
  }

  function writeButton(label: string, className: string, handler: () => void) {
    const button = node("button", t(label), className); button.dataset.write = "true";
    button.addEventListener("click", handler); button.disabled = busy || contractFaults.size > 0; return button;
  }

  function renderActions() {
    if (!detail) return;
    actionsRenderedAt = Date.now();
    const list = $("actions"); list.replaceChildren();
    if (!detail.actions.length) { list.append(node("p", t("No recovery action proposed. A finding or handoff does not dispatch work."), "muted")); return; }
    for (const action of detail.actions) {
      const card = node("article", undefined, "action-card");
      const title = node("div", undefined, "action-title"); title.append(node("strong", t("Retry report job")), badge(action.state));
      card.append(title, node("p", action.reason), node("p", t("Job v{version} · Proposal expires {date}", { version: num(action.expected_job_version), date: date(action.expires_at) }), "action-meta"));
      const citations = node("div", undefined, "evidence-links");
      for (const id of action.evidence_ids) {
        const link = node("button", t("Evidence {id}", { id: short(id) }));
        link.addEventListener("click", () => findEvidence(id).catch(report)); citations.append(link);
      }
      card.append(citations);
      const expired = new Date(action.expires_at) <= new Date();
      if (action.state === "pending_approval" && !expired) {
        const label = node("label", t("Review comment (optional)"));
        const input = node("input"); input.id = `comment-${action.action_id}`; input.maxLength = 1000;
        input.value = approvalComments.get(action.action_id) || "";
        label.htmlFor = input.id;
        input.addEventListener("input", () => approvalComments.set(action.action_id, input.value));
        const controls = node("div", undefined, "panel-actions");
        for (const [decision, text, style] of [["approve", "Approve retry", "primary"], ["reject", "Reject proposal", "danger"]] as const) {
          controls.append(writeButton(text, style, () => operation(async () => {
            await api(`/api/tickets/${selected}/actions/${action.action_id}/review/`, { method: "POST", body: { decision, request_hash: action.request_hash, expected_job_version: action.expected_job_version, comment: approvalComments.get(action.action_id) || "" } });
          }, decision === "approve" ? "Approval saved. Review the authorization, then execute when ready." : "Proposal rejected. No retry was dispatched.")));
        }
        card.append(label, input, controls);
      } else if (action.state === "pending_approval" && expired) card.append(node("p", t("Proposal expired. A fresh investigation is required before approval."), "context-note"));
      if (action.approval) card.append(node("p", t("{decision} recorded · Approval expires {date}", { decision: human(action.approval.decision), date: date(action.approval.expires_at) }) + (action.approval.comment ? ` · ${action.approval.comment}` : ""), "small"));
      if (action.state === "authorized" && action.approval) {
        const button = writeButton("Execute approved retry", "primary", () => operation(async () => {
          await api(`/api/tickets/${selected}/actions/${action.action_id}/execute/`, { method: "POST", body: { request_hash: action.request_hash } });
        }, "Recovery accepted. Follow the execution and verification below."));
        if (new Date(action.approval.expires_at) <= new Date()) { button.disabled = true; button.dataset.expired = "true"; card.append(node("p", t("Approval expired. Obtain a fresh proposal."), "context-note")); }
        card.append(button);
      }
      if (action.error_code) card.append(node("p", human(action.error_code), "context-note"));
      if (action.execution) {
        card.append(node("p", t("Execution {id} · Dispatch {state} · Deadline {date}", { id: short(action.execution.execution_id), state: human(action.execution.dispatch.state), date: date(action.execution.deadline_at) }), "small"));
        if (action.execution.result) card.append(rawDetails("Execution result and verification proof", action.execution.result));
        if (action.state === "unknown") card.append(node("p", t("The execution outcome is unknown. Hand this case to engineering for reconciliation; do not submit another retry."), "context-note"));
      }
      list.append(card);
    }
  }

  function renderVerification() {
    if (!detail) return;
    const host = $("verification"), proof = detail.verification;
    host.replaceChildren();
    if (!proof) { host.append(node("p", t("No report verification recorded for the current job version."), "muted small")); return; }
    const item = node("div", undefined, `proof${proof.passed ? "" : " failed"}`);
    item.append(node("strong", proof.passed ? t("Report verified by the backend") : t("Report verification did not pass")), node("p", t("{date} · Verification {id}", { date: date(proof.created_at), id: short(proof.verification_id) }), "small"), rawDetails("Verification checks", proof.checks));
    if (proof.passed && detail.report_summary) item.append(node("p", t("{rows} rows · Total amount {amount}", { rows: num(detail.report_summary.row_count), amount: locale.decimal(detail.report_summary.total_amount) })));
    if (proof.passed && detail.ticket.state !== "resolved") item.append(node("p", t("Report verification is available. The ticket remains in its current workflow state."), "small"));
    host.append(item);
  }

  function renderEvidence() {
    if (!detail) return;
    const page = detail.evidence;
    const jobVersion = detail.job.version;
    $("evidence-list").replaceChildren(...page.results.map((evidence) => {
      const item = node("details", undefined, "evidence-row"); item.id = `evidence-${evidence.id}`;
      const summary = node("summary", human(evidence.tool_name));
      if (evidence.job_version !== jobVersion) summary.append(node("span", t("Historical"), "badge warn"));
      item.append(summary, node("p", t("{id} · Job v{version} · {date} · {source}", { id: short(evidence.id), version: num(evidence.job_version), date: date(evidence.created_at), source: evidence.run_id ? t("Run {id}", { id: short(evidence.run_id) }) : t("Operator observation") }), "evidence-meta"), node("pre", JSON.stringify(evidence.observation, null, 2)));
      item.open = openEvidence.has(evidence.id);
      item.addEventListener("toggle", () => { if (item.isConnected) { if (item.open) openEvidence.add(evidence.id); else openEvidence.delete(evidence.id); } });
      return item;
    }));
    if (!page.results.length) $("evidence-list").append(node("p", t("No stored evidence yet. Collect current evidence to get started."), "muted"));
    $("evidence-prev").disabled = page.offset === 0;
    $("evidence-next").disabled = page.offset + page.limit >= page.total;
  }

  async function findEvidence(id: string) {
    const ticket = selected;
    const sequence = ++detailSequence;
    const result = await api(`/api/operator/tickets/${ticket}/?focus=${encodeURIComponent(id)}`, {}, detailSchema);
    if (selected !== ticket || sequence !== detailSequence) return;
    acceptContract(detailSchema);
    evidenceOffset = result.evidence.offset; detail = result; openEvidence.add(id); renderDetail();
    const item = detailsElement(`evidence-${id}`); item.open = true; item.classList.add("evidence-highlight"); item.scrollIntoView({ block: "center" });
  }

  function updateButtons() {
    if (!detail) return;
    const blocked = busy || contractFaults.size > 0;
    const activeRun = detail.investigations.some((run) => ["pending", "running"].includes(run.state));
    const activeExecution = detail.actions.some((action) => action.execution && !action.execution.finished_at);
    $("investigate").disabled = blocked || !identity?.model_configured || activeRun || activeExecution || detail.replacement_pending;
    $("investigate").title = identity?.model_configured ? t("Uses the configured model API and budget") : t("No model is configured; no model API requests will be made");
    $("observe").disabled = blocked; $("verify").disabled = blocked;
    $("save-review").disabled = blocked || activeRun || activeExecution || detail.replacement_pending;
    $("upload-replacement").disabled = blocked || activeRun || activeExecution || detail.replacement_pending;
    $("language").disabled = busy;
    $("csv-locale").disabled = busy || detail.replacement_pending;
    $("download-report").hidden = !detail.verification?.passed;
    $("download-report").disabled = blocked;
    $("replacement-file").disabled = busy || detail.replacement_pending;
    $("save-pilot").disabled = blocked || !pilot || pilot.feedback_submitted || selected !== pilot.ticket_id;
    $("reset-pilot").disabled = busy;
    $("open-pilot").disabled = busy;
    $("reset-review").disabled = busy;
    for (const button of document.querySelectorAll<HTMLButtonElement>("[data-write]")) button.disabled = blocked || button.dataset.expired === "true";
  }

  function syncReviewFields() {
    const handoff = $("verdict").value === "handoff";
    $("target-field").hidden = !handoff;
    $("handoff-target").required = handoff;
    if (handoff) $("disposition").value = "escalated";
    if ($("verdict").value === "accept") $("disposition").value = "keep";
    $("disposition").disabled = $("verdict").value !== "correct";
  }

  function resetReview() {
    if (!detail || !selected) return;
    const latest = detail.investigations.find((run) => run.is_current), result = latest?.result?.investigation_result;
    reviewContext = { ticketId: selected, ticketVersion: detail.ticket.version, jobVersion: detail.job.version, runId: latest?.run_id || null };
    reviewRequest = null;
    $("review-form").reset();
    $("review-summary").value = result?.summary || "";
    $("reply-draft").value = result?.customer_reply_draft || "";
    $("review-context").textContent = t("Reviewing ticket v{ticket}, job v{job}.", { ticket: num(reviewContext.ticketVersion), job: num(reviewContext.jobVersion) });
    syncReviewFields();
  }

  async function operation(action: () => Promise<void>, message: string) {
    if (busy || !token || contractFaults.size > 0) return;
    const session = epoch, ticket = selected;
    busy = true; updateButtons(); renderQueue();
    try {
      await action();
      if (epoch !== session) return;
      if (selected === ticket) await loadDetail();
      await Promise.all([loadQueue(), loadPilot()]); notice(message);
    } catch (error) {
      report(error);
      if (epoch === session && selected === ticket) { try { await loadDetail(); } catch (refreshError) { report(refreshError); } }
    } finally {
      if (epoch === session) { busy = false; updateButtons(); renderQueue(); }
    }
  }

  async function loadPilot() {
    if (!identity?.self_pilot_id) return;
    const sequence = ++pilotSequence;
    const result = await api(`/api/operator/pilots/${identity.self_pilot_id}/`, {}, pilotSchema);
    if (sequence !== pilotSequence) return;
    acceptContract(pilotSchema);
    pilot = result; renderPilot();
  }

  function renderPilot() {
    $("pilot-panel").hidden = !pilot;
    if (!pilot || !identity) return;
    $("pilot-description").textContent = t("{kind} · Authored sample · {mode} execution · Release {release}. This does not measure model quality or external-user adoption.", { kind: t(pilot.collection_method === "automated_acceptance" ? "Automated acceptance fixture" : "Maintainer self-test"), mode: human(identity.execution_mode), release: short(pilot.release_id) });
    const measured = pilot.measurements;
    $("pilot-progress").textContent = t("{uploads} corrected uploads · {verified} verified corrections · {reviews} of your current-input reviews · {calls} model calls. Elapsed time includes idle time.", { uploads: num(measured.replacement_uploads), verified: num(measured.verified_replacements), reviews: num(measured.participant_reviews), calls: num(measured.model_calls) });
    $("pilot-form").hidden = pilot.feedback_submitted;
    $("pilot-result").hidden = !pilot.feedback_submitted;
    if (pilot.feedback_submitted && pilot.clarity_rating !== null) $("pilot-result").replaceChildren(node("p", t("Feedback recorded: {outcome} · Clarity {rating}/5.", { outcome: human(pilot.outcome), rating: num(pilot.clarity_rating) }), "finding-summary"), node("p", pilot.feedback_notes));
    if (!pilotContext && detail && selected === pilot.ticket_id) resetPilotContext();
    if (pilotContext) $("pilot-context").textContent = t("Feedback context: ticket v{ticket}, job v{job}.", { ticket: num(pilotContext.expected_ticket_version), job: num(pilotContext.expected_job_version) }) + (detail && selected === pilot.ticket_id && detail.ticket.version !== pilotContext.expected_ticket_version ? " " + t("The case changed. Load current feedback context before submitting.") : "");
    if (detail) updateButtons();
  }

  function resetPilotContext() {
    if (!pilot || !detail || selected !== pilot.ticket_id) return;
    pilotContext = { expected_job_id: detail.job.job_id, expected_ticket_version: detail.ticket.version, expected_job_version: detail.job.version };
    pilotRequest = null;
  }

  function updateSampleLink() {
    $("sample-download").href = `/api/samples/${$("csv-locale").value || locale.pack.language}/`;
  }

  function applyStaticLanguage() {
    const expanded = [...document.querySelectorAll<HTMLDetailsElement>("details[open]")];
    document.documentElement.lang = locale.pack.language;
    document.documentElement.dir = locale.pack.direction;
    for (const input of document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>("input,textarea,select")) input.setCustomValidity("");
    for (const item of document.querySelectorAll<HTMLElement>("[data-i18n]")) item.textContent = t(item.dataset.i18n || "");
    for (const attr of ["placeholder", "aria-label"]) {
      for (const item of document.querySelectorAll(`[data-i18n-${attr}]`)) item.setAttribute(attr, t(item.getAttribute(`data-i18n-${attr}`) || ""));
    }
    for (const option of $("state-filter").options) option.textContent = option.value === "all" ? t("All states") : human(option.value);
    if (identity) {
      $("environment").textContent = t(identity.simulator_enabled ? "SIMULATOR" : "OPERATOR");
      $("model-status").textContent = t(identity.model_configured ? "AI investigation uses the configured model API." : "Model API disabled · Evidence and human review are available.");
      renderMetrics(); renderQueueSummary(); renderQueue();
    }
    if (detail) renderDetail();
    for (const item of expanded) { if (item.isConnected) item.open = true; }
    renderPilot();
  }

  $("language").addEventListener("change", async () => {
    const previous = locale.pack.language, language = $("language").value;
    $("language").disabled = true;
    try {
      const response = await fetch(`/api/i18n/${language}/`, { credentials: "omit", cache: "no-store" });
      if (!response.ok) throw new Error("Language could not be loaded. Try again.");
      const pack = decode(catalogSchema, await response.json());
      if (pack.language !== language || !pack.messages) throw new Error("Language could not be loaded. Try again.");
      locale.setPack(pack); applyStaticLanguage();
      const url = new URL(location.href); url.searchParams.set("lang", language); history.replaceState(null, "", url);
      queueSignature = "";
      if (token) await Promise.all([loadQueue(), loadDetail(), loadPilot()]);
      notice("Language changed. Your drafts and selected file are preserved.");
    } catch (error) { $("language").value = locale.pack.language || previous; report(error); }
    finally { $("language").disabled = busy; }
  });

  $("download-report").addEventListener("click", () => operation(async () => {
    if (!detail) return;
    const response = await fetch(`/api/jobs/${detail.job.job_id}/report.csv`, { credentials: "omit", cache: "no-store", signal: controller.signal, headers: { Authorization: `Token ${token}`, "Accept-Language": locale.pack.language } });
    if (!response.ok) throw new Error(t("Report download failed."));
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a"); link.href = url; link.download = `report-${locale.pack.language}.csv`; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }, ""));

  document.addEventListener("invalid", (event) => {
    if (event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement || event.target instanceof HTMLTextAreaElement) event.target.setCustomValidity(t(event.target.validity.valueMissing ? "This field is required." : "Please check this value."));
  }, true);
  for (const name of ["input", "change"]) document.addEventListener(name, (event) => {
    if (event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement || event.target instanceof HTMLTextAreaElement) event.target.setCustomValidity("");
  });

  for (const state of states) { const option = node("option", human(state)); option.value = state; $("state-filter").append(option); }
  $("connect-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const candidate = $("token").value.trim();
    if (!candidate) return;
    disconnect(); token = candidate; $("token").value = ""; $("connect").disabled = true;
    const session = epoch;
    try {
      identity = await api("/api/operator/me/", {}, identitySchema);
      acceptContract(identitySchema);
      $("identity").textContent = `${identity.username} · ${identity.organization}`;
      $("environment").textContent = t(identity.simulator_enabled ? "SIMULATOR" : "OPERATOR");
      $("environment").hidden = false; $("disconnect").hidden = false;
      $("access").hidden = true; $("workspace").hidden = false;
      $("model-status").textContent = t(identity.model_configured ? "AI investigation uses the configured model API." : "Model API disabled · Evidence and human review are available.");
      notice(""); queueOffset = 0; filterState = "all"; filterQuery = "";
      $("filter-form").reset(); await loadQueue();
      if (queueRows[0]) await selectCase(queueRows[0].ticket_id);
      await loadPilot();
    } catch (error) { if (epoch === session) { disconnect(); report(error); } else if (error instanceof ApiError && error.code === "UNAUTHENTICATED") report(error); }
    finally { if (epoch === session) $("connect").disabled = false; }
  });
  $("disconnect").addEventListener("click", () => { disconnect(); notice("Disconnected. Operator data and token cleared from this tab."); });
  $("filter-form").addEventListener("submit", (event) => { event.preventDefault(); queueOffset = 0; filterState = $("state-filter").value; filterQuery = $("search").value.trim(); loadQueue().catch(report); });
  $("queue-prev").addEventListener("click", () => { queueOffset = Math.max(0, queueOffset - 25); loadQueue().catch(report); });
  $("queue-next").addEventListener("click", () => { queueOffset += 25; loadQueue().catch(report); });
  $("refresh-queue").addEventListener("click", () => loadQueue().catch(report));
  $("refresh-case").addEventListener("click", () => loadDetail().catch(report));
  $("evidence-prev").addEventListener("click", () => { evidenceOffset = Math.max(0, evidenceOffset - 20); loadDetail().catch(report); });
  $("evidence-next").addEventListener("click", () => { evidenceOffset += 20; loadDetail().catch(report); });
  $("investigate").addEventListener("click", () => operation(async () => { await api(`/api/tickets/${selected}/investigations/`, { method: "POST", body: {} }); }, "Investigation requested. Its progress and evidence will appear here."));
  $("observe").addEventListener("click", () => operation(async () => {
    if (!detail || !selected) return;
    const id = selected, jobId = detail.job.job_id, failure = detail.job.failure_code;
    await api(`/api/tickets/${id}/tools/get_job/`, { method: "POST", body: { job_id: jobId } });
    await api(`/api/tickets/${id}/tools/get_job_events/`, { method: "POST", body: { job_id: jobId } });
    await api(`/api/tickets/${id}/tools/search_runbooks/`, { method: "POST", body: { failure_code: failure || "QUEUE_DELAY" } });
    evidenceOffset = 0;
  }, "Current job, event, and runbook evidence collected. No model request was made."));
  $("verify").addEventListener("click", () => operation(async () => { if (!detail) return; await api(`/api/tickets/${selected}/tools/inspect_report/`, { method: "POST", body: { job_id: detail.job.job_id } }); evidenceOffset = 0; }, "Backend report verification recorded. Review its checks below."));
  $("reset-review").addEventListener("click", resetReview);
  $("verdict").addEventListener("change", syncReviewFields);
  $("review-form").addEventListener("input", () => { reviewRequest = null; });
  $("review-form").addEventListener("change", () => { reviewRequest = null; });
  $("review-form").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!reviewContext || reviewContext.ticketId !== selected) return;
    if (!reviewRequest) reviewRequest = {
      request_id: crypto.randomUUID(), expected_ticket_version: reviewContext.ticketVersion,
      expected_job_version: reviewContext.jobVersion, run_id: reviewContext.runId,
      verdict: $("verdict").value, disposition: $("disposition").value,
      summary: $("review-summary").value.trim(), reason: $("review-reason").value.trim(),
      customer_reply_draft: $("reply-draft").value.trim(), handoff_target: $("handoff-target").value.trim(),
    };
    const request = reviewRequest, ticketId = selected;
    operation(async () => { await api(`/api/operator/tickets/${ticketId}/feedback/`, { method: "POST", body: request }); }, "Review saved to case history. No customer message or external handoff was sent.");
  });
  $("replacement-file").addEventListener("change", () => { replacementRequest = null; });
  $("csv-locale").addEventListener("change", () => { replacementRequest = null; updateSampleLink(); });
  $("replacement-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const file = $("replacement-file").files?.[0];
    if (!file || !detail || !identity) return;
    if (file.size > identity.csv_max_bytes) { notice("The file exceeds the CSV upload limit. Choose a smaller file.", true); return; }
    if (!replacementRequest) {
      replacementRequest = new FormData();
      for (const [key, value] of Object.entries({ request_id: crypto.randomUUID(), expected_job_id: detail.job.job_id, expected_ticket_version: detail.ticket.version, expected_job_version: detail.job.version })) replacementRequest.append(key, String(value));
      replacementRequest.append("file", file);
      replacementRequest.append("csv_locale", $("csv-locale").value);
    }
    const request = replacementRequest, ticketId = selected;
    operation(async () => {
      await api(`/api/tickets/${ticketId}/replacements/`, { method: "POST", body: request });
      replacementRequest = null; $("replacement-form").reset(); reviewContext = null; reviewRequest = null;
      $("review-form").reset();
    }, "Corrected upload accepted. Follow processing and independent report verification in this case.");
  });
  $("open-pilot").addEventListener("click", () => { if (pilot && !busy) selectCase(pilot.ticket_id).catch(report); });
  $("reset-pilot").addEventListener("click", async () => { try { await loadDetail(); resetPilotContext(); renderPilot(); } catch (error) { report(error); } });
  $("pilot-form").addEventListener("input", () => { pilotRequest = null; });
  $("pilot-form").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!pilotContext || !pilot || selected !== pilot.ticket_id) return;
    if (!pilotRequest) pilotRequest = { request_id: crypto.randomUUID(), ...pilotContext, outcome: $("pilot-outcome").value, clarity_rating: Number($("pilot-rating").value), notes: $("pilot-notes").value.trim() };
    const request = pilotRequest, sessionId = pilot.session_id;
    operation(async () => { await api(`/api/operator/pilots/${sessionId}/`, { method: "POST", body: request }); }, "Your self-test feedback was recorded.");
  });
  applyStaticLanguage();
  $("connect").disabled = false;
  setInterval(() => {
    if (!token || busy || document.hidden) return;
    Promise.all([loadQueue(), loadDetail(), loadPilot()]).catch(report);
  }, 5000);
})();
