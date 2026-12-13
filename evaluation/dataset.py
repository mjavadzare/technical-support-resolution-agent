import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from jsonschema import Draft202012Validator

DATASET_DIRECTORY = Path(__file__).parent / "datasets" / "v1"
EXPECTED_SPLITS = {"dev": 30, "validation": 15, "holdout": 15}


@dataclass(frozen=True)
class Dataset:
    version: str
    sha256: str
    cases: tuple[dict, ...]

    def select(self, splits=("dev", "validation")):
        if not splits or set(splits) - set(EXPECTED_SPLITS):
            raise ValueError("Unknown or empty dataset split selection.")
        return tuple(case for case in self.cases if case["split"] in splits)


def load_dataset(directory=DATASET_DIRECTORY):
    directory = Path(directory)
    raw = (directory / "cases.json").read_bytes()
    value = json.loads(raw)
    schema = json.loads((directory / "schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(value)
    cases = value["cases"]
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Scenario identifiers must be unique.")
    if Counter(case["split"] for case in cases) != EXPECTED_SPLITS:
        raise ValueError("Dataset must contain the declared 30/15/15 split.")
    templates, families = defaultdict(set), defaultdict(set)
    for case in cases:
        templates[case["template_id"]].add(case["split"])
        families[case["split"]].add(case["family"])
    if len(templates) != 20 or any(len(splits) != 1 for splits in templates.values()):
        raise ValueError("The 20 semantic templates must be disjoint across splits.")
    template_counts = Counter(case["template_id"] for case in cases)
    if any(count != 3 for count in template_counts.values()):
        raise ValueError("Each semantic template must have three variants.")
    for split in EXPECTED_SPLITS:
        if not {"input", "queue", "dependency", "report"} <= families[split]:
            raise ValueError(f"Split {split} does not cover the core workflows.")
    return Dataset(value["dataset_version"], hashlib.sha256(raw).hexdigest(), tuple(cases))
