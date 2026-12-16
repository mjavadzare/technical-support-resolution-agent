"""Pinned FHIR R4 (4.0.1) synthetic referral export mapper, validator and sandbox reconciliation."""

import argparse
import base64
import hashlib
import json
import re
import secrets
import uuid
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

import httpx
from jsonschema import Draft202012Validator, FormatChecker

from clinical.contracts import (
    ClinicalContractError,
    canonical_bytes,
    input_digest,
    strict_json,
    validate_packet,
)

FHIR_VERSION = "4.0.1"
EXPORT_ENVELOPE_VERSION = "clinical-fhir-r4-export-v1"
PROFILE_VERSION = "resolve-fhir-r4-synthetic-referral-v1"
CONFORMANCE_CLAIM = "local_profile_schema_only_not_certified_hl7_conformance"
BUNDLE_SCHEMA_PATH = (
    Path(__file__).with_name("contracts") / "fhir-r4-referral-bundle-v1.schema.json"
)
MAX_FHIR_BUNDLE_BYTES = 131_072
MAX_SANDBOX_RESPONSE_BYTES = 65_536
MAX_SANDBOX_TIMEOUT_SECONDS = 5.0
UUID_NAMESPACE = uuid.UUID("7f3b58e8-23a1-4b5a-9c74-96c60e4d2e01")
BUNDLE_IDENTIFIER_SYSTEM = "urn:resolve:clinical:fhir-r4-export-bundle"
SYNTHETIC_TAGS = [
    {"system": "urn:resolve:clinical:classification", "code": "synthetic"},
    {"system": "urn:resolve:clinical:clinical-validity", "code": "not-assessed"},
]
UNSUPPORTED_FIELDS = (
    "diagnosis",
    "urgency",
    "eligibility",
    "care_denial",
    "medication",
    "treatment",
    "patient_demographics",
    "external_attachment_urls",
    "terminology_server_binding",
    "live_hospital_ehr_write",
)
FORBIDDEN_URL_SCHEMES = ("http://", "https://", "file://", "ftp://", "data:")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
ISO_INSTANT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$"
)


class FhirContractError(ClinicalContractError):
    pass


class FhirSandboxError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _bundle_validator():
    schema = json.loads(BUNDLE_SCHEMA_PATH.read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _require(condition, message):
    if not condition:
        raise FhirContractError(message)


def _deterministic_urn(seed):
    return "urn:uuid:" + str(uuid.uuid5(UUID_NAMESPACE, seed))


def _fhir_id(prefix, digest):
    return f"{prefix}-{digest[:16]}"


def _meta(profile_slug):
    return {
        "profile": [f"urn:resolve:clinical:fhir-r4:{profile_slug}:v1"],
        "tag": [dict(tag) for tag in SYNTHETIC_TAGS],
    }


def _validate_export_body(export_body):
    _require(isinstance(export_body, dict), "Export body must be a JSON object.")
    _require(
        export_body.get("schema_version") == "synthetic-reviewed-referral-export-v1"
        and export_body.get("classification") == "synthetic"
        and export_body.get("clinical_validity") == "not_assessed"
        and export_body.get("authorization_scope") == "snapshot_at_export_only",
        "Only synthetic reviewed referral export snapshots can map to FHIR R4.",
    )
    packet = export_body.get("packet")
    try:
        validate_packet(packet)
    except ClinicalContractError as exc:
        raise FhirContractError("Export packet failed local contract validation.") from exc
    _require(
        export_body.get("input_sha256") == input_digest(packet),
        "Export input_sha256 does not match the packet payload.",
    )
    assessment = export_body.get("assessment")
    _require(
        isinstance(assessment, dict)
        and assessment.get("administrative_ready") is True
        and isinstance(assessment.get("assessment_sha256"), str)
        and re.fullmatch("[a-f0-9]{64}", assessment["assessment_sha256"]) is not None,
        "FHIR R4 mapping requires an administratively ready assessment digest.",
    )
    coordinator = export_body.get("coordinator_review")
    clinician = export_body.get("clinician_review")
    _require(
        isinstance(coordinator, dict)
        and coordinator.get("role") == "coordinator"
        and isinstance(coordinator.get("review_id"), str)
        and bool(coordinator["review_id"])
        and coordinator.get("assessment_sha256") == assessment["assessment_sha256"]
        and isinstance(clinician, dict)
        and clinician.get("role") == "clinician"
        and isinstance(clinician.get("review_id"), str)
        and bool(clinician["review_id"])
        and clinician.get("input_sha256") == export_body["input_sha256"]
        and coordinator["review_id"] != clinician["review_id"],
        "FHIR R4 mapping requires separate verified coordinator and clinician reviews.",
    )
    sources = export_body.get("sources")
    _require(
        isinstance(sources, list) and len(sources) == len(packet["documents"]),
        "Export source digests must match packet documents.",
    )
    for source, doc in zip(sources, packet["documents"], strict=True):
        _require(
            isinstance(source, dict)
            and source.get("document_id") == doc["document_id"]
            and source.get("document_sha256") == input_digest(doc),
            "Export source digest mismatch.",
        )
    _require(
        isinstance(export_body.get("packet_id"), str)
        and bool(export_body["packet_id"])
        and type(export_body.get("revision")) is int
        and export_body["revision"] >= 1,
        "Export metadata must identify packet_id and revision.",
    )
    return packet


def map_export_to_fhir_r4(export_body, *, recorded):
    """Map an approved C2 export snapshot into a pinned FHIR R4 bundle envelope."""
    _require(
        isinstance(recorded, str) and ISO_INSTANT_RE.fullmatch(recorded) is not None,
        "A valid ISO-8601 UTC timestamp with offset is required for FHIR Provenance.recorded.",
    )
    packet = _validate_export_body(export_body)
    export_sha256 = input_digest(export_body)
    referral = packet["referral"]
    patient_id = packet["patient"]["synthetic_id"]

    sr_full_url = _deterministic_urn(f"{export_sha256}:servicerequest")
    prov_full_url = _deterministic_urn(f"{export_sha256}:provenance")

    doc_entries = []
    doc_refs = []
    doc_entities = []
    for index, doc in enumerate(packet["documents"]):
        doc_sha256 = input_digest(doc)
        doc_full_url = _deterministic_urn(f"{export_sha256}:doc:{index}:{doc['document_id']}")
        raw_text = doc["text"].encode("utf-8")
        # HL7 FHIR R4 Attachment.hash mandates SHA-1; bundle integrity uses SHA-256.
        sha1_b64 = base64.b64encode(hashlib.sha1(raw_text, usedforsecurity=False).digest()).decode(
            "ascii"
        )
        data_b64 = base64.b64encode(raw_text).decode("ascii")
        resource = {
            "resourceType": "DocumentReference",
            "id": _fhir_id("doc", doc_sha256),
            "meta": _meta("synthetic-referral-documentreference"),
            "language": doc["language"],
            "masterIdentifier": {
                "system": "urn:resolve:clinical:synthetic-document-id",
                "value": doc["document_id"],
            },
            "status": "current",
            "type": {
                "coding": [
                    {
                        "system": "urn:resolve:clinical:document-kind",
                        "code": doc["kind"],
                    }
                ]
            },
            "content": [
                {
                    "attachment": {
                        "contentType": "text/plain; charset=utf-8",
                        "language": doc["language"],
                        "data": data_b64,
                        "size": len(raw_text),
                        "hash": sha1_b64,
                    }
                }
            ],
        }
        if doc["patient_reference"] is not None:
            resource["subject"] = {
                "identifier": {
                    "system": "urn:resolve:clinical:synthetic-patient-id",
                    "value": doc["patient_reference"],
                }
            }
        doc_entries.append({"fullUrl": doc_full_url, "resource": resource})
        doc_refs.append({"reference": doc_full_url})
        doc_entities.append(
            {
                "role": "source",
                "what": {
                    "identifier": {
                        "system": "urn:resolve:clinical:document-sha256",
                        "value": f"{doc['document_id']}:{doc_sha256}",
                    }
                },
            }
        )

    service_request = {
        "resourceType": "ServiceRequest",
        "id": _fhir_id("sr", export_sha256),
        "meta": _meta("synthetic-referral-servicerequest"),
        "language": packet["language"],
        "identifier": [
            {
                "system": "urn:resolve:clinical:synthetic-referral-id",
                "value": referral["synthetic_id"],
            },
            {
                "system": "urn:resolve:clinical:packet-export",
                "value": f"{export_body['packet_id']}:rev{export_body['revision']}",
            },
        ],
        "status": "draft",
        "intent": "proposal",
        "subject": {
            "identifier": {
                "system": "urn:resolve:clinical:synthetic-patient-id",
                "value": patient_id,
            }
        },
        "supportingInfo": doc_refs,
    }
    if referral["authored_on"] is not None:
        service_request["authoredOn"] = referral["authored_on"]
    if referral["referrer"] is not None:
        service_request["requester"] = {"display": referral["referrer"]}
    if referral["receiving_service"] is not None:
        service_request["performer"] = [{"display": referral["receiving_service"]}]

    provenance = {
        "resourceType": "Provenance",
        "id": _fhir_id("prov", export_sha256),
        "meta": _meta("synthetic-referral-provenance"),
        "target": [{"reference": sr_full_url}, *doc_refs],
        "recorded": recorded,
        "activity": {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/v3-DataOperation",
                    "code": "CREATE",
                }
            ]
        },
        "agent": [
            {
                "type": {
                    "coding": [
                        {
                            "system": "urn:resolve:clinical:reviewer-role",
                            "code": "coordinator",
                        }
                    ]
                },
                "who": {
                    "identifier": {
                        "system": "urn:resolve:clinical:coordinator-review-id",
                        "value": export_body["coordinator_review"]["review_id"],
                    }
                },
            },
            {
                "type": {
                    "coding": [
                        {
                            "system": "urn:resolve:clinical:reviewer-role",
                            "code": "clinician",
                        }
                    ]
                },
                "who": {
                    "identifier": {
                        "system": "urn:resolve:clinical:clinician-review-id",
                        "value": export_body["clinician_review"]["review_id"],
                    }
                },
            },
        ],
        "entity": [
            {
                "role": "source",
                "what": {
                    "identifier": {
                        "system": "urn:resolve:clinical:packet-input-sha256",
                        "value": export_body["input_sha256"],
                    }
                },
            },
            {
                "role": "source",
                "what": {
                    "identifier": {
                        "system": "urn:resolve:clinical:assessment-sha256",
                        "value": export_body["assessment"]["assessment_sha256"],
                    }
                },
            },
            {
                "role": "source",
                "what": {
                    "identifier": {
                        "system": "urn:resolve:clinical:export-body-sha256",
                        "value": export_sha256,
                    }
                },
            },
            *doc_entities,
        ],
    }

    bundle = {
        "resourceType": "Bundle",
        "id": _fhir_id("bundle", export_sha256),
        "meta": _meta("synthetic-referral-bundle"),
        "identifier": {
            "system": BUNDLE_IDENTIFIER_SYSTEM,
            "value": export_sha256,
        },
        "type": "collection",
        "timestamp": recorded,
        "entry": [
            {"fullUrl": sr_full_url, "resource": service_request},
            *doc_entries,
            {"fullUrl": prov_full_url, "resource": provenance},
        ],
    }
    validate_fhir_r4_bundle(bundle, expected_export_body=export_body)
    return {
        "schema_version": EXPORT_ENVELOPE_VERSION,
        "fhir_version": FHIR_VERSION,
        "profile_version": PROFILE_VERSION,
        "classification": "synthetic",
        "clinical_validity": "not_assessed",
        "conformance_claim": CONFORMANCE_CLAIM,
        "source_export_sha256": export_sha256,
        "bundle_sha256": input_digest(bundle),
        "unsupported_fields": list(UNSUPPORTED_FIELDS),
        "bundle": bundle,
    }


def _check_no_remote_urls(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "url":
                raise FhirContractError("Attachment or resource URLs are forbidden.")
            if key in ("reference", "fullUrl") and isinstance(item, str):
                lowered = item.strip().lower()
                if any(lowered.startswith(scheme) for scheme in FORBIDDEN_URL_SCHEMES):
                    raise FhirContractError("Remote or external references are forbidden.")
            _check_no_remote_urls(item)
    elif isinstance(value, list):
        for item in value:
            _check_no_remote_urls(item)


def validate_fhir_r4_bundle(bundle, *, expected_export_body=None):
    """Independent fail-closed schema, security and provenance validation for FHIR R4 bundles."""
    raw = canonical_bytes(bundle)
    _require(len(raw) <= MAX_FHIR_BUNDLE_BYTES, "FHIR R4 bundle exceeds its size limit.")
    _check_no_remote_urls(bundle)
    _require(
        isinstance(bundle, dict) and _bundle_validator().is_valid(bundle),
        "FHIR R4 bundle does not match the pinned synthetic referral profile.",
    )
    _require(bundle["meta"]["tag"] == SYNTHETIC_TAGS, "Bundle synthetic/validity tags missing.")

    entries = bundle["entry"]
    full_urls = [entry["fullUrl"] for entry in entries]
    _require(len(full_urls) == len(set(full_urls)), "Duplicate fullUrl in FHIR R4 bundle.")
    by_url = {entry["fullUrl"]: entry["resource"] for entry in entries}

    service_requests = [e for e in entries if e["resource"]["resourceType"] == "ServiceRequest"]
    doc_refs = [e for e in entries if e["resource"]["resourceType"] == "DocumentReference"]
    provenances = [e for e in entries if e["resource"]["resourceType"] == "Provenance"]
    _require(
        len(service_requests) == 1 and len(provenances) == 1,
        "Bundle must contain exactly one ServiceRequest and one Provenance.",
    )
    for entry in entries:
        _require(
            entry["resource"]["meta"]["tag"] == SYNTHETIC_TAGS,
            "Every bundled resource must carry synthetic and not-assessed tags.",
        )

    sr_url = service_requests[0]["fullUrl"]
    sr = service_requests[0]["resource"]
    doc_urls = [entry["fullUrl"] for entry in doc_refs]
    _require(
        [ref["reference"] for ref in sr["supportingInfo"]] == doc_urls,
        "ServiceRequest.supportingInfo must reference only the bundled DocumentReferences.",
    )

    decoded_docs = []
    for entry in doc_refs:
        doc = entry["resource"]
        attachment = doc["content"][0]["attachment"]
        try:
            decoded_bytes = base64.b64decode(attachment["data"], validate=True)
            decoded_text = decoded_bytes.decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise FhirContractError("Invalid base64 UTF-8 attachment payload.") from exc
        expected_hash = base64.b64encode(
            hashlib.sha1(decoded_bytes, usedforsecurity=False).digest()
        ).decode("ascii")
        _require(
            len(decoded_bytes) == attachment["size"] and attachment["hash"] == expected_hash,
            "Attachment size or SHA-1 digest mismatch.",
        )
        decoded_docs.append((doc, decoded_text))

    prov = provenances[0]["resource"]
    expected_targets = [sr_url, *doc_urls]
    _require(
        [ref["reference"] for ref in prov["target"]] == expected_targets
        and all(ref["reference"] in by_url for ref in prov["target"]),
        "Provenance targets must match bundled ServiceRequest and DocumentReferences.",
    )
    agent_roles = [agent["type"]["coding"][0]["code"] for agent in prov["agent"]]
    agent_ids = [agent["who"]["identifier"]["value"] for agent in prov["agent"]]
    _require(
        agent_roles == ["coordinator", "clinician"] and agent_ids[0] != agent_ids[1],
        "Provenance must record separate coordinator and clinician review agents.",
    )

    if expected_export_body is not None:
        packet = _validate_export_body(expected_export_body)
        export_sha256 = input_digest(expected_export_body)
        _require(
            bundle["identifier"] == {"system": BUNDLE_IDENTIFIER_SYSTEM, "value": export_sha256},
            "Bundle identifier must match the exact export body digest.",
        )
        _require(
            len(decoded_docs) == len(packet["documents"]),
            "DocumentReference count does not match packet documents.",
        )
        for (doc_res, decoded_text), src_doc in zip(decoded_docs, packet["documents"], strict=True):
            _require(
                doc_res["masterIdentifier"]["value"] == src_doc["document_id"]
                and doc_res["language"] == src_doc["language"]
                and decoded_text == src_doc["text"],
                "Bundled DocumentReference content diverged from immutable packet text.",
            )
        _require(
            sr["subject"]["identifier"]["value"] == packet["patient"]["synthetic_id"]
            and sr["language"] == packet["language"]
            and sr.get("authoredOn") == packet["referral"]["authored_on"]
            and (sr.get("requester", {}).get("display") == packet["referral"]["referrer"])
            and (
                (sr.get("performer", [{}])[0].get("display") if "performer" in sr else None)
                == packet["referral"]["receiving_service"]
            ),
            "ServiceRequest fields diverged from the reviewed synthetic packet.",
        )
    return bundle


def validate_sandbox_base_url(base_url):
    if not isinstance(base_url, str) or not base_url.strip():
        raise FhirSandboxError("A sandbox base URL is required.")
    parsed = urlparse(base_url.strip())
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise FhirSandboxError("Sandbox URL must not contain credentials, query or fragment.")
    if parsed.scheme == "https":
        if not parsed.hostname:
            raise FhirSandboxError("Sandbox HTTPS URL requires a hostname.")
    elif parsed.scheme == "http":
        if parsed.hostname not in LOOPBACK_HOSTS:
            raise FhirSandboxError("Plaintext HTTP sandbox URL is restricted to loopback hosts.")
    else:
        raise FhirSandboxError("Unsupported sandbox URL scheme.")
    return base_url.strip().rstrip("/")


def idempotency_key_for(envelope, request_id):
    return hashlib.sha256(
        f"{envelope['source_export_sha256']}:{envelope['bundle_sha256']}:{request_id}".encode(
            "ascii"
        )
    ).hexdigest()


class FhirSandboxClient:
    """Isolated FHIR R4 test-server connector with replay-safe reconciliation and redacted logs."""

    def __init__(self, base_url, *, client, auth_token=None, timeout=MAX_SANDBOX_TIMEOUT_SECONDS):
        self.base_url = validate_sandbox_base_url(base_url)
        if not isinstance(timeout, (int, float)) or not 0 < timeout <= MAX_SANDBOX_TIMEOUT_SECONDS:
            raise FhirSandboxError("Sandbox timeout must be between 0 and 5 seconds.")
        self.timeout = float(timeout)
        self._client = client
        self._auth_token = auth_token

    def _headers(self, *, idempotency_key=None, if_none_exist=None):
        headers = {
            "Accept": "application/fhir+json; fhirVersion=4.0",
            "Content-Type": "application/fhir+json; fhirVersion=4.0",
        }
        if self._auth_token:
            headers["Authorization"] = f"Bearer {self._auth_token}"
        if idempotency_key:
            headers["X-Idempotency-Key"] = idempotency_key
        if if_none_exist:
            headers["If-None-Exist"] = if_none_exist
        return headers

    def _parse_bounded_json(self, response):
        if len(response.content) > MAX_SANDBOX_RESPONSE_BYTES:
            raise FhirSandboxError("Sandbox server response exceeded size bound.")
        try:
            return strict_json(response.content)
        except ClinicalContractError as exc:
            raise FhirSandboxError("Sandbox server returned malformed JSON.") from exc

    def _validate_envelope(self, envelope):
        if (
            not isinstance(envelope, dict)
            or envelope.get("schema_version") != EXPORT_ENVELOPE_VERSION
            or envelope.get("fhir_version") != FHIR_VERSION
            or "bundle" not in envelope
        ):
            raise FhirContractError("Invalid FHIR R4 export envelope.")
        validate_fhir_r4_bundle(envelope["bundle"])
        if input_digest(envelope["bundle"]) != envelope.get("bundle_sha256"):
            raise FhirContractError("FHIR R4 bundle digest mismatch.")

    def deliver(self, envelope, *, request_id):
        self._validate_envelope(envelope)
        bundle = envelope["bundle"]
        identifier_token = f"{bundle['identifier']['system']}|{bundle['identifier']['value']}"
        idem_key = idempotency_key_for(envelope, request_id)
        try:
            response = self._client.post(
                f"{self.base_url}/Bundle",
                content=canonical_bytes(bundle),
                headers=self._headers(idempotency_key=idem_key, if_none_exist=identifier_token),
                timeout=self.timeout,
                follow_redirects=False,
            )
        except (httpx.TimeoutException, httpx.TransportError):
            return {
                "status": "unknown_outcome",
                "retry_requires_reconciliation": True,
                "duplicate_prevented": False,
                "idempotency_key": idem_key,
                "bundle_identifier": bundle["identifier"]["value"],
                "http_status": None,
                "server_bundle_id": None,
            }
        if 500 <= response.status_code < 600:
            return {
                "status": "unknown_outcome",
                "retry_requires_reconciliation": True,
                "duplicate_prevented": False,
                "idempotency_key": idem_key,
                "bundle_identifier": bundle["identifier"]["value"],
                "http_status": response.status_code,
                "server_bundle_id": None,
            }
        if response.status_code not in (200, 201):
            raise FhirSandboxError(
                f"Sandbox server rejected FHIR R4 bundle with status {response.status_code}."
            )
        payload = self._parse_bounded_json(response)
        if (
            not isinstance(payload, dict)
            or payload.get("resourceType") != "Bundle"
            or payload.get("identifier") != bundle["identifier"]
            or not isinstance(payload.get("id"), str)
        ):
            raise FhirSandboxError("Sandbox server reply did not verify the submitted bundle.")
        return {
            "status": "delivered",
            "retry_requires_reconciliation": False,
            "duplicate_prevented": False,
            "idempotency_key": idem_key,
            "bundle_identifier": bundle["identifier"]["value"],
            "http_status": response.status_code,
            "server_bundle_id": payload["id"],
        }

    def reconcile(self, envelope, *, request_id):
        """Reconcile an unknown-outcome export without creating duplicate bundles on the server."""
        self._validate_envelope(envelope)
        bundle = envelope["bundle"]
        identifier_token = f"{bundle['identifier']['system']}|{bundle['identifier']['value']}"
        idem_key = idempotency_key_for(envelope, request_id)
        try:
            response = self._client.get(
                f"{self.base_url}/Bundle",
                params={"identifier": identifier_token},
                headers=self._headers(),
                timeout=self.timeout,
                follow_redirects=False,
            )
        except (httpx.TimeoutException, httpx.TransportError):
            return {
                "status": "unknown_outcome",
                "retry_requires_reconciliation": True,
                "duplicate_prevented": False,
                "idempotency_key": idem_key,
                "bundle_identifier": bundle["identifier"]["value"],
                "http_status": None,
                "server_bundle_id": None,
            }
        if response.status_code != 200:
            raise FhirSandboxError(
                f"Sandbox reconciliation lookup failed with status {response.status_code}."
            )
        searchset = self._parse_bounded_json(response)
        if (
            not isinstance(searchset, dict)
            or searchset.get("resourceType") != "Bundle"
            or searchset.get("type") != "searchset"
            or not isinstance(searchset.get("entry", []), list)
        ):
            raise FhirSandboxError("Sandbox reconciliation returned invalid searchset.")
        matches = [
            entry["resource"]
            for entry in searchset.get("entry", [])
            if isinstance(entry, dict)
            and isinstance(entry.get("resource"), dict)
            and entry["resource"].get("resourceType") == "Bundle"
            and entry["resource"].get("identifier") == bundle["identifier"]
            and isinstance(entry["resource"].get("id"), str)
        ]
        if len(matches) > 1:
            raise FhirSandboxError("Duplicate bundle records detected during reconciliation.")
        if len(matches) == 1:
            return {
                "status": "reconciled_existing",
                "retry_requires_reconciliation": False,
                "duplicate_prevented": True,
                "idempotency_key": idem_key,
                "bundle_identifier": bundle["identifier"]["value"],
                "http_status": 200,
                "server_bundle_id": matches[0]["id"],
            }
        return self.deliver(envelope, request_id=request_id)


def _synthetic_reviewed_export(language):
    from clinical.fixtures import traceable_example

    packet, _ = traceable_example(language)
    packet_sha256 = input_digest(packet)
    assessment_sha256 = hashlib.sha256(f"c6-check:{language}:{packet_sha256}".encode()).hexdigest()
    return {
        "schema_version": "synthetic-reviewed-referral-export-v1",
        "classification": "synthetic",
        "clinical_validity": "not_assessed",
        "authorization_scope": "snapshot_at_export_only",
        "packet_id": str(uuid.uuid5(UUID_NAMESPACE, f"packet:{language}")),
        "revision": 1,
        "version": 3,
        "input_sha256": packet_sha256,
        "packet": packet,
        "sources": [
            {"document_id": doc["document_id"], "document_sha256": input_digest(doc)}
            for doc in packet["documents"]
        ],
        "assessment": {
            "administrative_ready": True,
            "assessment_sha256": assessment_sha256,
        },
        "coordinator_review": {
            "review_id": str(uuid.uuid5(UUID_NAMESPACE, f"coord:{language}")),
            "role": "coordinator",
            "comment": "Synthetic offline contract check coordinator review.",
            "assessment_sha256": assessment_sha256,
        },
        "clinician_review": {
            "review_id": str(uuid.uuid5(UUID_NAMESPACE, f"clin:{language}")),
            "role": "clinician",
            "comment": "Synthetic offline contract check clinician review.",
            "input_sha256": packet_sha256,
        },
    }


def run_offline_contract_check():
    """Exercise six-language FHIR R4 mapping, schema validation and mocked reconciliation."""
    languages = ("en", "fa", "nl", "de", "ja", "ar")
    envelopes = {}
    for lang in languages:
        export_body = _synthetic_reviewed_export(lang)
        envelopes[lang] = map_export_to_fhir_r4(export_body, recorded="2026-12-15T00:00:00Z")

    # Mocked sandbox reconciliation drill: first POST times out after server persists,
    # reconciliation finds the persisted record and avoids creating a duplicate.
    stored = {}
    post_count = 0
    get_count = 0
    sample = envelopes["fa"]
    req_id = "11111111-1111-4111-8111-111111111111"

    def handler(request):
        nonlocal post_count, get_count
        if request.method == "POST" and request.url.path == "/fhir/Bundle":
            post_count += 1
            body = strict_json(request.content)
            ident = body["identifier"]["value"]
            stored[ident] = {
                "resourceType": "Bundle",
                "id": "srv-bundle-1",
                "identifier": body["identifier"],
            }
            if post_count == 1:
                raise httpx.ReadTimeout("simulated timeout after server commit")
            return httpx.Response(201, json=stored[ident])
        if request.method == "GET" and request.url.path == "/fhir/Bundle":
            get_count += 1
            token = request.url.params.get("identifier", "")
            value = token.split("|", 1)[-1]
            entries = [{"resource": stored[value]}] if value in stored else []
            return httpx.Response(
                200, json={"resourceType": "Bundle", "type": "searchset", "entry": entries}
            )
        return httpx.Response(404)

    ephemeral_token = secrets.token_urlsafe(24)
    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        sandbox = FhirSandboxClient(
            "http://127.0.0.1:8080/fhir", client=http_client, auth_token=ephemeral_token
        )
        first = sandbox.deliver(sample, request_id=req_id)
        reconciled = sandbox.reconcile(sample, request_id=req_id)

    _require(first["status"] == "unknown_outcome", "Expected unknown_outcome on timeout.")
    _require(
        first["retry_requires_reconciliation"] is True,
        "Expected retry_requires_reconciliation after timeout.",
    )
    _require(
        reconciled["status"] == "reconciled_existing",
        "Expected reconciled_existing on reconciliation.",
    )
    _require(reconciled["duplicate_prevented"] is True, "Expected duplicate_prevented.")
    _require(post_count == 1 and get_count == 1, "Expected exactly 1 POST and 1 GET.")
    _require(
        ephemeral_token not in json.dumps({"first": first, "reconciled": reconciled}),
        "Ephemeral auth token leaked into reconciliation output.",
    )
    return {
        "fhir_version": FHIR_VERSION,
        "profile_version": PROFILE_VERSION,
        "conformance_claim": CONFORMANCE_CLAIM,
        "languages_verified": list(languages),
        "bundle_sha256_by_language": {
            lang: env["bundle_sha256"] for lang, env in envelopes.items()
        },
        "reconciliation_drill": {
            "first_status": first["status"],
            "reconciled_status": reconciled["status"],
            "duplicate_prevented": reconciled["duplicate_prevented"],
            "post_calls": post_count,
            "get_calls": get_count,
        },
        "external_network_calls": 0,
        "model_calls": 0,
        "clinical_validity": "not_assessed",
    }


def main():
    parser = argparse.ArgumentParser(
        description="Offline C6 FHIR R4 synthetic referral mapping and mocked reconciliation check."
    )
    parser.add_argument("--check", action="store_true", required=True)
    parser.parse_args()
    print(json.dumps(run_offline_contract_check()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
