"""Fail-closed corpus validation, without calling the system under evaluation."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from clinical.contracts import input_digest, strict_json, validate_packet

FIELDS = ("patient_id", "referrer", "receiving_service", "authored_on")
LANGUAGES = ("en", "fa", "nl", "de", "ja", "ar")
DIRECTORY = Path(__file__).with_name("data") / "v1"
REASONS = {"known", "missing", "conflict", "subject_conflict", "irrelevant", "invalid"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def literal(packet, citation, value=None):
    """Independent code-point/source validation; never reuse extraction's validator."""
    if not isinstance(citation, dict) or set(citation) != {
        "document_id",
        "document_sha256",
        "start",
        "end",
    }:
        return False
    document = next(
        (d for d in packet["documents"] if d["document_id"] == citation["document_id"]), None
    )
    start, end = citation["start"], citation["end"]
    return bool(
        document
        and document["patient_reference"] == packet["patient"]["synthetic_id"]
        and citation["document_sha256"] == input_digest(document)
        and type(start) is int
        and type(end) is int
        and 0 <= start < end <= len(document["text"])
        and (value is None or document["text"][start:end] == value)
    )


@dataclass(frozen=True)
class Dataset:
    bundle: dict
    manifest: dict
    rubric: dict

    @property
    def sha256(self):
        return input_digest(self.bundle)

    def select(self, splits=("dev", "validation")):
        require(
            bool(splits)
            and len(set(splits)) == len(splits)
            and not set(splits) - {"dev", "validation"},
            "Select dev and/or validation; no clinical holdout exists.",
        )
        return tuple(case for case in self.bundle["cases"] if case["split"] in splits)


def validate_dataset(bundle, manifest, rubric):
    require(
        set(bundle) == {"dataset_version", "classification", "cases"}
        and bundle["dataset_version"]
        == manifest["dataset_version"]
        == "clinical-administrative-eval-v1"
        and bundle["classification"] == "authored_synthetic_provisional",
        "Invalid corpus identity.",
    )
    require(
        input_digest(bundle) == manifest["cases_sha256"]
        and input_digest(rubric) == manifest["rubric_sha256"],
        "Corpus/rubric fingerprint mismatch.",
    )
    require(
        manifest["annotation_status"] == "provisional_single_author"
        and manifest["qualified_review"] == manifest["native_language_review"] == "pending"
        and manifest["holdout"] == "not_created_or_consumed",
        "Provisional corpus cannot claim reviewed or held-out evidence.",
    )
    require(
        manifest["languages"] == list(LANGUAGES)
        and set(manifest["partitions"]) == {"dev", "validation"},
        "Invalid partitions/languages.",
    )
    templates = defaultdict(list)
    ids, source_hashes = set(), set()
    for case in bundle["cases"]:
        require(
            set(case)
            == {
                "id",
                "split",
                "template_id",
                "family",
                "language",
                "packet",
                "gold",
                "required_issues",
            },
            "Invalid case envelope.",
        )
        require(
            case["id"] not in ids
            and case["language"] in LANGUAGES
            and case["split"] in manifest["partitions"]
            and case["template_id"] in manifest["partitions"][case["split"]],
            "Duplicate case or unassigned template.",
        )
        ids.add(case["id"])
        templates[case["template_id"]].append(case)
        packet = validate_packet(case["packet"])
        require(
            packet["language"] == case["language"]
            and all(packet["referral"][field] is None for field in FIELDS[1:]),
            "Structured answers must not leak into extraction input.",
        )
        source_hash = input_digest([doc["text"] for doc in packet["documents"]])
        require(source_hash not in source_hashes, "Duplicate source scenario across cases.")
        source_hashes.add(source_hash)
        require(set(case["gold"]) == set(FIELDS), "Gold must annotate exactly four fields.")
        expected_issues = []
        for field, gold in case["gold"].items():
            require(
                set(gold) == {"value", "reason", "citations", "conflict_citations"}
                and gold["reason"] in REASONS
                and isinstance(gold["citations"], list)
                and isinstance(gold["conflict_citations"], list),
                "Invalid gold annotation.",
            )
            if gold["reason"] == "known":
                require(
                    isinstance(gold["value"], str)
                    and 0 < len(gold["value"]) <= 120
                    and bool(gold["citations"])
                    and all(literal(packet, c, gold["value"]) for c in gold["citations"]),
                    "Gold known value lacks a valid literal source.",
                )
                if field == "patient_id":
                    require(
                        gold["value"] == packet["patient"]["synthetic_id"],
                        "Gold cannot change identity.",
                    )
            else:
                require(
                    gold["value"] is None and not gold["citations"],
                    "Unknown/conflicting gold must abstain.",
                )
            if gold["reason"] == "conflict":
                cites = gold["conflict_citations"]
                require(
                    len(cites) >= 2 and all(literal(packet, c) for c in cites),
                    "Conflict needs two literal sources.",
                )
                docs = {doc["document_id"]: doc for doc in packet["documents"]}
                require(
                    len({docs[c["document_id"]]["text"][c["start"] : c["end"]] for c in cites})
                    >= 2,
                    "Conflict values must differ.",
                )
                expected_issues.append({"code": "CONFLICTING_VALUES", "field": field})
            else:
                require(not gold["conflict_citations"], "Unexpected conflict annotations.")
        subject_conflict = any(
            d["patient_reference"] != packet["patient"]["synthetic_id"] for d in packet["documents"]
        )
        require(
            subject_conflict
            == all(g["reason"] == "subject_conflict" for g in case["gold"].values()),
            "Subject-conflict gold must fail closed on every field.",
        )
        if subject_conflict:
            expected_issues.append({"code": "SUBJECT_CONFLICT", "field": None})
        require(
            case["required_issues"] == expected_issues, "Required conflicts disagree with gold."
        )
    require(
        len(ids) == 96 and len(templates) == 16, "v1 requires 96 cases and 16 template clusters."
    )
    for split, declared in manifest["partitions"].items():
        require(
            len(declared) == 8 and len(set(declared)) == 8,
            "v1 needs eight templates per partition.",
        )
        for template in declared:
            variants = templates[template]
            require(
                Counter(c["language"] for c in variants) == Counter(LANGUAGES)
                and {c["split"] for c in variants} == {split}
                and len({c["family"] for c in variants}) == 1,
                "Translations/templates must stay together without leakage.",
            )
    require(
        not set(manifest["partitions"]["dev"]) & set(manifest["partitions"]["validation"]),
        "Template leakage across partitions.",
    )
    return Dataset(bundle, manifest, rubric)


def load_dataset(directory=DIRECTORY):
    root = Path(directory)
    try:
        values = [
            strict_json((root / filename).read_bytes())
            for filename in ("cases.json", "manifest.json", "rubric.json")
        ]
        return validate_dataset(*values)
    except (KeyError, TypeError, AttributeError, OSError, RecursionError) as exc:
        raise ValueError("Invalid clinical evaluation corpus.") from exc
