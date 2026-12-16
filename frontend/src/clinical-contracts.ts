import * as z from "zod";
import { languageSchema } from "./contracts";
import { contextReasons, sourceContextRules } from "./source-context";

const hash = z.string().regex(/^[a-f0-9]{64}$/), id = z.uuid();
const number = z.number().int().nonnegative().max(2147483647), version = number.positive();
const state = z.enum(["needs_clarification", "ready_for_clinician_review", "administratively_complete"]);
const patientId = z.string().regex(/^SYN-PATIENT-[A-Z0-9-]{1,40}$/);
const documentId = z.string().regex(/^SYN-DOC-[A-Z0-9-]{1,40}$/);
const comment = z.string().min(10).max(2000);
export const fields = ["patient_id", "referrer", "receiving_service", "authored_on"] as const;
export type Field = typeof fields[number];
const documentSchema = z.strictObject({
  document_id: documentId, kind: z.enum(["referral_letter", "attachment"]),
  patient_reference: patientId.nullable(), language: languageSchema, text: z.string().min(1).max(16000),
});
export const packetSchema = z.strictObject({
  schema_version: z.enum(["clinical-referral-packet-v1", "clinical-referral-packet-v2"]), classification: z.literal("synthetic"),
  language: languageSchema, patient: z.strictObject({ synthetic_id: patientId }),
  referral: z.strictObject({
    synthetic_id: z.string().regex(/^SYN-REFERRAL-[A-Z0-9-]{1,40}$/),
    referrer: z.string().min(1).max(240).nullable(), receiving_service: z.string().min(1).max(240).nullable(),
    authored_on: z.iso.date().nullable(), attachment_ids: z.array(documentId).max(8),
  }), documents: z.array(documentSchema).max(9),
}).refine(packet => packet.schema_version === "clinical-referral-packet-v2" || (packet.language !== "ar" && packet.documents.every(doc => doc.language !== "ar")));
export type Packet = z.infer<typeof packetSchema>;
const citation = z.strictObject({ document_id: documentId, document_sha256: hash, start: number, end: version });
export const evidenceSchema = z.record(z.enum(fields), citation.nullable());
export type Evidence = z.infer<typeof evidenceSchema>;
const source = z.strictObject({
  document_id: documentId, version_id: z.string().max(100), packet_revision: version,
  document_sha256: hash, pointer: z.string().regex(/^\/documents\/[0-8]$/),
  metadata_origin: z.literal("submitted_synthetic_document"),
});
const assessment = z.object({
  checklist_version: z.string(), administrative_ready: z.boolean(),
  status: z.enum(["needs_clarification", "ready_for_clinician_review"]),
  clinician_review_required: z.literal(true), clinical_validity: z.literal("not_assessed"),
  issues: z.array(z.object({ code: z.string(), severity: z.literal("blocker"), pointers: z.array(z.string()), message: z.string().optional() })).max(100),
  sources: z.array(z.strictObject({ document_id: documentId, modality: z.literal("clinical_text"), language: languageSchema, text_sha256: hash, utf8_bytes: number, pointer: z.string() })).max(9),
  data_quality: z.strictObject({ blocking_issues: number, missing_administrative_fields: number, unknown_document_subjects: number, mismatched_document_subjects: number, missing_referenced_documents: number, unreferenced_documents: number }),
  provenance: z.strictObject({ pipeline_version: z.string(), input_sha256: hash, schema_sha256: hash, checklist_sha256: hash, pipeline_sha256: hash }),
  assessment_sha256: hash,
  traceability: z.strictObject({
    workflow_version: z.literal("literal-referral-review-v1"), implementation_sha256: hash, revision: version,
    evidence: evidenceSchema, missing_sources: z.array(z.enum(fields)).max(4), source_ready: z.boolean(),
    attribution: z.literal("literal_match_only"),
  }),
});
const coordinator = z.strictObject({ review_id: id, assessment_sha256: hash, expected_version: version, reviewer_role: z.literal("coordinator"), comment });
const row = z.object({
  packet_id: id, version, revision: version, traceable: z.boolean(), is_current: z.boolean(), state,
  classification: z.literal("synthetic"), language: languageSchema, synthetic_referral_id: z.string(),
  input_sha256: hash, created_at: z.iso.datetime({ offset: true }),
});
export const clinicalQueueSchema = z.object({ results: z.array(row).max(50), total: number, offset: number, limit: version.max(50) });
export const clinicalIdentitySchema = z.strictObject({
  username: z.string(), organization_id: id, organization: z.string(), role: z.enum(["coordinator", "clinician"]),
  classification: z.literal("synthetic"), clinical_validity: z.literal("not_assessed"),
});
export type ClinicalIdentity = z.infer<typeof clinicalIdentitySchema>;
export const clinicalDetailSchema = row.extend({
  traceable: z.literal(true), packet: packetSchema, assessment,
  workflow: z.strictObject({
    parent_id: id.nullable(), successor_id: id.nullable(), correction_comment: z.string().max(2000),
    sources: z.array(source).max(9), coordinator_review: coordinator.nullable(),
  }),
  review: z.strictObject({
    review_id: id, input_sha256: hash, expected_version: version, reviewer_role: z.literal("clinician"), comment,
    checklist_version: z.string(), created_at: z.iso.datetime({ offset: true }),
  }).nullable(),
  clinical_validity: z.literal("not_assessed"), export_available: z.boolean(),
}).superRefine((v, ctx) => {
  const fail = () => ctx.addIssue({ code: "custom", message: "Inconsistent source/review context." });
  const a = v.assessment, w = v.workflow;
  if (v.language !== v.packet.language || v.synthetic_referral_id !== v.packet.referral.synthetic_id || v.input_sha256 !== a.provenance.input_sha256 || v.revision !== a.traceability.revision || v.is_current !== (w.successor_id === null)) fail();
  if (a.administrative_ready !== (a.issues.length === 0) || a.data_quality.blocking_issues !== a.issues.length) fail();
  const missing = fields.filter(field => a.traceability.evidence[field] === null);
  if (JSON.stringify(missing) !== JSON.stringify(a.traceability.missing_sources) || a.traceability.source_ready !== (missing.length === 0)) fail();
  if (a.sources.length !== v.packet.documents.length || w.sources.length !== v.packet.documents.length) fail();
  for (const [index, doc] of v.packet.documents.entries()) {
    const s = w.sources[index], p = a.sources[index];
    if (!s || !p || s.document_id !== doc.document_id || p.document_id !== doc.document_id || s.packet_revision !== v.revision || s.version_id !== v.packet_id + ":" + doc.document_id || s.pointer !== "/documents/" + index || p.pointer !== "/documents/" + index + "/text") fail();
  }
  const values = fieldValues(v.packet);
  for (const field of fields) {
    const c = a.traceability.evidence[field];
    if (!c) continue;
    const doc = v.packet.documents.find(d => d.document_id === c.document_id);
    const s = w.sources.find(d => d.document_id === c.document_id);
    if (!doc || !s || c.start >= c.end || c.end > [...doc.text].length || [...doc.text].slice(c.start, c.end).join("") !== values[field] || c.document_sha256 !== s.document_sha256 || doc.patient_reference !== v.packet.patient.synthetic_id) fail();
  }
  const cr = w.coordinator_review, r = v.review;
  if (cr && (cr.assessment_sha256 !== a.assessment_sha256 || v.version !== cr.expected_version + (r ? 2 : 1) || !a.administrative_ready || !a.traceability.source_ready)) fail();
  if (r && (!cr || v.state !== "administratively_complete" || v.version !== r.expected_version + 1 || r.input_sha256 !== v.input_sha256 || r.checklist_version !== a.checklist_version)) fail();
  if ((v.state === "administratively_complete") !== (r !== null) || v.export_available !== Boolean(v.is_current && cr && r)) fail();
});
export type ClinicalDetail = z.infer<typeof clinicalDetailSchema>;
const contextDecision = z.strictObject({
  document_id: documentId, document_sha256: hash, eligible: z.boolean(),
  reasons: z.array(z.enum(["EXAMPLE_OR_TEMPLATE", "NON_CURRENT_SOURCE", "QUOTED_SOURCE", "SUBJECT_UNRESOLVED"])).max(4),
});
const contextSchema = z.strictObject({
  policy_version: z.literal("conservative-source-context-v1"), rules_sha256: hash, policy_sha256: hash,
  documents: z.array(contextDecision).max(9),
});
const extractionCore = {
    classification: z.literal("synthetic"),
    input_sha256: hash, provider: z.literal("literal-label-baseline"), provider_fingerprint: hash,
    implementation_sha256: hash, retrieval_sha256: hash, result_sha256: hash,
    chunks: z.array(z.strictObject({
      chunk_id: z.string().max(100), document_id: documentId, document_sha256: hash,
      start: number, end: version, text: z.string().max(1000), fields: z.array(z.enum(fields)).min(1).max(4),
    })).max(12),
    suggestions: z.record(z.enum(fields), z.strictObject({
      value: z.string().min(1).max(240), evidence: citation,
    }).nullable()),
    status: z.enum(["proposal", "manual_review"]),
    issues: z.array(z.strictObject({
      code: z.enum(["SUBJECT_CONFLICT", "RETRIEVAL_LIMIT", "NO_RETRIEVED_SOURCES", "UNKNOWN_FIELD", "CONFLICTING_VALUES", "INVALID_OUTPUT", "UNSUPPORTED_SOURCE", "PROVIDER_TIMEOUT", "PROVIDER_UNAVAILABLE", "PROVIDER_REFUSAL", "INCOMPLETE_OUTPUT", "SOURCE_CONTEXT_REQUIRES_REVIEW"]),
      field: z.enum(fields).nullable(),
    })).max(8),
    model_calls: z.literal(0), usage: z.null(), clinical_validity: z.literal("not_assessed"),
    bounds: z.strictObject({
      max_chunks: z.literal(12), max_input_bytes: z.literal(12000), max_model_calls: z.literal(1),
      timeout_seconds: z.literal(5), max_output_tokens: z.literal(900),
    }),
} as const;
export const extractionSchema = z.strictObject({
  run_id: id, packet_id: id, expected_version: version, assessment_sha256: hash,
  result: z.discriminatedUnion("schema_version", [
    z.strictObject({...extractionCore, schema_version: z.literal("administrative-extraction-v1")}),
    z.strictObject({...extractionCore, schema_version: z.literal("administrative-extraction-v2"), source_context: contextSchema}),
  ]),
});
export type Extraction = z.infer<typeof extractionSchema>;
export async function verifyExtraction(run: Extraction, detail: ClinicalDetail) {
  const r = run.result, fail = () => { throw new Error("Inconsistent extraction context."); };
  if (run.packet_id !== detail.packet_id || run.expected_version !== detail.version || run.assessment_sha256 !== detail.assessment.assessment_sha256 || r.input_sha256 !== detail.input_sha256) fail();
  const {result_sha256, ...core} = r;
  if (await digest(core) !== result_sha256 || await digest(r.chunks) !== r.retrieval_sha256 || new TextEncoder().encode(canonicalJSON({untrusted_chunks:r.chunks})).length > 12000) fail();
  const excluded = new Set<string>();
  if (r.schema_version === "administrative-extraction-v2") {
    const context = r.source_context;
    if (context.policy_version !== sourceContextRules.version || await digest(sourceContextRules) !== context.rules_sha256 || context.documents.length !== detail.packet.documents.length) fail();
    for (const [index, doc] of detail.packet.documents.entries()) {
      const decision = context.documents[index], reasons = contextReasons(doc.text, doc.patient_reference === detail.packet.patient.synthetic_id);
      if (!decision || decision.document_id !== doc.document_id || decision.document_sha256 !== await digest(doc) || decision.eligible !== (reasons.length === 0) || canonicalJSON(decision.reasons) !== canonicalJSON(reasons)) fail();
      if (reasons.length) excluded.add(doc.document_id);
    }
    if (excluded.size && !r.issues.some(i => i.code === "SOURCE_CONTEXT_REQUIRES_REVIEW" || i.code === "SUBJECT_CONFLICT" || i.code === "RETRIEVAL_LIMIT")) fail();
  }
  const chunkIds = new Set<string>();
  for (const chunk of r.chunks) {
    const doc = detail.packet.documents.find(doc => doc.document_id === chunk.document_id);
    if (!doc || excluded.has(chunk.document_id) || chunkIds.has(chunk.chunk_id) || chunk.start >= chunk.end || chunk.end > [...doc.text].length || [...chunk.text].length > 500 || [...doc.text].slice(chunk.start, chunk.end).join("") !== chunk.text || await digest(doc) !== chunk.document_sha256 || doc.patient_reference !== detail.packet.patient.synthetic_id) fail();
    chunkIds.add(chunk.chunk_id);
  }
  for (const field of fields) {
    const suggestion = r.suggestions[field];
    if (!suggestion) continue;
    const c = suggestion.evidence, doc = detail.packet.documents.find(doc => doc.document_id === c.document_id);
    if (!doc || await digest(doc) !== c.document_sha256 || c.start >= c.end || c.end > [...doc.text].length || [...suggestion.value].length > 120 || [...doc.text].slice(c.start, c.end).join("") !== suggestion.value || doc.patient_reference !== detail.packet.patient.synthetic_id || !r.chunks.some(chunk => chunk.document_id === c.document_id && chunk.fields.includes(field) && chunk.start <= c.start && c.end <= chunk.end)) fail();
    if (field === "patient_id" && suggestion.value !== detail.packet.patient.synthetic_id) fail();
    if (field === "authored_on" && !z.iso.date().safeParse(suggestion.value).success) fail();
  }
  if ((r.status === "proposal") !== (r.issues.length === 0 && fields.every(field => r.suggestions[field] !== null))) fail();
}
export const clinicalExportSchema = z.strictObject({
  export_id: id, packet_id: id, body_sha256: hash,
  download_url: z.string().regex(/^\/api\/clinical\/v1\/downloads\/[a-f0-9-]{36}\/$/),
  download_expires_in: z.literal(60),
  body: z.strictObject({
    schema_version: z.literal("synthetic-reviewed-referral-export-v1"), classification: z.literal("synthetic"),
    clinical_validity: z.literal("not_assessed"), authorization_scope: z.literal("snapshot_at_export_only"),
    packet_id: id, revision: version, version, input_sha256: hash, packet: packetSchema,
    sources: z.array(source).max(9), assessment,
    coordinator_review: z.strictObject({ review_id: id, role: z.literal("coordinator"), comment, assessment_sha256: hash }),
    clinician_review: z.strictObject({ review_id: id, role: z.literal("clinician"), comment, input_sha256: hash }),
  }),
});
export type ClinicalExport = z.infer<typeof clinicalExportSchema>;
export function fieldValues(packet: Packet): Record<Field, string | null> {
  return { patient_id: packet.patient.synthetic_id, referrer: packet.referral.referrer, receiving_service: packet.referral.receiving_service, authored_on: packet.referral.authored_on };
}
export function canonicalJSON(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return "[" + value.map(canonicalJSON).join(",") + "]";
  const record = value as Record<string, unknown>;
  return "{" + Object.keys(record).sort().map(key => JSON.stringify(key) + ":" + canonicalJSON(record[key])).join(",") + "}";
}
export async function digest(value: unknown): Promise<string> {
  return bytesDigest(new TextEncoder().encode(canonicalJSON(value)));
}
async function bytesDigest(bytes: Uint8Array<ArrayBuffer>) {
  return [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map(b => b.toString(16).padStart(2, "0")).join("");
}
export async function verifyClinicalDetail(v: ClinicalDetail): Promise<void> {
  const fail = () => { throw new Error("Inconsistent source/review context."); };
  if (await digest(v.packet) !== v.input_sha256) fail();
  for (const [index, doc] of v.packet.documents.entries()) {
    if (await digest(doc) !== v.workflow.sources[index]?.document_sha256 || await bytesDigest(new TextEncoder().encode(doc.text)) !== v.assessment.sources[index]?.text_sha256) fail();
  }
  const { assessment_sha256, ...core } = v.assessment;
  const issues = core.issues.map(({ message: _message, ...issue }) => issue);
  if (await digest({ ...core, issues }) !== assessment_sha256) fail();
}
export async function verifyExport(v: ClinicalExport, detail: ClinicalDetail): Promise<void> {
  const b = v.body;
  if (v.download_url !== "/api/clinical/v1/downloads/" + v.export_id + "/") throw new Error("Inconsistent download context.");
  if (!detail.export_available || v.packet_id !== detail.packet_id || b.packet_id !== detail.packet_id || b.version !== detail.version || b.revision !== detail.revision || b.input_sha256 !== detail.input_sha256 || b.assessment.assessment_sha256 !== detail.assessment.assessment_sha256 || b.coordinator_review.review_id !== detail.workflow.coordinator_review?.review_id || b.clinician_review.review_id !== detail.review?.review_id || await digest(b.packet) !== detail.input_sha256 || await digest(b) !== v.body_sha256) throw new Error("Inconsistent export context.");
  if (canonicalJSON(b.sources) !== canonicalJSON(detail.workflow.sources) || canonicalJSON(b.assessment) !== canonicalJSON(detail.assessment) || b.coordinator_review.comment !== detail.workflow.coordinator_review?.comment || b.coordinator_review.assessment_sha256 !== detail.assessment.assessment_sha256 || b.clinician_review.comment !== detail.review?.comment || b.clinician_review.input_sha256 !== detail.input_sha256) throw new Error("Inconsistent export review.");
}
const fhirUrn = z.string().regex(/^urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/);
const fhirBundleSchema = z.strictObject({
  resourceType: z.literal("Bundle"),
  id: z.string().min(1).max(64),
  meta: z.strictObject({
    profile: z.array(z.string()).length(1),
    tag: z.array(z.strictObject({ system: z.string(), code: z.string() })).length(2),
  }),
  identifier: z.strictObject({ system: z.literal("urn:resolve:clinical:fhir-r4-export-bundle"), value: hash }),
  type: z.literal("collection"),
  timestamp: z.iso.datetime({ offset: true }),
  entry: z.array(z.strictObject({ fullUrl: fhirUrn, resource: z.record(z.string(), z.unknown()) })).min(2).max(11),
});
export const clinicalFhirExportSchema = z.strictObject({
  export_id: id, packet_id: id,
  schema_version: z.literal("clinical-fhir-r4-export-v1"),
  fhir_version: z.literal("4.0.1"),
  profile_version: z.literal("resolve-fhir-r4-synthetic-referral-v1"),
  classification: z.literal("synthetic"),
  clinical_validity: z.literal("not_assessed"),
  conformance_claim: z.literal("local_profile_schema_only_not_certified_hl7_conformance"),
  source_export_sha256: hash, bundle_sha256: hash,
  unsupported_fields: z.array(z.string().min(1).max(80)).min(1).max(30),
  bundle: fhirBundleSchema,
});
export type ClinicalFhirExport = z.infer<typeof clinicalFhirExportSchema>;
const forbiddenSchemes = ["http://", "https://", "file://", "ftp://", "data:"];
function assertNoRemoteUrls(value: unknown): void {
  if (Array.isArray(value)) { value.forEach(assertNoRemoteUrls); return; }
  if (!value || typeof value !== "object") return;
  for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
    if (key === "url") throw new Error("Remote attachment URLs are forbidden.");
    if ((key === "reference" || key === "fullUrl") && typeof item === "string") {
      const lowered = item.trim().toLowerCase();
      if (forbiddenSchemes.some(s => lowered.startsWith(s))) throw new Error("External FHIR references are forbidden.");
    }
    assertNoRemoteUrls(item);
  }
}
export async function verifyFhirExport(v: ClinicalFhirExport, detail: ClinicalDetail): Promise<void> {
  if (!detail.export_available || v.packet_id !== detail.packet_id || v.bundle.identifier.value !== v.source_export_sha256 || await digest(v.bundle) !== v.bundle_sha256) {
    throw new Error("Inconsistent FHIR R4 export context.");
  }
  assertNoRemoteUrls(v.bundle);
  const resources = v.bundle.entry.map(e => e.resource);
  const srs = resources.filter(r => r["resourceType"] === "ServiceRequest");
  const docs = resources.filter(r => r["resourceType"] === "DocumentReference");
  const provs = resources.filter(r => r["resourceType"] === "Provenance");
  if (srs.length !== 1 || provs.length !== 1 || docs.length !== detail.packet.documents.length) {
    throw new Error("Inconsistent FHIR R4 resource composition.");
  }
  if (srs[0]?.["status"] !== "draft" || srs[0]?.["intent"] !== "proposal") {
    throw new Error("FHIR ServiceRequest must remain draft/proposal.");
  }
}
const GENESIS_AUDIT_SHA256 = "0".repeat(64);
export const clinicalAuditListSchema = z.strictObject({
  results: z.array(z.strictObject({
    event_id: id, organization_id: id,
    sequence: version,
    prev_event_sha256: hash,
    event_sha256: hash,
    actor_role: z.enum(["", "coordinator", "clinician"]),
    event_type: z.enum([
      "credential_created", "credential_rotated", "credential_revoked",
      "fhir_export_mapped", "fhir_dispatch_created", "fhir_dispatch_started",
      "fhir_dispatch_delivered", "fhir_dispatch_unknown_outcome",
      "fhir_dispatch_reconciled", "fhir_dispatch_failed",
      "fhir_dispatch_stale_attempt_ignored",
    ]),
    packet_id: id.nullable(), export_id: id.nullable(),
    metadata: z.record(z.string().max(40), z.union([z.string().max(128), z.number().int(), z.boolean(), z.null()])),
    created_at: z.iso.datetime({ offset: true }),
  })).max(50),
  total: number, offset: number, limit: version.max(50),
});
export type ClinicalAuditList = z.infer<typeof clinicalAuditListSchema>;
export async function verifyAuditList(v: ClinicalAuditList, identity: ClinicalIdentity): Promise<void> {
  if (v.offset === 0 && v.results.length > 0 && v.results[0]!.sequence !== v.total) {
    throw new Error("Audit chain head sequence does not match total.");
  }
  for (let i = 0; i < v.results.length; i += 1) {
    const row = v.results[i]!;
    if (row.organization_id !== identity.organization_id) {
      throw new Error("Cross-organization audit event rejected.");
    }
    if (row.sequence === 1 && row.prev_event_sha256 !== GENESIS_AUDIT_SHA256) {
      throw new Error("Audit genesis event has invalid previous hash.");
    }
    const expected = await digest({
      chain_version: "clinical-audit-chain-v1",
      event_id: row.event_id,
      organization_id: row.organization_id,
      sequence: row.sequence,
      prev_event_sha256: row.prev_event_sha256,
      actor_role: row.actor_role,
      event_type: row.event_type,
      packet_id: row.packet_id,
      export_id: row.export_id,
      metadata: row.metadata,
      created_at: row.created_at,
    });
    if (expected !== row.event_sha256) {
      throw new Error("Audit event SHA-256 verification failed.");
    }
    if (i + 1 < v.results.length) {
      const older = v.results[i + 1]!;
      if (row.sequence !== older.sequence + 1 || row.prev_event_sha256 !== older.event_sha256) {
        throw new Error("Audit hash chain linkage broken.");
      }
    }
  }
}
const hazardSchema = z.strictObject({
  hazard_id: z.string().regex(/^HAZ-\d{2}$/),
  category: z.string().min(1).max(64),
  title: z.string().min(1).max(200),
  control_type: z.enum(["policy_gate", "cryptographic_hash", "architectural", "db_constraint", "evaluation_diagnostic"]),
  software_control_status: z.enum(["verified_in_code", "partial_known_gap"]),
  code_controls_count: version.max(50),
  verification_tests_count: version.max(50),
  residual_risk: z.string().min(1).max(600),
  open_external_gate: z.string().min(1).max(600),
});
export const clinicalGovernanceSchema = z.strictObject({
  schema_version: z.literal("clinical-governance-dashboard-v1"),
  classification: z.literal("synthetic"),
  clinical_validity: z.literal("not_assessed"),
  promotion_eligible: z.literal(false),
  medical_device_status: z.literal("not_a_medical_device_synthetic_sandbox_only"),
  regulatory_compliance_claim: z.literal("none_engineering_traceability_only"),
  runtime_provider: z.literal("literal_label_zero_model_baseline"),
  model_calls_in_http_runtime: z.literal(0),
  languages: z.array(languageSchema).length(6),
  evidence: z.strictObject({
    c4_v1: z.strictObject({
      cases: version, template_clusters: version, critical_cases: number,
      correct_supported: number, suggested: number, known_fields: version,
      correct_abstentions: number, abstention_required: version, retrieved_gold: number,
      dataset_sha256: hash, qualified_annotation_review: z.literal(false),
    }),
    c4_v2_challenge: z.strictObject({
      cases: version, template_clusters: version, suite_sha256: hash,
      resilience_cases: version, resilience_critical_cases: number,
      resilience_supported_fields: number, resilience_known_fields: version,
      resilience_passed: z.boolean(),
      open_gap_cases: version, open_gap_critical_cases: number,
      open_gap_supported_fields: number, open_gap_known_fields: version,
    }),
    c5_multilingual: z.strictObject({
      languages_count: z.literal(6), ui_key_count: version,
      rtl_languages: z.array(z.enum(["fa", "ar"])).length(2),
      human_review_status: z.literal("not_collected"),
    }),
    c6_fhir_r4: z.strictObject({
      fhir_version: z.literal("4.0.1"),
      profile_version: z.literal("resolve-fhir-r4-synthetic-referral-v1"),
      conformance_claim: z.literal("local_profile_schema_only_not_certified_hl7_conformance"),
      external_attachment_urls_allowed: z.literal(false),
      two_phase_reconciliation_enabled: z.literal(true),
      live_ehr_conformance_certified: z.literal(false),
    }),
    c7_supervised_study: z.strictObject({
      study_status: z.literal("not_started"),
      observed_sessions: z.literal(0),
      real_patient_use_authorized: z.literal(false),
    }),
    local_open_weight_eval: z.strictObject({
      harness_status: z.literal("mock_verified_awaiting_local_weights"),
      loopback_only: z.literal(true),
      live_weights_evaluated: z.literal(false),
      runtime_provider_changed: z.literal(false),
    }),
  }),
  safety_case: z.strictObject({
    hazard_log_sha256: hash,
    hazards_total: version,
    verified_code_controls: version,
    verified_test_methods: version,
    partial_known_gap_hazards: z.array(z.string().regex(/^HAZ-\d{2}$/)).max(20),
    all_links_resolved: z.literal(true),
    hazards: z.array(hazardSchema).min(1).max(30),
  }),
  open_gates: z.strictObject({
    c4_qualified_clinical_review: z.literal("open"),
    c5_native_language_review: z.literal("open"),
    c6_certified_ehr_conformance: z.literal("open"),
    c7_supervised_human_study: z.literal("open"),
    clinical_promotion: z.literal("blocked"),
  }),
  governance_sha256: hash,
});
export type ClinicalGovernance = z.infer<typeof clinicalGovernanceSchema>;
export async function verifyGovernance(v: ClinicalGovernance): Promise<void> {
  const { governance_sha256, ...core } = v;
  if (await digest(core) !== governance_sha256) throw new Error("Governance digest mismatch.");
  if (v.safety_case.hazards.length !== v.safety_case.hazards_total) throw new Error("Hazard count mismatch.");
  const gapIds = v.safety_case.hazards.filter(h => h.software_control_status === "partial_known_gap").map(h => h.hazard_id).sort();
  if (canonicalJSON(gapIds) !== canonicalJSON([...v.safety_case.partial_known_gap_hazards].sort())) {
    throw new Error("Inconsistent open-gap hazard register.");
  }
}
