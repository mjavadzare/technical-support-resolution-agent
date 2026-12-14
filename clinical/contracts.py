"""Bounded local schema validation. No remote references, extraction or inference."""

import hashlib
import json
import math
import unicodedata
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

MAX_PACKET_BYTES = 65_536
SCHEMA_PATH = Path(__file__).with_name("contracts") / "packet-v1.schema.json"
V2_SCHEMA_PATH = SCHEMA_PATH.with_name("packet-v2.schema.json")
SCHEMA_PATHS = {
    "clinical-referral-packet-v1": SCHEMA_PATH,
    "clinical-referral-packet-v2": V2_SCHEMA_PATH,
}


class ClinicalContractError(ValueError):
    pass


def _object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ClinicalContractError("Duplicate JSON keys are not accepted.")
        value[key] = item
    return value


def _constant(value):
    raise ClinicalContractError("Non-finite JSON numbers are not accepted.")


def _number(value):
    number = float(value)
    if not math.isfinite(number):
        _constant(value)
    return number


def strict_json(raw):
    try:
        return json.loads(
            raw, object_pairs_hook=_object, parse_constant=_constant, parse_float=_number
        )
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ClinicalContractError("A valid JSON object is required.") from exc


def canonical_bytes(value):
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise ClinicalContractError("The packet is not valid bounded JSON.") from exc


def input_digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


@lru_cache(maxsize=2)
def validator(schema_version="clinical-referral-packet-v1"):
    schema = json.loads(SCHEMA_PATHS[schema_version].read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def validate_packet(value):
    raw = canonical_bytes(value)
    if len(raw) > MAX_PACKET_BYTES:
        raise ClinicalContractError("The synthetic packet exceeds its size limit.")
    version = value.get("schema_version") if isinstance(value, dict) else None
    if (
        not isinstance(version, str)
        or version not in SCHEMA_PATHS
        or not validator(version).is_valid(value)
    ):
        # Never echo untrusted values, unknown keys or jsonschema's raw error messages.
        raise ClinicalContractError("The packet does not match the synthetic referral contract.")
    identifiers = [document["document_id"] for document in value["documents"]]
    if len(identifiers) != len(set(identifiers)):
        raise ClinicalContractError("Document identifiers must be unique within a packet.")

    def inspect(item, *, multiline=False):
        if isinstance(item, dict):
            for key, child in item.items():
                inspect(child, multiline=key == "text")
        elif isinstance(item, list):
            for child in item:
                inspect(child)
        elif isinstance(item, str):
            if any(
                (unicodedata.category(char) == "Cc" and not (multiline and char in "\n\r\t"))
                or (unicodedata.category(char) == "Cf" and char not in "\u200c\u200d")
                for char in item
            ):
                raise ClinicalContractError("Unsupported control characters in the packet.")

    inspect(value)
    return value
