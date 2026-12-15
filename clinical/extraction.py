"""Bounded, snapshot-local retrieval and untrusted administrative proposals."""

import re
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from clinical.contracts import ClinicalContractError, canonical_bytes, input_digest, validate_packet
from clinical.evidence import FIELDS
from clinical.pipeline import source_digest
from clinical.source_context import inspect_sources

VERSION = "administrative-extraction-v2"
MAX_CHUNKS = 12
MAX_INPUT_BYTES = 12_000
TIMEOUT = 5
MAX_OUTPUT_TOKENS = 900
UNKNOWN_VALUES = frozenset({"unknown", "نامشخص", "onbekend", "unbekannt", "不明", "غير معروف", "?"})
# The first spelling is the authored example label. Later entries are retrieval cues.
LABELS = {
    "en": ("Patient identifier", "Referrer", "Receiving service", "Authored date"),
    "fa": ("شناسه بیمار", "ارجاع‌دهنده", "مرکز دریافت‌کننده", "تاریخ نگارش"),
    "nl": ("Patiëntidentificatie", "Verwijzer", "Ontvangende afdeling", "Documentdatum"),
    "de": ("Patientenkennung", "Überweisende Stelle", "Empfangende Abteilung", "Erstellungsdatum"),
    "ja": ("患者識別子", "紹介元", "受入部門", "作成日"),
    "ar": ("معرف المريض", "الجهة المحيلة", "الجهة المستقبلة", "تاريخ الإنشاء"),
}
CUES = {
    "patient_id": ("patient", "بیمار", "patiënt", "patienten", "患者", "المريض"),
    "referrer": ("referred by", "ارجاع از", "verwezen door", "überwiesen von", "紹介元", "أحيل من"),
    "receiving_service": (
        "referred to",
        "ارجاع به",
        "verwezen naar",
        "überwiesen an",
        "紹介先",
        "أحيل إلى",
    ),
    "authored_on": (
        "document date",
        "تاریخ سند",
        "gedateerd",
        "datiert",
        "文書日付",
        "تاريخ المستند",
    ),
}


class ExtractionFailure(Exception):
    def __init__(self, code, usage=None):
        self.code = code
        self.usage = usage
        super().__init__(code)


@dataclass(frozen=True)
class ProviderReply:
    data: dict
    model_calls: int = 0
    usage: dict | None = None


def labelled(line):
    """Only explicit label/value lines are interpreted by the offline baseline."""
    match = re.fullmatch(r"\s*([^:：\n]+)[:：][ \t]*(.*?)[ \t]*", line.rstrip("\r\n"))
    if not match:
        return None
    label, value = match.groups()
    for labels in LABELS.values():
        for field, spelling in zip(FIELDS, labels, strict=True):
            if label.strip().casefold() == spelling.casefold():
                return field, value, match.start(2)
    return None


def retrieve(payload, source_context=None):
    chunks, truncated = [], False
    explicit = {field: set() for field in FIELDS}
    context = source_context or inspect_sources(payload)
    eligible = {doc["document_id"] for doc in context["documents"] if doc["eligible"]}
    for doc in payload["documents"]:
        if doc["document_id"] not in eligible:
            continue
        start = 0
        for line in doc["text"].splitlines(keepends=True):
            parsed = labelled(line)
            if parsed and parsed[1] and parsed[1].casefold() not in UNKNOWN_VALUES:
                explicit[parsed[0]].add(parsed[1])
            folded = line.casefold()
            fields = [
                field
                for index, field in enumerate(FIELDS)
                if any(label[index].casefold() in folded for label in LABELS.values())
                or any(cue.casefold() in folded for cue in CUES[field])
            ]
            if fields:
                chunk = {
                    "chunk_id": f"{doc['document_id']}:{start}",
                    "document_id": doc["document_id"],
                    "document_sha256": input_digest(doc),
                    "start": start,
                    "end": start + len(line),
                    "text": line,
                    "fields": fields,
                }
                if (
                    len(line) > 500
                    or len(chunks) >= MAX_CHUNKS
                    or len(canonical_bytes({"untrusted_chunks": chunks + [chunk]}))
                    > MAX_INPUT_BYTES
                ):
                    truncated = True
                else:
                    chunks.append(chunk)
            start += len(line)
    return chunks, explicit, truncated


class LiteralLabelProvider:
    name = "literal-label-baseline"
    model_calls_per_step = 0

    def extract(self, chunks):
        candidates = {field: [] for field in FIELDS}
        for chunk in chunks:
            parsed = labelled(chunk["text"])
            if parsed and parsed[1]:
                field, value, offset = parsed
                candidates[field].append(
                    {
                        "value": value,
                        "chunk_id": chunk["chunk_id"],
                        "start": chunk["start"] + offset,
                        "end": chunk["start"] + offset + len(value),
                    }
                )
        return ProviderReply(
            {
                field: values[0] if len({v["value"] for v in values}) == 1 else None
                for field, values in candidates.items()
            }
        )


def extract(payload, provider=None):
    """One bounded provider step. It receives retrieved text, never structured answers."""
    validate_packet(payload)
    provider = provider or LiteralLabelProvider()
    source_context = inspect_sources(payload)
    chunks, explicit, truncated = retrieve(payload, source_context)
    implementation = input_digest(
        {
            "extraction_sha256": source_digest(Path(__file__)),
            "source_context_sha256": source_context["policy_sha256"],
        }
    )
    nulls = {field: None for field in FIELDS}
    result = {
        "schema_version": VERSION,
        "classification": "synthetic",
        "input_sha256": input_digest(payload),
        "provider": provider.name,
        "provider_fingerprint": getattr(provider, "fingerprint", implementation),
        "implementation_sha256": implementation,
        "source_context": source_context,
        "retrieval_sha256": input_digest(chunks),
        "chunks": chunks,
        "suggestions": nulls.copy(),
        "status": "manual_review",
        "issues": [],
        "model_calls": 0,
        "usage": None,
        "bounds": {
            "max_chunks": MAX_CHUNKS,
            "max_input_bytes": MAX_INPUT_BYTES,
            "max_model_calls": 1,
            "timeout_seconds": TIMEOUT,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
        },
        "clinical_validity": "not_assessed",
    }

    def issue(code, field=None):
        result["issues"].append({"code": code, "field": field})

    if any(
        doc["patient_reference"] != payload["patient"]["synthetic_id"]
        for doc in payload["documents"]
    ):
        # Metadata cannot be repaired by guessing from another document.
        result["chunks"] = []
        result["retrieval_sha256"] = input_digest([])
        issue("SUBJECT_CONFLICT")
    elif truncated:
        issue("RETRIEVAL_LIMIT")
    elif not chunks:
        issue(
            "SOURCE_CONTEXT_REQUIRES_REVIEW"
            if any(not d["eligible"] for d in source_context["documents"])
            else "NO_RETRIEVED_SOURCES"
        )
    else:
        if any(not d["eligible"] for d in source_context["documents"]):
            issue("SOURCE_CONTEXT_REQUIRES_REVIEW")
        started = time.monotonic()
        try:
            result["model_calls"] = provider.model_calls_per_step
            reply = provider.extract(chunks)
            if type(reply.model_calls) is not int or reply.model_calls not in (0, 1):
                raise ExtractionFailure("INVALID_OUTPUT")
            result["model_calls"], result["usage"] = reply.model_calls, reply.usage
            if time.monotonic() - started > TIMEOUT:
                raise ExtractionFailure("PROVIDER_TIMEOUT")
            proposed = reply.data
            if (
                len(canonical_bytes(proposed)) > 8192
                or not isinstance(proposed, dict)
                or set(proposed) != set(FIELDS)
            ):
                raise ExtractionFailure("INVALID_OUTPUT")
            by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
            for field, item in proposed.items():
                if len(explicit[field]) > 1:
                    issue("CONFLICTING_VALUES", field)
                    continue
                if item is None:
                    issue("UNKNOWN_FIELD", field)
                    continue
                if not isinstance(item, dict) or set(item) != {"value", "chunk_id", "start", "end"}:
                    raise ExtractionFailure("INVALID_OUTPUT")
                value, start, end = item["value"], item["start"], item["end"]
                chunk = by_id.get(item["chunk_id"]) if isinstance(item["chunk_id"], str) else None
                if (
                    not isinstance(value, str)
                    or not 1 <= len(value) <= 120
                    or type(start) is not int
                    or type(end) is not int
                    or not chunk
                    or field not in chunk["fields"]
                    or not chunk["start"] <= start < end <= chunk["end"]
                    or chunk["text"][start - chunk["start"] : end - chunk["start"]] != value
                    or (field == "patient_id" and value != payload["patient"]["synthetic_id"])
                ):
                    raise ExtractionFailure("UNSUPPORTED_SOURCE")
                if value.casefold() in UNKNOWN_VALUES:
                    issue("UNKNOWN_FIELD", field)
                    continue
                if field == "authored_on":
                    try:
                        if len(value) != 10 or date.fromisoformat(value).isoformat() != value:
                            raise ValueError()
                    except ValueError:
                        issue("UNKNOWN_FIELD", field)
                        continue
                # Reuse strict packet text/date bounds before returning a suggestion.
                candidate = {**payload, "referral": {**payload["referral"]}}
                if field != "patient_id":
                    candidate["referral"][field] = value
                    validate_packet(candidate)
                result["suggestions"][field] = {
                    "value": value,
                    "evidence": {
                        "document_id": chunk["document_id"],
                        "document_sha256": chunk["document_sha256"],
                        "start": start,
                        "end": end,
                    },
                }
            result["status"] = "proposal" if not result["issues"] else "manual_review"
        except ExtractionFailure as exc:
            result["suggestions"] = nulls.copy()
            if exc.usage is not None:
                result["usage"] = exc.usage
            issue(exc.code)
        except (ClinicalContractError, TypeError, ValueError):
            result["suggestions"] = nulls.copy()
            issue("INVALID_OUTPUT")
    return {**result, "result_sha256": input_digest(result)}
