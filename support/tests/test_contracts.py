import copy
import json

from django.conf import settings
from django.test import SimpleTestCase
from jsonschema import Draft202012Validator


class InvestigationContractTests(SimpleTestCase):
    def setUp(self):
        directory = settings.BASE_DIR / "contracts"
        schema = json.loads(
            (directory / "investigation-result.schema.json").read_text(encoding="utf-8")
        )
        Draft202012Validator.check_schema(schema)
        self.validator = Draft202012Validator(schema)
        self.examples = {
            path.stem: json.loads(path.read_text(encoding="utf-8"))
            for path in (directory / "examples").glob("*.json")
        }

    def test_published_examples_remain_valid(self):
        self.assertEqual(len(self.examples), 4)
        for name, value in self.examples.items():
            with self.subTest(example=name):
                self.validator.validate(value)

    def test_resolution_requires_verification(self):
        value = copy.deepcopy(self.examples["verified-resolution"])
        value["verification"] = None
        self.assertTrue(list(self.validator.iter_errors(value)))

    def test_arbitrary_operation_is_not_a_valid_action(self):
        value = copy.deepcopy(self.examples["transient-failure"])
        value["proposed_action"]["operation"] = "run_shell"
        self.assertTrue(list(self.validator.iter_errors(value)))
