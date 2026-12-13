import copy
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from evaluation.dataset import DATASET_DIRECTORY, load_dataset


class DatasetTests(SimpleTestCase):
    def test_declared_splits_and_default_holdout_exclusion(self):
        dataset = load_dataset()
        self.assertEqual(len(dataset.cases), 60)
        self.assertEqual(len(dataset.select()), 45)
        self.assertEqual(len(dataset.select(("dev",))), 30)
        self.assertFalse(any(case["split"] == "holdout" for case in dataset.select()))
        self.assertEqual(len(dataset.sha256), 64)

    def test_templates_are_disjoint_and_core_families_are_present(self):
        dataset = load_dataset()
        groups = {
            split: {case["template_id"] for case in dataset.select((split,))}
            for split in ["dev", "validation", "holdout"]
        }
        self.assertEqual(len(groups["dev"]), 10)
        self.assertFalse(groups["dev"] & groups["validation"])
        self.assertFalse(groups["dev"] & groups["holdout"])
        self.assertFalse(groups["validation"] & groups["holdout"])

    def test_fixture_builder_reproduces_checked_in_data(self):
        specification = importlib.util.spec_from_file_location(
            "fixture_builder", DATASET_DIRECTORY / "build.py"
        )
        module = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(module)
        self.assertEqual(module.build_dataset()["cases"], list(load_dataset().cases))

    def test_duplicate_case_ids_are_rejected(self):
        original = json.loads((DATASET_DIRECTORY / "cases.json").read_text(encoding="utf-8"))
        corrupted = copy.deepcopy(original)
        corrupted["cases"][1]["id"] = corrupted["cases"][0]["id"]
        real_read = Path.read_bytes

        def read_bytes(path):
            return json.dumps(corrupted).encode() if path.name == "cases.json" else real_read(path)

        with (
            patch.object(Path, "read_bytes", read_bytes),
            self.assertRaisesRegex(ValueError, "unique"),
        ):
            load_dataset()

    def test_unknown_or_empty_split_is_rejected(self):
        dataset = load_dataset()
        for splits in [(), ("development-typo",)]:
            with self.assertRaises(ValueError):
                dataset.select(splits)
