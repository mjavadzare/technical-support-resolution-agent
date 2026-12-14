"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const states = ["open", "investigating", "awaiting_approval", "executing", "verifying", "waiting_on_customer", "resolved", "escalated"];
  const human = (value) => String(value ?? "Unknown").replaceAll("_", " ");
  const short = (value) => String(value ?? "").slice(0, 8);
  const date = (value) => value ? new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "Pending";
  const node = (tag, text, className) => {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (className) item.className = className;
    return item;
  };
  const badge = (state) => node("span", human(state), `badge ${["resolved", "succeeded", "authorized"].includes(state) ? "good" : ["failed", "escalated", "unknown", "invalidated"].includes(state) ? "bad" : ["pending_approval", "awaiting_approval", "waiting_on_customer", "expired"].includes(state) ? "warn" : "live"}`);
  const errorMessages = {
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
    REPLACEMENT_LIMIT: "This case has reached its correction limit. Record the issue and ask engineering to review it.",
  };
  let token = "", epoch = 0, controller = new AbortController(), identity = null;
  let selected = null, detail = null, detailSequence = 0, queueSequence = 0;
  let queueOffset = 0, evidenceOffset = 0, queueTotal = 0, busy = false;
  let queueRows = [], reviewContext = null, reviewRequest = null, noticeTimer;
  let filterState = "all", filterQuery = "";
  let queueSignature = "", actionsRenderedAt = 0;
  let replacementRequest = null, pilot = null, pilotContext = null, pilotRequest = null, pilotSequence = 0;
  const approvalComments = new Map(), openEvidence = new Set();

  function notice(message, error = false) {
    clearTimeout(noticeTimer);
    $("notice").textContent = message;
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
    replacementRequest = null; pilot = null; pilotContext = null; pilotRequest = null;
    approvalComments.clear(); openEvidence.clear();
    $("token").value = "";
    $("connect").disabled = false;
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

  async function api(path, { method = "GET", body } = {}) {
    const session = epoch;
    const multipart = body instanceof FormData;
    const response = await fetch(path, {
      method, credentials: "omit", cache: "no-store", signal: controller.signal,
      headers: { Accept: "application/json", Authorization: `Token ${token}`, ...(body === undefined || multipart ? {} : { "Content-Type": "application/json" }) },
      ...(body === undefined ? {} : { body: multipart ? body : JSON.stringify(body) }),
    });
    if (session !== epoch) throw new DOMException("Session changed", "AbortError");
    const data = await response.json();
    if (session !== epoch) throw new DOMException("Session changed", "AbortError");
    if (!response.ok) {
      const code = data.error?.code || "REQUEST_FAILED";
      if (response.status === 401) disconnect();
      const error = new Error(errorMessages[code] || `The request could not be completed (${human(code)}). Refresh the case and review its current state.`);
      error.code = code;
      throw error;
    }
    return data;
  }

  function report(error) {
    if (error.name !== "AbortError") notice(error.message || "Connection failed. Check the service and refresh.", true);
  }

  async function loadQueue() {
    const sequence = ++queueSequence;
    const query = new URLSearchParams({ state: filterState, q: filterQuery, offset: queueOffset, limit: 25 });
    const result = await api(`/api/operator/tickets/?${query}`);
    if (sequence !== queueSequence) return;
    const signature = JSON.stringify(result);
    if (signature === queueSignature) return;
    queueSignature = signature;
    queueRows = result.results; queueTotal = result.total;
    $("metrics").replaceChildren(...[
      [Object.values(result.counts).reduce((a, b) => a + b, 0), "Total cases"],
      [result.counts.awaiting_approval || 0, "Awaiting approval"],
      [result.counts.resolved || 0, "Verified resolutions"],
    ].map(([value, title]) => { const item = node("div", undefined, "metric"); item.append(node("span", title), node("strong", value)); return item; }));
    $("queue-summary").textContent = queueTotal ? `${queueOffset + 1}–${queueOffset + queueRows.length} of ${queueTotal} matching cases` : "No matching cases. Try another filter.";
    renderQueue();
    $("queue-prev").disabled = queueOffset === 0;
    $("queue-next").disabled = queueOffset + 25 >= queueTotal;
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

  async function selectCase(id) {
    selected = id; detail = null; evidenceOffset = 0; reviewContext = null; reviewRequest = null;
    approvalComments.clear(); openEvidence.clear();
    replacementRequest = null; $("replacement-form").reset();
    $("case-detail").hidden = true; $("empty-case").hidden = false;
    $("empty-case").replaceChildren(node("p", "Loading case…", "muted"));
    renderQueue();
    await loadDetail();
    if (selected === id && detail) { resetReview(); $("case-title").focus({ preventScroll: true }); }
  }

  async function loadDetail() {
    if (!selected) return;
    const id = selected, sequence = ++detailSequence;
    const result = await api(`/api/operator/tickets/${id}/?offset=${evidenceOffset}`);
    if (selected !== id || sequence !== detailSequence) return;
    if (JSON.stringify(result) === JSON.stringify(detail)) {
      const now = Date.now();
      if (detail.actions.some((action) => {
        const deadline = new Date(action.state === "authorized" ? action.approval?.expires_at : action.expires_at).getTime();
        return ["authorized", "pending_approval"].includes(action.state) && deadline > actionsRenderedAt && deadline <= now;
      })) { renderActions(); updateButtons(); }
      $("updated").textContent = `Updated ${new Date().toLocaleTimeString()} · Refreshes every 5 seconds while this tab is visible`;
      return;
    }
    detail = result;
    renderDetail();
    if (!reviewContext) resetReview();
  }

  function fact(label, value) {
    const item = node("div", undefined, "fact"); item.append(node("span", label), node("strong", value)); return item;
  }

  function rawDetails(label, data) {
    const item = node("details"); item.append(node("summary", label), node("pre", JSON.stringify(data, null, 2))); return item;
  }

  function renderDetail() {
    const { ticket, job, investigations, evidence, feedback } = detail;
    const latest = investigations.find((run) => run.is_current), result = latest?.result?.investigation_result;
    $("empty-case").hidden = true; $("case-detail").hidden = false;
    $("ticket-reference").textContent = `CASE ${short(ticket.ticket_id)}`;
    $("case-title").textContent = ticket.message;
    $("case-meta").textContent = `${ticket.requester} · Opened ${date(ticket.created_at)} · Ticket v${ticket.version}`;
    $("ticket-state").replaceChildren(badge(ticket.state));
    const finding = $("finding"); finding.replaceChildren();
    if (latest) {
      const source = node("div", undefined, "source-label");
      source.append(badge(latest.state), node("span", latest.synthetic ? "Synthetic control-plane fixture · zero model requests" : latest.model, "muted small"));
      finding.append(source);
      if (result) {
        finding.append(node("p", result.summary, "finding-summary"));
        finding.append(node("p", `Uncertainty: ${result.uncertainty}`, "context-note"));
        finding.append(node("p", `Recorded outcome: ${human(result.outcome)} · Job v${result.job_version}`, "muted small"));
        if (result.job_version !== job.version) finding.append(node("p", "Historical finding: the job has changed since this investigation.", "context-note"));
      } else {
        finding.append(node("p", latest.error_code ? human(latest.error_code) : latest.state === "paused" ? "Processing is still within its waiting window." : "Waiting for an investigation result.", "muted"));
      }
      if (latest.dispatch_error) finding.append(node("p", "The investigation is waiting for dispatch. Check worker and broker recovery.", "context-note"));
      finding.append(node("p", `${latest.tool_calls} tool calls · ${latest.usage.calls} model calls · Input tokens: ${latest.usage.input_tokens ?? "unmeasured"} · Output tokens: ${latest.usage.output_tokens ?? "unmeasured"}`, "muted small"));
    } else finding.append(node("p", "No investigation yet. Collect the current evidence to review this case without a model call.", "muted"));
    $("job-facts").replaceChildren(fact("Job status", human(job.state)), fact("Current attempt", job.attempt_number || "None"), fact("Job version", job.version), fact("Failure", job.failure_code ? human(job.failure_code) : "None"), fact("Input SHA-256", short(job.input_sha256)), fact("Environment", job.simulated ? "Simulated fault" : "No injected fault"));
    $("validation-errors").replaceChildren();
    if (job.validation_errors.length) $("validation-errors").append(rawDetails("CSV validation errors", job.validation_errors));
    $("replacement-panel").hidden = ticket.state !== "waiting_on_customer" || job.failure_code !== "INPUT_VALIDATION_FAILED";
    $("replacement-context").textContent = `Current input ${short(job.input_sha256)} · Maximum ${Math.floor(identity.csv_max_bytes / 1024)} KiB. A failed connection can be retried with the same file and request.`;
    $("replacement-history").replaceChildren(...detail.replacements.map((replacement) => {
      const item = node("article", undefined, "history-item");
      item.append(node("h4", "Corrected upload"), badge(replacement.outcome), node("p", `Previous job ${short(replacement.previous_job_id)} → New job ${short(replacement.job_id)} · ${date(replacement.created_at)}`, "small"));
      item.append(rawDetails("Input history and verification reference", replacement));
      if (replacement.outcome === "unknown") item.append(node("p", "Processing outcome is unknown. Do not upload again; engineering must reconcile this attempt.", "context-note"));
      return item;
    }));
    renderActions(); renderVerification(); renderEvidence();
    $("review-history").replaceChildren();
    if (!feedback.length) $("review-history").append(node("p", "No operator reviews recorded.", "muted small"));
    for (const review of feedback) {
      const item = node("article", undefined, "history-item");
      item.append(node("h4", `${human(review.verdict)} · ${review.operator}`), node("small", `${date(review.created_at)} · ${human(review.disposition)}`), node("p", review.summary), node("p", `Reason: ${review.reason}`));
      if (review.handoff_target) item.append(node("p", `Handoff target: ${review.handoff_target}`));
      if (review.customer_reply_draft) {
        item.append(rawDetails("Saved customer reply draft", review.customer_reply_draft));
        const copy = node("button", "Copy saved draft", "quiet");
        copy.addEventListener("click", async () => { try { await navigator.clipboard.writeText(review.customer_reply_draft); notice("Saved draft copied. No message was sent."); } catch { notice("Copy is unavailable in this browser. Open the saved draft and select its text.", true); } });
        item.append(copy);
      }
      $("review-history").append(item);
    }
    if (detail.feedback_count > feedback.length) $("review-history").append(node("p", `Showing the latest ${feedback.length} of ${detail.feedback_count} reviews. Older reviews remain stored.`, "muted small"));
    $("attempt-history").replaceChildren(...detail.attempts.map((attempt) => {
      const item = node("div", undefined, "attempt-row");
      item.append(node("span", `Attempt ${attempt.number} · ${date(attempt.queued_at)}`), badge(attempt.state)); return item;
    }));
    $("run-history").replaceChildren(...investigations.map((run) => {
      const item = node("p", `${run.is_current ? "Current input" : "Historical input"} · ${short(run.run_id)} · ${human(run.state)} · ${run.model} · ${date(run.created_at)}`, "small"); return item;
    }), node("p", `Showing ${investigations.length} of ${detail.investigation_count} runs.`, "muted small"));
    $("updated").textContent = `Updated ${new Date().toLocaleTimeString()} · Refreshes every 5 seconds while this tab is visible`;
    updateButtons();
    if (reviewContext) $("review-context").textContent = `Reviewing ticket v${reviewContext.ticketVersion}, job v${reviewContext.jobVersion}.${reviewContext.ticketVersion !== ticket.version || reviewContext.jobVersion !== job.version ? " This case changed. Your draft is preserved; load current context after reviewing the changes." : ""}`;
    $("evidence-summary").textContent = `${evidence.total} stored observations`;
    renderPilot();
  }

  function writeButton(label, className, handler) {
    const button = node("button", label, className); button.dataset.write = "true";
    button.addEventListener("click", handler); button.disabled = busy; return button;
  }

  function renderActions() {
    actionsRenderedAt = Date.now();
    const list = $("actions"); list.replaceChildren();
    if (!detail.actions.length) { list.append(node("p", "No recovery action proposed. A finding or handoff does not dispatch work.", "muted")); return; }
    for (const action of detail.actions) {
      const card = node("article", undefined, "action-card");
      const title = node("div", undefined, "action-title"); title.append(node("strong", "Retry report job"), badge(action.state));
      card.append(title, node("p", action.reason), node("p", `Job v${action.expected_job_version} · Proposal expires ${date(action.expires_at)}`, "action-meta"));
      const citations = node("div", undefined, "evidence-links");
      for (const id of action.evidence_ids) {
        const link = node("button", `Evidence ${short(id)}`);
        link.addEventListener("click", () => findEvidence(id).catch(report)); citations.append(link);
      }
      card.append(citations);
      const expired = new Date(action.expires_at) <= new Date();
      if (action.state === "pending_approval" && !expired) {
        const label = node("label", "Review comment (optional)");
        const input = node("input"); input.id = `comment-${action.action_id}`; input.maxLength = 1000;
        input.value = approvalComments.get(action.action_id) || "";
        label.htmlFor = input.id;
        input.addEventListener("input", () => approvalComments.set(action.action_id, input.value));
        const controls = node("div", undefined, "panel-actions");
        for (const [decision, text, style] of [["approve", "Approve retry", "primary"], ["reject", "Reject proposal", "danger"]]) {
          controls.append(writeButton(text, style, () => operation(async () => {
            await api(`/api/tickets/${selected}/actions/${action.action_id}/review/`, { method: "POST", body: { decision, request_hash: action.request_hash, expected_job_version: action.expected_job_version, comment: approvalComments.get(action.action_id) || "" } });
          }, decision === "approve" ? "Approval saved. Review the authorization, then execute when ready." : "Proposal rejected. No retry was dispatched.")));
        }
        card.append(label, input, controls);
      } else if (action.state === "pending_approval" && expired) card.append(node("p", "Proposal expired. A fresh investigation is required before approval.", "context-note"));
      if (action.approval) card.append(node("p", `${human(action.approval.decision)} recorded · Approval expires ${date(action.approval.expires_at)}${action.approval.comment ? ` · ${action.approval.comment}` : ""}`, "small"));
      if (action.state === "authorized") {
        const button = writeButton("Execute approved retry", "primary", () => operation(async () => {
          await api(`/api/tickets/${selected}/actions/${action.action_id}/execute/`, { method: "POST", body: { request_hash: action.request_hash } });
        }, "Recovery accepted. Follow the execution and verification below."));
        if (new Date(action.approval?.expires_at) <= new Date()) { button.disabled = true; button.dataset.expired = "true"; card.append(node("p", "Approval expired. Obtain a fresh proposal.", "context-note")); }
        card.append(button);
      }
      if (action.error_code) card.append(node("p", human(action.error_code), "context-note"));
      if (action.execution) {
        card.append(node("p", `Execution ${short(action.execution.execution_id)} · Dispatch ${human(action.execution.dispatch.state)} · Deadline ${date(action.execution.deadline_at)}`, "small"));
        if (action.execution.result) card.append(rawDetails("Execution result and verification proof", action.execution.result));
        if (action.state === "unknown") card.append(node("p", "The execution outcome is unknown. Hand this case to engineering for reconciliation; do not submit another retry.", "context-note"));
      }
      list.append(card);
    }
  }

  function renderVerification() {
    const host = $("verification"), proof = detail.verification;
    host.replaceChildren();
    if (!proof) { host.append(node("p", "No report verification recorded for the current job version.", "muted small")); return; }
    const item = node("div", undefined, `proof${proof.passed ? "" : " failed"}`);
    item.append(node("strong", proof.passed ? "Report verified by the backend" : "Report verification did not pass"), node("p", `${date(proof.created_at)} · Verification ${short(proof.verification_id)}`, "small"), rawDetails("Verification checks", proof.checks));
    if (proof.passed && detail.ticket.state !== "resolved") item.append(node("p", "Report verification is available. The ticket remains in its current workflow state.", "small"));
    host.append(item);
  }

  function renderEvidence() {
    const page = detail.evidence;
    $("evidence-list").replaceChildren(...page.results.map((evidence) => {
      const item = node("details", undefined, "evidence-row"); item.id = `evidence-${evidence.id}`;
      const summary = node("summary", human(evidence.tool_name));
      if (evidence.job_version !== detail.job.version) summary.append(node("span", "Historical", "badge warn"));
      item.append(summary, node("p", `${short(evidence.id)} · Job v${evidence.job_version} · ${date(evidence.created_at)} · ${evidence.run_id ? `Run ${short(evidence.run_id)}` : "Operator observation"}`, "evidence-meta"), node("pre", JSON.stringify(evidence.observation, null, 2)));
      item.open = openEvidence.has(evidence.id);
      item.addEventListener("toggle", () => { if (item.isConnected) { if (item.open) openEvidence.add(evidence.id); else openEvidence.delete(evidence.id); } });
      return item;
    }));
    if (!page.results.length) $("evidence-list").append(node("p", "No stored evidence yet. Collect current evidence to get started.", "muted"));
    $("evidence-prev").disabled = page.offset === 0;
    $("evidence-next").disabled = page.offset + page.limit >= page.total;
  }

  async function findEvidence(id) {
    const ticket = selected;
    const sequence = ++detailSequence;
    const result = await api(`/api/operator/tickets/${ticket}/?focus=${encodeURIComponent(id)}`);
    if (selected !== ticket || sequence !== detailSequence) return;
    evidenceOffset = result.evidence.offset; detail = result; openEvidence.add(id); renderDetail();
    const item = $(`evidence-${id}`); item.open = true; item.classList.add("evidence-highlight"); item.scrollIntoView({ block: "center" });
  }

  function updateButtons() {
    if (!detail) return;
    const activeRun = detail.investigations.some((run) => ["pending", "running"].includes(run.state));
    const activeExecution = detail.actions.some((action) => action.execution && !action.execution.finished_at);
    $("investigate").disabled = busy || !identity?.model_configured || activeRun || activeExecution || detail.replacement_pending;
    $("investigate").title = identity?.model_configured ? "Uses the configured model API and budget" : "No model is configured; no model API requests will be made";
    $("observe").disabled = busy; $("verify").disabled = busy;
    $("save-review").disabled = busy || activeRun || activeExecution || detail.replacement_pending;
    $("upload-replacement").disabled = busy || activeRun || activeExecution || detail.replacement_pending;
    $("replacement-file").disabled = busy || detail.replacement_pending;
    $("save-pilot").disabled = busy || !pilot || pilot.feedback_submitted || selected !== pilot.ticket_id;
    $("reset-pilot").disabled = busy;
    $("open-pilot").disabled = busy;
    $("reset-review").disabled = busy;
    for (const button of document.querySelectorAll("[data-write]")) button.disabled = busy || button.dataset.expired === "true";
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
    if (!detail) return;
    const latest = detail.investigations.find((run) => run.is_current), result = latest?.result?.investigation_result;
    reviewContext = { ticketId: selected, ticketVersion: detail.ticket.version, jobVersion: detail.job.version, runId: latest?.run_id || null };
    reviewRequest = null;
    $("review-form").reset();
    $("review-summary").value = result?.summary || "";
    $("reply-draft").value = result?.customer_reply_draft || "";
    $("review-context").textContent = `Reviewing ticket v${reviewContext.ticketVersion}, job v${reviewContext.jobVersion}.`;
    syncReviewFields();
  }

  async function operation(action, message) {
    if (busy || !token) return;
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
    const result = await api(`/api/operator/pilots/${identity.self_pilot_id}/`);
    if (sequence !== pilotSequence) return;
    pilot = result; renderPilot();
  }

  function renderPilot() {
    $("pilot-panel").hidden = !pilot;
    if (!pilot) return;
    $("pilot-description").textContent = `${pilot.collection_method === "automated_acceptance" ? "Automated acceptance fixture" : "Maintainer self-test"} · Authored sample · ${human(identity.execution_mode)} execution · Release ${short(pilot.release_id)}. This does not measure model quality or external-user adoption.`;
    const measured = pilot.measurements;
    $("pilot-progress").textContent = `${measured.replacement_uploads} corrected uploads · ${measured.verified_replacements} verified corrections · ${measured.participant_reviews} of your current-input reviews · ${measured.model_calls} model calls. Elapsed time includes idle time.`;
    $("pilot-form").hidden = pilot.feedback_submitted;
    $("pilot-result").hidden = !pilot.feedback_submitted;
    if (pilot.feedback_submitted) $("pilot-result").replaceChildren(node("p", `Feedback recorded: ${human(pilot.outcome)} · Clarity ${pilot.clarity_rating}/5.`, "finding-summary"), node("p", pilot.feedback_notes));
    if (!pilotContext && detail && selected === pilot.ticket_id) resetPilotContext();
    if (pilotContext) $("pilot-context").textContent = `Feedback context: ticket v${pilotContext.expected_ticket_version}, job v${pilotContext.expected_job_version}.${detail && selected === pilot.ticket_id && detail.ticket.version !== pilotContext.expected_ticket_version ? " The case changed. Load current feedback context before submitting." : ""}`;
    if (detail) updateButtons();
  }

  function resetPilotContext() {
    if (!pilot || !detail || selected !== pilot.ticket_id) return;
    pilotContext = { expected_job_id: detail.job.job_id, expected_ticket_version: detail.ticket.version, expected_job_version: detail.job.version };
    pilotRequest = null;
  }

  for (const state of states) { const option = node("option", human(state)); option.value = state; $("state-filter").append(option); }
  $("connect-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const candidate = $("token").value.trim();
    if (!candidate) return;
    disconnect(); token = candidate; $("token").value = ""; $("connect").disabled = true;
    const session = epoch;
    try {
      identity = await api("/api/operator/me/");
      $("identity").textContent = `${identity.username} · ${identity.organization}`;
      $("environment").textContent = identity.simulator_enabled ? "SIMULATOR" : "OPERATOR";
      $("environment").hidden = false; $("disconnect").hidden = false;
      $("access").hidden = true; $("workspace").hidden = false;
      $("model-status").textContent = identity.model_configured ? "AI investigation uses the configured model API." : "Model API disabled · Evidence and human review are available.";
      notice(""); queueOffset = 0; filterState = "all"; filterQuery = "";
      $("filter-form").reset(); await loadQueue();
      if (queueRows.length) await selectCase(queueRows[0].ticket_id);
      await loadPilot();
    } catch (error) { if (epoch === session) { disconnect(); report(error); } else if (error.code === "UNAUTHENTICATED") report(error); }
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
    const id = selected, jobId = detail.job.job_id;
    await api(`/api/tickets/${id}/tools/get_job/`, { method: "POST", body: { job_id: jobId } });
    await api(`/api/tickets/${id}/tools/get_job_events/`, { method: "POST", body: { job_id: jobId } });
    await api(`/api/tickets/${id}/tools/search_runbooks/`, { method: "POST", body: { failure_code: detail.job.failure_code || "QUEUE_DELAY" } });
    evidenceOffset = 0;
  }, "Current job, event, and runbook evidence collected. No model request was made."));
  $("verify").addEventListener("click", () => operation(async () => { await api(`/api/tickets/${selected}/tools/inspect_report/`, { method: "POST", body: { job_id: detail.job.job_id } }); evidenceOffset = 0; }, "Backend report verification recorded. Review its checks below."));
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
    operation(async () => { await api(`/api/operator/tickets/${selected}/feedback/`, { method: "POST", body: reviewRequest }); }, "Review saved to case history. No customer message or external handoff was sent.");
  });
  $("replacement-file").addEventListener("change", () => { replacementRequest = null; });
  $("replacement-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const file = $("replacement-file").files[0];
    if (!file || !detail) return;
    if (file.size > identity.csv_max_bytes) { notice("The file exceeds the CSV upload limit. Choose a smaller file.", true); return; }
    if (!replacementRequest) {
      replacementRequest = new FormData();
      for (const [key, value] of Object.entries({ request_id: crypto.randomUUID(), expected_job_id: detail.job.job_id, expected_ticket_version: detail.ticket.version, expected_job_version: detail.job.version })) replacementRequest.append(key, value);
      replacementRequest.append("file", file);
    }
    operation(async () => {
      await api(`/api/tickets/${selected}/replacements/`, { method: "POST", body: replacementRequest });
      replacementRequest = null; $("replacement-form").reset(); reviewContext = null; reviewRequest = null;
      $("review-form").reset();
    }, "Corrected upload accepted. Follow processing and independent report verification in this case.");
  });
  $("open-pilot").addEventListener("click", () => { if (pilot && !busy) selectCase(pilot.ticket_id).catch(report); });
  $("reset-pilot").addEventListener("click", async () => { try { await loadDetail(); resetPilotContext(); renderPilot(); } catch (error) { report(error); } });
  $("pilot-form").addEventListener("input", () => { pilotRequest = null; });
  $("pilot-form").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!pilotContext || selected !== pilot?.ticket_id) return;
    if (!pilotRequest) pilotRequest = { request_id: crypto.randomUUID(), ...pilotContext, outcome: $("pilot-outcome").value, clarity_rating: Number($("pilot-rating").value), notes: $("pilot-notes").value.trim() };
    operation(async () => { await api(`/api/operator/pilots/${pilot.session_id}/`, { method: "POST", body: pilotRequest }); }, "Your self-test feedback was recorded.");
  });
  setInterval(() => {
    if (!token || busy || document.hidden) return;
    Promise.all([loadQueue(), loadDetail(), loadPilot()]).catch(report);
  }, 5000);
})();
