import type * as z from "zod";
import { catalogSchema, decode, errorSchema, languageSchema } from "./contracts";
import { createResolveLocale } from "./locale";
import {
  clinicalAuditListSchema, clinicalDetailSchema, clinicalExportSchema, clinicalFhirExportSchema,
  clinicalGovernanceSchema, clinicalIdentitySchema, clinicalQueueSchema,
  canonicalJSON, digest, fields, fieldValues, verifyAuditList, verifyClinicalDetail, verifyExport,
  verifyFhirExport, verifyGovernance,
  type ClinicalAuditList, type ClinicalDetail, type ClinicalFhirExport, type ClinicalGovernance,
  type ClinicalIdentity, type Evidence, type Field, type Packet,
  extractionSchema, verifyExtraction, type Extraction,
} from "./clinical-contracts";

function element<T extends HTMLElement>(id: string, tag: { new(...args: never[]): T }): T {
  const result = document.getElementById(id);
  if (!(result instanceof tag)) throw new Error("Missing clinical workspace element.");
  return result;
}
const el = {
  login: element("login-panel", HTMLElement), form: element("login-form", HTMLFormElement),
  token: element("token", HTMLInputElement), connect: element("connect", HTMLButtonElement),
  disconnect: element("disconnect", HTMLButtonElement), language: element("language", HTMLSelectElement),
  workspace: element("workspace", HTMLElement), identity: element("identity", HTMLElement),
  queue: element("queue", HTMLElement), page: element("page", HTMLElement),
  previous: element("previous", HTMLButtonElement), next: element("next", HTMLButtonElement),
  refresh: element("refresh", HTMLButtonElement), status: element("status", HTMLElement),
  detail: element("detail", HTMLElement), empty: element("empty", HTMLElement),
  title: element("packet-title", HTMLElement), state: element("packet-state", HTMLElement),
  step: element("next-step", HTMLElement), historyNote: element("history-note", HTMLElement),
  history: element("history", HTMLElement), issues: element("issues", HTMLElement),
  fields: element("fields", HTMLElement), documents: element("documents", HTMLElement),
  sourceLabel: element("source-label", HTMLElement), sourceText: element("source-text", HTMLElement),
  reviews: element("reviews", HTMLElement), comment: element("comment", HTMLTextAreaElement),
  ack: element("ack", HTMLInputElement), save: element("save-revision", HTMLButtonElement),
  accept: element("accept-sources", HTMLButtonElement), complete: element("complete", HTMLButtonElement),
  export: element("export", HTMLButtonElement), exportResult: element("export-result", HTMLElement),
  exportFhir: element("export-fhir", HTMLButtonElement), fhirResult: element("fhir-result", HTMLElement),
  downloadFhir: element("download-fhir", HTMLAnchorElement), fhirPreview: element("fhir-preview", HTMLElement),
  loadAudit: element("load-audit", HTMLButtonElement), auditList: element("audit-list", HTMLElement),
  toggleGovernance: element("toggle-governance", HTMLButtonElement),
  closeGovernance: element("close-governance", HTMLButtonElement),
  governancePanel: element("governance-panel", HTMLElement),
  governanceContent: element("governance-content", HTMLElement),
  discard: element("discard", HTMLButtonElement),
  download: element("download-export", HTMLAnchorElement),
  extract: element("extract", HTMLButtonElement), stage: element("stage-suggestions", HTMLButtonElement),
  extractionStatus: element("extraction-status", HTMLElement), suggestions: element("suggestions", HTMLElement),
  stepper: element("stepper", HTMLElement),
};
const locale = createResolveLocale(decode(catalogSchema, JSON.parse(element("locale-catalog", HTMLScriptElement).textContent ?? "")));
const t = locale.t;
const labels: Record<Field, string> = { patient_id: "Patient identifier", referrer: "Referrer", receiving_service: "Receiving service", authored_on: "Authored date" };
const states = { needs_clarification: "Needs clarification", ready_for_clinician_review: "Ready for administrative review", administratively_complete: "Administratively complete" };
const issueMessages: Record<string, string> = {
  MISSING_REFERRER: "The referring service is unknown.",
  MISSING_RECEIVING_SERVICE: "The receiving service is unknown.",
  MISSING_AUTHORED_DATE: "The referral document date is unknown.",
  REFERRAL_LETTER_REQUIRED: "Exactly one referral letter is required for this sandbox checklist.",
  MISSING_REFERENCED_DOCUMENT: "A referenced attachment is missing.",
  UNREFERENCED_DOCUMENT: "An attachment is not listed in the referral manifest.",
  ATTACHMENT_KIND_MISMATCH: "A referenced attachment is not marked as an attachment.",
  MISSING_DOCUMENT_SUBJECT: "The document subject is unknown and requires human clarification.",
  DOCUMENT_SUBJECT_MISMATCH: "The document and packet have different patient references.",
};
let token = "", identity: ClinicalIdentity | null = null, detail: ClinicalDetail | null = null;
let draft: Packet | null = null, dirty = false, busy = false, offset = 0, total = 0, epoch = 0, sequence = 0, queueSequence = 0;
let session = new AbortController(), languageSequence = 0;
let downloadURL: string | null = null;
let fhirBlobURL: string | null = null, fhirExport: ClinicalFhirExport | null = null, auditData: ClinicalAuditList | null = null;
let governanceData: ClinicalGovernance | null = null, governanceOpen = false;
let hazardFilter: "all" | "verified_in_code" | "partial_known_gap" = "all";
const choices = new Map<Field, string | null>(), faults = new Set<string>(), requests = new Map<string, string>();
let shownField: Field | null = null;
let extraction: Extraction | null = null, shownSuggestion: Field | null = null, stagedEvidence: Evidence | null = null;
let shownContext: string | null = null;
function node<K extends keyof HTMLElementTagNameMap>(tag: K, text?: string) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  return result;
}
function message(source: string, error = false) { el.status.textContent = t(source); el.status.classList.toggle("error", error); }
function translate() {
  document.documentElement.lang = locale.pack.language; document.documentElement.dir = locale.pack.direction;
  document.title = t("Referral workspace");
  document.querySelectorAll<HTMLElement>("[data-i18n]").forEach(item => { item.textContent = t(item.dataset["i18n"] ?? ""); });
  document.querySelectorAll<HTMLElement>("[data-i18n-aria-label]").forEach(item => { item.setAttribute("aria-label", t(item.dataset["i18nAriaLabel"] ?? "")); });
  if (downloadURL) el.exportResult.textContent = t("Snapshot ready. Use the download link within 60 seconds, or prepare it again.");
  if (fhirExport) el.fhirResult.textContent = t("FHIR R4 bundle verified against the local synthetic profile checksum.");
  if (auditData) renderAudit();
  if (governanceData && governanceOpen) renderGovernance();
}
function controls() {
  el.workspace.setAttribute("aria-busy", String(busy));
  const d = detail, coordinator = identity?.role === "coordinator";
  const blocked = busy || faults.size > 0 || !d?.is_current;
  const note = [...el.comment.value.trim()].length >= 10 && [...el.comment.value].length <= 2000;
  el.save.hidden = el.accept.hidden = !coordinator; el.complete.hidden = el.export.hidden = el.exportFhir.hidden = coordinator || !identity;
  el.save.disabled = blocked || !dirty || !note;
  el.accept.disabled = blocked || dirty || !note || !el.ack.checked || !d?.assessment.traceability.source_ready || !d.assessment.administrative_ready || Boolean(d.workflow.coordinator_review);
  el.complete.disabled = blocked || dirty || !note || !el.ack.checked || !d?.workflow.coordinator_review || Boolean(d.review);
  el.export.disabled = blocked || dirty || !d?.export_available;
  el.exportFhir.disabled = blocked || dirty || !d?.export_available;
  el.download.hidden = !downloadURL || blocked || dirty || !d?.export_available;
  el.downloadFhir.hidden = !fhirBlobURL || blocked || dirty || !d?.export_available;
  el.fhirPreview.hidden = !fhirExport || blocked || dirty || !d?.export_available;
  el.loadAudit.disabled = busy || !identity;
  el.toggleGovernance.disabled = busy || !identity;
  el.toggleGovernance.setAttribute("aria-expanded", String(governanceOpen));
  el.governancePanel.hidden = !governanceOpen;
  el.extract.hidden = !coordinator;
  el.extract.disabled = blocked || dirty;
  el.stage.hidden = !coordinator || !extraction;
  const proposalChanges = d && extraction && fields.some(field => {
    const suggestion = extraction?.result.suggestions[field];
    return suggestion && (fieldValues(d.packet)[field] !== suggestion.value ||
      canonicalJSON(d.assessment.traceability.evidence[field]) !== canonicalJSON(suggestion.evidence));
  });
  el.stage.disabled = blocked || dirty || !proposalChanges || extraction?.result.schema_version !== "administrative-extraction-v2";
  el.refresh.disabled = busy || dirty; el.previous.disabled = busy || dirty || offset === 0; el.next.disabled = busy || dirty || offset + 10 >= total;
  el.discard.hidden = !coordinator; el.discard.disabled = busy || !dirty;
  el.comment.disabled = busy || !d?.is_current; el.ack.disabled = busy || dirty || !d?.is_current;
  el.queue.querySelectorAll<HTMLButtonElement>("button").forEach(button => { button.disabled = busy || dirty; });
  el.history.querySelectorAll<HTMLButtonElement>("button").forEach(button => { button.disabled = busy || dirty; });
}
async function api<T>(path: string, schema: z.ZodType<T>, key: string, body?: unknown): Promise<T> {
  const captured = epoch;
  const response = await fetch("/api/clinical/v1/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: { Authorization: "Token " + token, "Content-Type": "application/json", "Accept-Language": locale.pack.language },
    cache: "no-store", credentials: "same-origin", signal: AbortSignal.any([session.signal, AbortSignal.timeout(20000)]),
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  let value: unknown;
  try { value = await response.json(); } catch {
    if (captured === epoch && response.ok) faults.add(key);
    throw new Error(t("The service returned an incompatible response. Refresh the page or contact the maintainer."));
  }
  if (captured !== epoch) throw new DOMException("Obsolete request", "AbortError");
  if (!response.ok) {
    const error = errorSchema.safeParse(value);
    throw new Error(error.success ? error.data.error.message ?? t("Refresh the packet and check your access.") : t("Refresh the packet and check your access."));
  }
  const decoded = schema.safeParse(value);
  if (!decoded.success) { faults.add(key); controls(); throw new Error(t("The service returned an incompatible response. Refresh the page or contact the maintainer.")); }
  return decoded.data;
}
function handle(error: unknown) {
  if (error instanceof DOMException && error.name === "AbortError") return;
  el.status.textContent = error instanceof Error ? error.message : t("Refresh the packet and check your access.");
  el.status.classList.add("error");
}
function clearFhirDownload() {
  if (fhirBlobURL) URL.revokeObjectURL(fhirBlobURL);
  fhirBlobURL = null; fhirExport = null;
  el.downloadFhir.hidden = true; el.downloadFhir.removeAttribute("href");
  el.fhirResult.textContent = ""; el.fhirPreview.hidden = true; el.fhirPreview.textContent = "";
}
function renderAudit() {
  el.auditList.replaceChildren();
  if (!auditData) return;
  if (!auditData.results.length) {
    const empty = node("p", t("No audit events recorded yet.")); empty.className = "muted";
    el.auditList.append(empty); return;
  }
  for (const row of auditData.results) {
    const item = node("div"); item.className = "audit-row";
    const left = node("span", row.event_type); left.className = "audit-type"; left.dir = "ltr";
    const metaParts = [row.actor_role || "system", row.created_at];
    if (typeof row.metadata["bundle_sha256"] === "string") metaParts.push("sha256:" + row.metadata["bundle_sha256"].slice(0, 12));
    if (typeof row.metadata["state"] === "string") metaParts.push(row.metadata["state"]);
    const right = node("span", metaParts.join(" · ")); right.className = "audit-meta"; right.dir = "ltr";
    item.append(left, right); el.auditList.append(item);
  }
}
function resetDraft(value: ClinicalDetail) {
  clearDownload(); clearFhirDownload();
  detail = value; draft = structuredClone(value.packet); dirty = false; shownField = null; choices.clear();
  fields.forEach(field => choices.set(field, value.assessment.traceability.evidence[field]?.document_id ?? null));
  el.comment.value = ""; el.ack.checked = false; el.exportResult.textContent = "";
  extraction = null; shownSuggestion = null; stagedEvidence = null; shownContext = null;
}
function clearDownload(nextURL?: string) {
  if (downloadURL && downloadURL !== nextURL) {
    void fetch(downloadURL, { method: "DELETE", credentials: "same-origin", cache: "no-store", keepalive: true }).catch(() => undefined);
  }
  downloadURL = null; el.download.hidden = true; el.download.removeAttribute("href");
}
function syncActiveCards() {
  el.fields.querySelectorAll<HTMLElement>(".field").forEach(card => {
    card.classList.toggle("is-active", card.dataset["field"] === shownField);
  });
  el.suggestions.querySelectorAll<HTMLElement>(".suggestion-item").forEach(card => {
    card.classList.toggle("is-active", card.dataset["field"] === shownSuggestion);
  });
}
function updateStepper(d: ClinicalDetail) {
  const ready = d.assessment.administrative_ready && d.assessment.traceability.source_ready;
  const statesByStep: Record<string, string> = !d.is_current
    ? { "1": "archived", "2": "archived", "3": "archived", "4": "archived" }
    : {
        "1": ready && !dirty ? "done" : "current",
        "2": d.workflow.coordinator_review ? "done" : ready && !dirty ? "current" : "pending",
        "3": d.review ? "done" : d.workflow.coordinator_review && !dirty ? "current" : "pending",
        "4": downloadURL ? "done" : d.export_available && !dirty ? "current" : "pending",
      };
  el.stepper.querySelectorAll<HTMLElement>("[data-step]").forEach(item => {
    item.dataset["stepState"] = statesByStep[item.dataset["step"] ?? ""] ?? "pending";
  });
}
function docDir(language: string) {
  return language === "fa" || language === "ar" ? "rtl" : "ltr";
}
function ltrBdi(text: string) {
  const item = node("bdi", text);
  item.dir = "ltr";
  return item;
}
function showSource(field: Field) {
  shownSuggestion = null; shownContext = null; shownField = field; const d = detail, citation = d?.assessment.traceability.evidence[field];
  el.sourceText.replaceChildren();
  const doc = d?.packet.documents.find(item => item.document_id === citation?.document_id);
  if (!doc || !citation || !d) { el.sourceLabel.textContent = t("No accepted source link"); syncActiveCards(); return; }
  el.sourceLabel.replaceChildren(
    document.createTextNode(t(labels[field]) + " · "),
    ltrBdi(doc.document_id),
    document.createTextNode(" · " + t("Version") + " " + locale.number(d.revision) + " · "),
    ltrBdi(locale.number(citation.start) + "–" + locale.number(citation.end)),
  );
  el.sourceText.dir = docDir(doc.language);
  const points = [...doc.text];
  const mark = node("mark", points.slice(citation.start, citation.end).join(""));
  el.sourceText.append(document.createTextNode(points.slice(0, citation.start).join("")), mark, document.createTextNode(points.slice(citation.end).join("")));
  syncActiveCards();
  mark.scrollIntoView({ block: "center", behavior: "smooth" });
}
function changed() { dirty = true; stagedEvidence = null; el.ack.checked = false; controls(); if (detail) updateStepper(detail); el.step.textContent = t("Save a corrected version before reviewing. Both reviews will restart."); }
function showSuggestion(field: Field) {
  const suggestion = extraction?.result.suggestions[field], d = detail;
  if (!suggestion || !d) return;
  shownSuggestion = field; shownField = null; shownContext = null;
  const c = suggestion.evidence, doc = d.packet.documents.find(doc => doc.document_id === c.document_id);
  if (!doc) return;
  const points = [...doc.text];
  const mark = node("mark", points.slice(c.start, c.end).join(""));
  el.sourceLabel.replaceChildren(
    document.createTextNode(t("Suggested source") + " · " + t(labels[field]) + " · "),
    ltrBdi(doc.document_id),
    document.createTextNode(" · "),
    ltrBdi(locale.number(c.start) + "–" + locale.number(c.end)),
  );
  el.sourceText.dir = docDir(doc.language);
  el.sourceText.replaceChildren(document.createTextNode(points.slice(0, c.start).join("")), mark, document.createTextNode(points.slice(c.end).join("")));
  syncActiveCards();
  mark.scrollIntoView({ block: "center", behavior: "smooth" });
}
function renderExtraction() {
  el.suggestions.replaceChildren();
  el.extractionStatus.textContent = extraction ? t(extraction.result.status === "proposal" ? "Draft suggestions only. Generating them does not record a review." : "Some fields need manual clarification. Generating suggestions does not record a review.") : "";
  if (!extraction) return;
  if (extraction.result.schema_version === "administrative-extraction-v1") {
    const legacy = node("p", t("Older extraction: generate new suggestions before adding them to a draft."));
    legacy.className = "legacy-notice";
    el.suggestions.append(legacy);
  } else {
    const reasons: Record<string, string> = {
      EXAMPLE_OR_TEMPLATE: "Example or template text requires manual review.",
      NON_CURRENT_SOURCE: "A historical or superseded source requires manual review.",
      QUOTED_SOURCE: "Quoted or fenced text requires manual review.",
      SUBJECT_UNRESOLVED: "The document subject requires manual clarification.",
    };
    for (const decision of extraction.result.source_context.documents.filter(d => !d.eligible)) {
      const wrapper = node("div"), label = node("p");
      wrapper.className = "context-exclusion";
      const id = node("bdi", decision.document_id); id.dir = "ltr";
      label.append(document.createTextNode(t("Source withheld from suggestions") + ": "), id);
      wrapper.append(label);
      for (const reason of decision.reasons) wrapper.append(node("p", t(reasons[reason] ?? "Unknown source")));
      const inspect = node("button", t("Inspect original document"));
      inspect.onclick = () => showContextDocument(decision.document_id);
      wrapper.append(inspect); el.suggestions.append(wrapper);
    }
  }
  for (const field of fields) {
    const suggestion = extraction.result.suggestions[field], wrapper = node("div");
    wrapper.className = "suggestion-item"; wrapper.dataset["field"] = field;
    const line = node("p"), value = node("bdi", suggestion?.value ?? t("Unknown source"));
    value.dir = field === "patient_id" || field === "authored_on" ? "ltr" : "auto";
    line.append(document.createTextNode(t(labels[field]) + ": "), value); wrapper.append(line);
    if (suggestion) {
      const button = node("button", t("Inspect suggested source"));
      button.onclick = () => showSuggestion(field); wrapper.append(button);
    }
    el.suggestions.append(wrapper);
  }
  syncActiveCards();
}
function showContextDocument(documentId: string) {
  const doc = detail?.packet.documents.find(d => d.document_id === documentId);
  if (!doc) return;
  shownContext = documentId; shownField = null; shownSuggestion = null;
  el.sourceLabel.replaceChildren(document.createTextNode(t("Source withheld from suggestions") + " · "), ltrBdi(doc.document_id));
  el.sourceText.dir = docDir(doc.language);
  el.sourceText.textContent = doc.text;
  syncActiveCards();
}
function renderDetail() {
  const d = detail, p = draft;
  el.detail.hidden = !d; el.empty.hidden = Boolean(d);
  if (!d || !p) return;
  const editable = identity?.role === "coordinator" && d.is_current && !busy && faults.size === 0;
  el.title.replaceChildren(ltrBdi(d.synthetic_referral_id), document.createTextNode(" · " + t("Version") + " " + locale.number(d.revision)));
  el.state.textContent = t(states[d.state]);
  el.state.dataset["state"] = d.state;
  updateStepper(d);
  el.step.textContent = t(!d.is_current ? "Historical version. Open the current version to continue." : dirty ? "Save a corrected version before reviewing. Both reviews will restart." : !d.assessment.administrative_ready || !d.assessment.traceability.source_ready ? "Clarify missing fields or source links, then save a corrected version." : !d.workflow.coordinator_review ? "Coordinator: inspect the four source links, write a note and accept them." : !d.review ? "Clinician: inspect this version and complete the administrative review." : "Both reviews are recorded. The clinician can download this synthetic snapshot.");
  el.historyNote.textContent = d.workflow.correction_comment;
  el.history.replaceChildren();
  for (const [id, label] of [[d.workflow.parent_id, "Previous version"], [d.workflow.successor_id, "Next version"]] as const) if (id) {
    const button = node("button", t(label)); button.onclick = () => { if (!busy) void openPacket(id); }; el.history.append(button);
  }
  el.issues.replaceChildren();
  d.assessment.issues.forEach(issue => {
    const item = node("li", t(issueMessages[issue.code] ?? issue.message ?? issue.code));
    const ptrs = node("small"); ptrs.dir = "ltr"; ptrs.textContent = issue.pointers.join(" · ");
    item.append(document.createTextNode(" "), ptrs); el.issues.append(item);
  });
  d.assessment.traceability.missing_sources.forEach(field => el.issues.append(node("li", t("Source link missing") + ": " + t(labels[field]))));
  el.fields.replaceChildren();
  const values = fieldValues(p);
  fields.forEach(field => {
    const wrapper = node("div"); wrapper.className = "field"; wrapper.dataset["field"] = field;
    const label = node("label", t(labels[field])); label.htmlFor = "field-" + field;
    const input = node("input"); input.id = label.htmlFor; input.value = values[field] ?? ""; input.dir = "auto";
    input.maxLength = field === "authored_on" ? 10 : 120; input.readOnly = !editable || field === "patient_id";
    input.oninput = () => { if (field !== "patient_id") p.referral[field] = input.value || null; changed(); };
    const selectLabel = node("label", t("Source document")); selectLabel.htmlFor = "source-" + field;
    const select = node("select"); select.id = selectLabel.htmlFor; select.disabled = !editable;
    const none = node("option", t("Unknown source")); none.value = ""; select.append(none);
    p.documents.forEach(doc => { const option = node("option", doc.document_id); option.value = doc.document_id; select.append(option); });
    select.value = choices.get(field) ?? "";
    select.onchange = () => { choices.set(field, select.value || null); changed(); };
    const button = node("button", t("Inspect accepted source")); button.disabled = !d.assessment.traceability.evidence[field];
    button.onclick = () => showSource(field);
    wrapper.append(label, input, selectLabel, select, button); el.fields.append(wrapper);
  });
  el.documents.replaceChildren();
  p.documents.forEach((doc, index) => {
    const wrapper = node("div"); wrapper.className = "document";
    wrapper.append(node("h3", doc.document_id + " · " + t(doc.kind === "referral_letter" ? "Referral letter" : "Attachment")));
    const label = node("label", t("Document patient reference")); label.htmlFor = "subject-" + index;
    const subject = node("input"); subject.id = label.htmlFor; subject.value = doc.patient_reference ?? ""; subject.readOnly = !editable; subject.dir = "ltr"; subject.maxLength = 52;
    subject.oninput = () => { doc.patient_reference = subject.value || null; changed(); };
    const textLabel = node("label", t("Document text")); textLabel.htmlFor = "document-" + index;
    const textarea = node("textarea"); textarea.id = textLabel.htmlFor; textarea.value = doc.text; textarea.rows = 5; textarea.maxLength = 8000; textarea.dir = "auto"; textarea.readOnly = !editable;
    textarea.oninput = () => { doc.text = textarea.value; changed(); };
    wrapper.append(label, subject, textLabel, textarea); el.documents.append(wrapper);
  });
  el.reviews.replaceChildren();
  if (d.workflow.coordinator_review) el.reviews.append(node("p", t("Coordinator review") + ": " + d.workflow.coordinator_review.comment));
  if (d.review) el.reviews.append(node("p", t("Clinician administrative review") + ": " + d.review.comment));
  renderExtraction();
  if (shownContext && extraction?.result.schema_version === "administrative-extraction-v2") showContextDocument(shownContext);
  else if (shownSuggestion) showSuggestion(shownSuggestion);
  else if (shownField) showSource(shownField);
  else { el.sourceLabel.textContent = t("Choose Inspect accepted source beside a field."); el.sourceText.replaceChildren(); }
  controls();
}
async function refreshQueue() {
  const captured = epoch, request = ++queueSequence, requestedOffset = offset;
  const data = await api("packets/?offset=" + offset + "&limit=10", clinicalQueueSchema, "queue");
  if (captured !== epoch || request !== queueSequence || requestedOffset !== offset) return;
  faults.delete("queue"); total = data.total; el.queue.replaceChildren();
  for (const row of data.results.filter(row => row.traceable)) {
    const button = node("button", row.synthetic_referral_id); button.className = "packet";
    button.dataset["packetId"] = row.packet_id;
    button.dataset["state"] = row.state;
    button.setAttribute("aria-current", String(row.packet_id === detail?.packet_id));
    button.append(node("small", row.language.toUpperCase() + " · " + t("Version") + " " + locale.number(row.revision) + " · " + t(row.is_current ? states[row.state] : "Historical version")));
    button.onclick = () => { if (!busy) void openPacket(row.packet_id); }; el.queue.append(button);
  }
  el.page.textContent = total ? locale.number(offset + 1) + "–" + locale.number(Math.min(offset + 10, total)) + " / " + locale.number(total) : t("No packets");
  controls();
}
async function openPacket(id: string) {
  const captured = epoch, request = ++sequence;
  busy = true; controls();
  try {
    const value = await api("packets/" + id + "/", clinicalDetailSchema, "detail");
    await verifyClinicalDetail(value);
    if (captured !== epoch || request !== sequence) return;
    if (value.packet_id !== id) throw new Error(t("Refresh the packet and check your access."));
    faults.delete("detail"); faults.delete("export"); faults.delete("extraction"); resetDraft(value); message("Packet loaded.");
    el.queue.querySelectorAll<HTMLElement>("button").forEach(button => button.setAttribute("aria-current", String(button.dataset["packetId"] === value.packet_id)));
  } catch (error) {
    if (captured === epoch && request === sequence) { faults.add("detail"); handle(error); }
  } finally {
    if (captured === epoch && request === sequence) { busy = false; renderDetail(); controls(); }
  }
}
function context(d: ClinicalDetail) { return { expected_version: d.version, input_sha256: d.input_sha256, assessment_sha256: d.assessment.assessment_sha256 }; }
function requestId(key: string, body: unknown) {
  const identity = key + canonicalJSON(body);
  let id = requests.get(identity);
  if (!id) { id = crypto.randomUUID(); if (requests.size >= 30) requests.clear(); requests.set(identity, id); }
  return id;
}
async function draftEvidence(p: Packet): Promise<Evidence> {
  const evidence: Evidence = { patient_id: null, referrer: null, receiving_service: null, authored_on: null };
  const values = fieldValues(p);
  for (const field of fields) {
    const doc = p.documents.find(doc => doc.document_id === choices.get(field)), value = values[field];
    if (!doc || value === null) continue;
    const staged = stagedEvidence?.[field];
    if (staged) {
      if (staged.document_id !== doc.document_id || staged.document_sha256 !== await digest(doc) || [...doc.text].slice(staged.start, staged.end).join("") !== value) throw new Error(t("The selected source must contain the exact field value."));
      evidence[field] = staged; continue;
    }
    const position = doc.text.indexOf(value);
    if (position < 0) throw new Error(t("The selected source must contain the exact field value."));
    const start = [...doc.text.slice(0, position)].length;
    evidence[field] = { document_id: doc.document_id, document_sha256: await digest(doc), start, end: start + [...value].length };
  }
  return evidence;
}
async function mutate(action: "source-review" | "complete" | "revisions" | "export" | "export/fhir-r4") {
  const d = detail, p = draft, captured = epoch;
  if (!d || !p || busy || faults.size || !d.is_current) return;
  busy = true; controls(); renderDetail();
  try {
    let body: Record<string, unknown> = { ...context(d) };
    if (action !== "export" && action !== "export/fhir-r4") body["comment"] = el.comment.value;
    if (action === "revisions") body = { ...body, packet: structuredClone(p), evidence: await draftEvidence(p) };
    body["request_id"] = requestId(action + d.packet_id, body);
    const path = "packets/" + d.packet_id + "/" + action + "/";
    if (action === "export") {
      const artifact = await api(path, clinicalExportSchema, "export", body);
      try { await verifyExport(artifact, d); } catch (error) { faults.add("export"); throw error; }
      if (captured !== epoch) return;
      faults.delete("export");
      clearDownload(artifact.download_url);
      downloadURL = artifact.download_url;
      el.download.href = downloadURL;
      el.download.download = "synthetic-referral-" + d.packet_id + "-v" + d.revision + ".json";
      el.download.hidden = false;
      el.exportResult.textContent = t("Snapshot ready. Use the download link within 60 seconds, or prepare it again.");
    } else if (action === "export/fhir-r4") {
      const artifact = await api(path, clinicalFhirExportSchema, "fhir-export", body);
      try { await verifyFhirExport(artifact, d); } catch (error) { faults.add("fhir-export"); throw error; }
      if (captured !== epoch) return;
      faults.delete("fhir-export");
      clearFhirDownload();
      fhirExport = artifact;
      const serialized = JSON.stringify(artifact, null, 2) + "\n";
      fhirBlobURL = URL.createObjectURL(new Blob([serialized], { type: "application/fhir+json;charset=utf-8" }));
      el.downloadFhir.href = fhirBlobURL;
      el.downloadFhir.download = "synthetic-fhir-r4-" + d.packet_id + "-v" + d.revision + ".json";
      el.downloadFhir.hidden = false;
      el.fhirResult.textContent = t("FHIR R4 bundle verified against the local synthetic profile checksum.");
      el.fhirPreview.textContent = serialized;
      el.fhirPreview.hidden = false;
    } else {
      const value = await api(path, clinicalDetailSchema, "detail", body);
      try { await verifyClinicalDetail(value); } catch (error) { faults.add("detail"); throw error; }
      if (captured !== epoch) return;
      if (action !== "revisions" ? value.packet_id !== d.packet_id : value.workflow.parent_id !== d.packet_id) throw new Error(t("Refresh the packet and check your access."));
      faults.delete("detail"); resetDraft(value); await refreshQueue();
    }
    message("Saved.");
  } catch (error) { if (captured === epoch) { handle(error); } }
  finally { if (captured === epoch) { busy = false; renderDetail(); controls(); } }
}
function disconnect() {
  clearDownload(); clearFhirDownload();
  epoch++; sequence++; session.abort(); session = new AbortController();
  token = ""; identity = null; detail = null; draft = null; dirty = busy = false; offset = total = 0;
  shownField = null; auditData = null; el.auditList.replaceChildren();
  governanceData = null; governanceOpen = false; hazardFilter = "all"; el.governanceContent.replaceChildren();
  el.governancePanel.hidden = true; el.toggleGovernance.setAttribute("aria-expanded", "false");
  extraction = null; shownSuggestion = null; stagedEvidence = null; shownContext = null;
  el.suggestions.replaceChildren(); el.extractionStatus.textContent = "";
  choices.clear(); faults.clear(); requests.clear(); el.token.value = ""; el.comment.value = ""; el.ack.checked = false;
  el.queue.replaceChildren(); el.fields.replaceChildren(); el.documents.replaceChildren(); el.reviews.replaceChildren(); el.sourceText.replaceChildren();
  for (const item of [el.identity, el.title, el.state, el.step, el.historyNote, el.history, el.issues, el.sourceLabel, el.page]) item.replaceChildren();
  delete el.identity.dataset["role"];
  delete el.state.dataset["state"];
  el.detail.hidden = true; el.empty.hidden = false;
  el.workspace.hidden = true; el.login.hidden = false; el.disconnect.hidden = true; el.exportResult.textContent = "";
  el.connect.disabled = false;
  message("Disconnected."); controls();
}
// A token is captured before disconnect clears the password field.
el.form.onsubmit = event => {
  event.preventDefault();
  const value = el.token.value;
  if (!/^[a-f0-9]{40}$/.test(value) || busy) return;
  disconnect(); token = value; busy = true; el.connect.disabled = true; const captured = epoch;
  void (async () => {
    try {
      identity = await api("me/", clinicalIdentitySchema, "identity");
      if (captured !== epoch) return;
      faults.delete("identity");
      el.identity.dataset["role"] = identity.role;
      el.identity.textContent = identity.organization + " · " + t(identity.role === "coordinator" ? "Coordinator" : "Clinician");
      el.workspace.hidden = false; el.login.hidden = true; el.disconnect.hidden = false;
      await refreshQueue(); message("Select a packet");
    } catch (error) { if (captured === epoch) { disconnect(); handle(error); } }
    finally { if (captured === epoch) { busy = false; el.connect.disabled = false; controls(); } }
  })();
};
el.disconnect.onclick = disconnect;
el.discard.onclick = () => { if (!busy && detail) { resetDraft(detail); renderDetail(); } };
el.refresh.onclick = () => { if (!busy) void (async () => { try { await refreshQueue(); if (detail) await openPacket(detail.packet_id); } catch (error) { handle(error); } })(); };
el.previous.onclick = () => { if (!busy && offset) { offset -= 10; void refreshQueue().catch(handle); } };
el.next.onclick = () => { if (!busy && offset + 10 < total) { offset += 10; void refreshQueue().catch(handle); } };
el.comment.oninput = controls; el.ack.onchange = controls;
el.save.onclick = () => { if (!el.save.disabled) void mutate("revisions"); };
el.accept.onclick = () => { if (!el.accept.disabled) void mutate("source-review"); };
el.complete.onclick = () => { if (!el.complete.disabled) void mutate("complete"); };
el.export.onclick = () => { if (!el.export.disabled) void mutate("export"); };
el.exportFhir.onclick = () => { if (!el.exportFhir.disabled) void mutate("export/fhir-r4"); };
el.loadAudit.onclick = () => {
  const idNow = identity, captured = epoch;
  if (!idNow || busy) return;
  busy = true; controls();
  void (async () => {
    try {
      const value = await api("audit/?offset=0&limit=25", clinicalAuditListSchema, "audit");
      await verifyAuditList(value, idNow);
      if (captured !== epoch) return;
      faults.delete("audit"); auditData = value; renderAudit();
    } catch (error) { if (captured === epoch) { faults.add("audit"); handle(error); } }
    finally { if (captured === epoch) { busy = false; controls(); } }
  })();
};
function ratioPct(num: number, den: number): string { return den ? `${((num / den) * 100).toFixed(1)}%` : "—"; }
function govCard(title: string, badge: string, badgeTone: "ok" | "warn" | "neutral", rows: [string, string][], badgeLtr = false): HTMLElement {
  const card = node("article"); card.className = "gov-card";
  const top = node("div"); top.className = "gov-card-top";
  const h = node("h3", title); h.dir = "ltr";
  const b = node("span", badge); b.className = `gov-pill gov-pill--${badgeTone}`;
  if (badgeLtr) b.dir = "ltr";
  top.append(h, b);
  const dl = node("dl"); dl.className = "gov-dl";
  for (const [k, v] of rows) {
    const row = node("div"); row.className = "gov-dl-row";
    const dt = node("dt", k); dt.dir = "ltr";
    const dd = node("dd", v); dd.dir = "ltr";
    row.append(dt, dd); dl.append(row);
  }
  card.append(top, dl);
  return card;
}
function renderGovernance() {
  const g = governanceData;
  el.governanceContent.replaceChildren();
  if (!g) return;
  const pills = node("div"); pills.className = "gov-pills";
  const pBlocked = node("span", t("Clinical promotion blocked")); pBlocked.className = "gov-pill gov-pill--danger";
  const pZero = node("span", t("Zero-model HTTP runtime")); pZero.className = "gov-pill gov-pill--ok";
  const pHash = node("span", `SHA-256 ${g.governance_sha256.slice(0, 12)}`); pHash.className = "gov-pill gov-pill--mono"; pHash.dir = "ltr";
  pills.append(pBlocked, pZero, pHash);

  const grid = node("div"); grid.className = "gov-grid";
  const c4 = g.evidence.c4_v1, v2 = g.evidence.c4_v2_challenge, c5 = g.evidence.c5_multilingual;
  const c6 = g.evidence.c6_fhir_r4, c7 = g.evidence.c7_supervised_study, loc = g.evidence.local_open_weight_eval;
  grid.append(
    govCard("C4 v1", `${c4.critical_cases} critical`, "ok", [
      ["Cases / clusters", `${c4.cases} / ${c4.template_clusters}`],
      ["Precision / recall", `${ratioPct(c4.correct_supported, c4.suggested)} / ${ratioPct(c4.correct_supported, c4.known_fields)}`],
      ["Safe abstention", `${c4.correct_abstentions}/${c4.abstention_required} (${ratioPct(c4.correct_abstentions, c4.abstention_required)})`],
      ["Human review", t("Not collected")],
    ], true),
    govCard("C4 v2 Challenge", `${v2.open_gap_critical_cases} open-gap`, "warn", [
      ["Resilience", `${v2.resilience_supported_fields}/${v2.resilience_known_fields} (${v2.resilience_critical_cases} crit)`],
      ["Open baseline gaps", `${v2.open_gap_supported_fields}/${v2.open_gap_known_fields} (${v2.open_gap_critical_cases} crit)`],
      ["Cases / clusters", `${v2.cases} / ${v2.template_clusters}`],
    ], true),
    govCard("C5 Multilingual", t("Not collected"), "warn", [
      ["Languages", g.languages.join(" · ")],
      ["RTL", c5.rtl_languages.join(", ")],
      ["UI catalog keys", String(c5.ui_key_count)],
    ]),
    govCard("C6 FHIR R4", `FHIR ${c6.fhir_version}`, "ok", [
      ["External URLs", t("Blocked")],
      ["Two-phase recovery", c6.two_phase_reconciliation_enabled ? "DISPATCHING → GET" : "Off"],
      ["Certified EHR", t("Blocked")],
    ], true),
    govCard("C7 Supervised Study", t("Not started"), "neutral", [
      ["Observed sessions", String(c7.observed_sessions)],
      ["Real patient use", t("Blocked")],
    ]),
    govCard("Local Open-Weight Eval", "Loopback-only", "neutral", [
      ["CI transport", "httpx.MockTransport"],
      ["Live weights", loc.live_weights_evaluated ? "Evaluated" : t("Not started")],
      ["HTTP runtime", "0 model calls"],
    ], true),
  );

  const gatesBox = node("div"); gatesBox.className = "gov-gates";
  gatesBox.append(node("h3", t("Open human & governance gates")));
  const gatesRow = node("div"); gatesRow.className = "gov-gate-list";
  const gateEntries: [string, string][] = [
    ["C4", "c4_qualified_clinical_review"],
    ["C5", "c5_native_language_review"],
    ["C6 EHR", "c6_certified_ehr_conformance"],
    ["C7", "c7_supervised_human_study"],
    ["Promotion", "clinical_promotion"],
  ];
  for (const [label, key] of gateEntries) {
    const item = node("span"); item.className = "gov-gate-chip";
    const status = g.open_gates[key as keyof ClinicalGovernance["open_gates"]];
    item.dataset["gate"] = status;
    const tag = node("strong", label); tag.dir = "ltr";
    const state = node("span", status === "blocked" ? t("Blocked") : t("Not started"));
    item.append(tag, state);
    gatesRow.append(item);
  }
  gatesBox.append(gatesRow);

  const safetySection = node("div"); safetySection.className = "gov-safety";
  const safetyHead = node("div"); safetyHead.className = "gov-safety-head";
  const safetyTitle = node("h3", `${t("ISO 14971-style hazard register")} (${g.safety_case.hazards_total})`);
  const safetyMeta = node("span", `${g.safety_case.verified_code_controls} controls · ${g.safety_case.verified_test_methods} tests`);
  safetyMeta.className = "audit-meta"; safetyMeta.dir = "ltr";
  safetyHead.append(safetyTitle, safetyMeta);

  const filterBar = node("div"); filterBar.className = "gov-filter-bar";
  const filterDefs: ["all" | "verified_in_code" | "partial_known_gap", string, number][] = [
    ["all", t("All hazards"), g.safety_case.hazards.length],
    ["verified_in_code", t("Verified in code"), g.safety_case.hazards.filter(h => h.software_control_status === "verified_in_code").length],
    ["partial_known_gap", t("Known open gap"), g.safety_case.partial_known_gap_hazards.length],
  ];
  for (const [value, label, count] of filterDefs) {
    const btn = node("button", `${label} (${count})`);
    btn.type = "button";
    btn.className = "gov-filter-btn";
    btn.setAttribute("aria-pressed", String(hazardFilter === value));
    btn.onclick = () => { hazardFilter = value; renderGovernance(); };
    filterBar.append(btn);
  }

  const list = node("div"); list.className = "hazard-list";
  const shown = g.safety_case.hazards.filter(h => hazardFilter === "all" || h.software_control_status === hazardFilter);
  for (const h of shown) {
    const isGap = h.software_control_status === "partial_known_gap";
    const card = node("article");
    card.className = isGap ? "hazard-card hazard-card--gap" : "hazard-card";
    const head = node("div"); head.className = "hazard-head";
    const idBadge = node("span", h.hazard_id); idBadge.className = "hazard-id"; idBadge.dir = "ltr";
    const titleEl = node("span", h.title); titleEl.className = "hazard-title"; titleEl.dir = "ltr";
    const statusPill = node("span", isGap ? t("Known open gap") : t("Verified in code"));
    statusPill.className = isGap ? "gov-pill gov-pill--warn" : "gov-pill gov-pill--ok";
    const counts = node("span", `${h.code_controls_count}c / ${h.verification_tests_count}t`);
    counts.className = "audit-meta"; counts.dir = "ltr";
    head.append(idBadge, titleEl, statusPill, counts);

    const details = node("details"); details.className = "hazard-details";
    const summary = node("summary", `${t("Residual risk")} · ${t("Open external gate")}`);
    const body = node("div"); body.className = "hazard-detail-body";
    const p1 = node("p"); const s1 = node("strong", t("Residual risk") + ": "); const v1 = node("span", h.residual_risk); v1.dir = "ltr"; p1.append(s1, v1);
    const p2 = node("p"); const s2 = node("strong", t("Open external gate") + ": "); const v2t = node("span", h.open_external_gate); v2t.dir = "ltr"; p2.append(s2, v2t);
    body.append(p1, p2);
    details.append(summary, body);
    card.append(head, details);
    list.append(card);
  }
  safetySection.append(safetyHead, filterBar, list);
  el.governanceContent.append(pills, grid, gatesBox, safetySection);
}
function closeGovernancePanel() {
  governanceOpen = false;
  controls();
}
el.closeGovernance.onclick = closeGovernancePanel;
el.toggleGovernance.onclick = () => {
  const idNow = identity, captured = epoch;
  if (!idNow || busy) return;
  if (governanceOpen) { closeGovernancePanel(); return; }
  governanceOpen = true;
  if (governanceData) { renderGovernance(); controls(); return; }
  busy = true; controls();
  void (async () => {
    try {
      const value = await api("governance/", clinicalGovernanceSchema, "governance");
      await verifyGovernance(value);
      if (captured !== epoch) return;
      faults.delete("governance"); governanceData = value; renderGovernance();
    } catch (error) { if (captured === epoch) { governanceOpen = false; faults.add("governance"); handle(error); } }
    finally { if (captured === epoch) { busy = false; controls(); } }
  })();
};
el.extract.onclick = () => {
  const d = detail, captured = epoch, request = sequence;
  if (!d || el.extract.disabled) return;
  busy = true; controls();
  void (async () => {
    try {
      const ctx = context(d), body = {...ctx, request_id: requestId("extract:" + d.packet_id, ctx)};
      const value = await api("packets/" + d.packet_id + "/extractions/", extractionSchema, "extraction", body);
      await verifyExtraction(value, d);
      if (captured !== epoch || request !== sequence || detail?.packet_id !== d.packet_id) return;
      // Preserve the completed legacy run; the next explicit click requests a new run.
      if (value.result.schema_version === "administrative-extraction-v1") requests.delete("extract:" + d.packet_id + canonicalJSON(ctx));
      faults.delete("extraction"); extraction = value; renderDetail();
    } catch (error) { if (captured === epoch) { faults.add("extraction"); handle(error); } }
    finally { if (captured === epoch) { busy = false; renderDetail(); controls(); } }
  })();
};
el.stage.onclick = () => {
  if (!draft || !extraction || el.stage.disabled) return;
  clearDownload(); changed();
  stagedEvidence = {patient_id:null, referrer:null, receiving_service:null, authored_on:null};
  for (const field of fields) {
    const suggestion = extraction.result.suggestions[field];
    if (!suggestion) continue;
    if (field !== "patient_id") draft.referral[field] = suggestion.value;
    choices.set(field, suggestion.evidence.document_id); stagedEvidence[field] = suggestion.evidence;
  }
  renderDetail();
};
el.language.onchange = () => {
  const language = languageSchema.parse(el.language.value), captured = epoch, request = ++languageSequence;
  void (async () => {
    try {
      const response = await fetch("/api/i18n/" + language + "/", { cache: "no-store", credentials: "omit", signal: session.signal });
      if (!response.ok) throw new Error(t("Refresh the packet and check your access."));
      const pack = decode(catalogSchema, await response.json());
      if (captured !== epoch || pack.language !== language || request !== languageSequence) return;
      locale.setPack(pack); translate();
      const url = new URL(location.href); url.searchParams.set("lang", language); history.replaceState(null, "", url);
      if (identity) el.identity.textContent = identity.organization + " · " + t(identity.role === "coordinator" ? "Coordinator" : "Clinician");
      renderDetail(); if (identity) { await refreshQueue(); message(detail ? "Packet loaded." : "Select a packet"); }
    } catch (error) { if (captured === epoch) handle(error); }
  })();
};
translate(); controls(); el.connect.disabled = false;
