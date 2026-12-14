"""Cross-runtime contract checks against real API serializers, without a model."""

import json
import shutil
import subprocess
import uuid
from unittest import skipUnless

from django.conf import settings
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from support.approvals import review_action
from support.i18n import LANGUAGES
from support.locale_formats import sample_csv
from support.models import InvestigationRun, SelfPilotSession
from support.recovery import execute_retry
from support.replacements import replace_upload
from support.tests.recovery_helpers import make_proposal
from support.tests.replacement_helpers import waiting_ticket

NODE = shutil.which("node")
COMPILED = settings.BASE_DIR / ".frontend-test" / "contracts.cjs"


@skipUnless(NODE and COMPILED.exists(), "Run npm ci && npm test to enable TS/API checks.")
@override_settings(
    OPENAI_API_KEY="", OPENAI_MODEL="", SIMULATOR_ENABLED=True, CELERY_TASK_ALWAYS_EAGER=True
)
class FrontendContractTests(TestCase):
    def test_serializers_across_approval_execution_paused_and_replacement_lifecycles(self):
        client, cases = APIClient(), []

        def collect(name, schema, url):
            response = client.get(url)
            self.assertEqual(response.status_code, 200)
            cases.append({"name": name, "schema": schema, "data": response.json()})

        user, ticket, action = make_proposal()
        client.force_authenticate(user)
        root = f"/api/operator/tickets/{ticket.pk}/"
        collect("identity", "identitySchema", "/api/operator/me/")
        collect("queue", "queueSchema", "/api/operator/tickets/")
        collect("pending", "detailSchema", root)
        review_action(
            user,
            ticket.pk,
            action.pk,
            decision="approve",
            request_hash=action.request_hash,
            expected_job_version=action.expected_job_version,
        )
        collect("authorized", "detailSchema", root)
        with self.captureOnCommitCallbacks(execute=True):
            execute_retry(user, ticket.pk, action.pk, request_hash=action.request_hash)
        collect("executed-and-verified", "detailSchema", root)
        # A stored paused result has no finalized finding, unlike a completed run.
        InvestigationRun.objects.filter(pk=action.run_id).update(
            state="paused", result={"recommendation": {}, "investigation_result": None}
        )
        collect("paused", "detailSchema", root)

        _, operator, waiting = waiting_ticket()
        client.force_authenticate(operator)
        session = SelfPilotSession.objects.create(
            participant=operator,
            organization=waiting.organization,
            ticket=waiting,
            release_id="a" * 40,
            collection_method="automated_acceptance",
        )
        collect("unsubmitted-pilot", "pilotSchema", f"/api/operator/pilots/{session.pk}/")
        collect("waiting-input", "detailSchema", f"/api/operator/tickets/{waiting.pk}/")
        with self.captureOnCommitCallbacks(execute=True):
            replace_upload(
                operator,
                waiting.pk,
                sample_csv("fa"),
                request_id=uuid.uuid4(),
                expected_job_id=waiting.job_id,
                expected_ticket_version=waiting.version,
                expected_job_version=waiting.job.version,
                csv_locale="fa",
            )
        collect("replaced-input", "detailSchema", f"/api/operator/tickets/{waiting.pk}/")
        for language in LANGUAGES:
            collect(language, "catalogSchema", f"/api/i18n/{language}/")
        result = subprocess.run(
            [NODE, "frontend/check-contract.cjs"],
            cwd=settings.BASE_DIR,
            input=json.dumps(cases),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout or result.stderr)
        self.assertEqual(json.loads(result.stdout)["checked"], len(cases))
