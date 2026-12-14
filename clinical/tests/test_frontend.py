import copy
import json
import shutil
import subprocess
from unittest import skipUnless

from django.conf import settings
from django.test import TestCase, override_settings

from clinical.tests import test_workflow as helpers
from clinical.tests.test_api import ROOT

NODE = shutil.which("node")
COMPILED = settings.BASE_DIR / ".frontend-test" / "clinical-contracts.cjs"


@skipUnless(NODE and COMPILED.exists(), "Run npm ci && npm test to enable clinical TS/API checks.")
@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class ClinicalFrontendTests(TestCase):
    setUp = helpers.TraceableWorkflowTests.setUp
    login = helpers.TraceableWorkflowTests.login
    review_body = helpers.TraceableWorkflowTests.review_body
    create = helpers.TraceableWorkflowTests.create
    action = helpers.TraceableWorkflowTests.action
    coordinated = helpers.TraceableWorkflowTests.coordinated
    completed = helpers.TraceableWorkflowTests.completed
    export_body = helpers.TraceableWorkflowTests.export_body
    replacement_body = helpers.TraceableWorkflowTests.replacement_body

    # This one test consumes real serializers; lifecycle coverage lives in the workflow tests.
    def test_real_serializers_and_unicode_hashes_match_typescript_and_tampering_is_rejected(self):
        cases = []
        for language in ["en", "fa", "nl", "de", "ja", "ar"]:
            data = self.completed(language)
            cases.append({"name": language, "schema": "clinicalDetailSchema", "data": data})
            exported = self.action(data, "export", self.export_body(data)).data
            cases.append(
                {
                    "name": language + "-export",
                    "schema": "clinicalExportSchema",
                    "data": exported,
                    "detail": data,
                }
            )
            self.login(self.coordinator)
            newer = self.action(data, "revisions", self.replacement_body(data)).data
            historical = self.client.get(ROOT + f"packets/{data['packet_id']}/").data
            for name, value in [("revision", newer), ("historical", historical)]:
                cases.append(
                    {"name": language + name, "schema": "clinicalDetailSchema", "data": value}
                )
            for label, mutate in [
                ("false-export", lambda x: x.update(export_available=False)),
                ("false-hash", lambda x: x.update(input_sha256="0" * 64)),
                ("source-content", lambda x: x["packet"]["documents"][0].update(text="fabricated")),
                (
                    "offset",
                    lambda x: x["assessment"]["traceability"]["evidence"]["patient_id"].update(
                        start=0
                    ),
                ),
                ("coordinator", lambda x: x["workflow"].update(coordinator_review=None)),
            ]:
                altered = copy.deepcopy(data)
                mutate(altered)
                cases.append(
                    {
                        "name": language + label,
                        "schema": "clinicalDetailSchema",
                        "data": altered,
                        "rejects": True,
                    }
                )
            altered = copy.deepcopy(exported)
            altered["body"]["packet"]["documents"][0]["text"] += " tampered"
            cases.append(
                {
                    "name": language + "-tampered-export",
                    "schema": "clinicalExportSchema",
                    "data": altered,
                    "detail": data,
                    "rejects": True,
                }
            )
        result = subprocess.run(
            [NODE, "frontend/check-clinical-contract.cjs"],
            cwd=settings.BASE_DIR,
            input=json.dumps(cases),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout or result.stderr)
        self.assertEqual(json.loads(result.stdout)["checked"], 60)
