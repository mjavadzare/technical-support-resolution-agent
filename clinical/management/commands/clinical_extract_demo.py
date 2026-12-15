"""Reproduce C3 proposals and the existing review workflow without network calls."""

import copy
import io
import json
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.core.management import BaseCommand, CommandError, call_command

from clinical.contracts import input_digest
from clinical.evidence import FIELDS
from clinical.extraction_fixtures import extraction_example
from clinical.management.commands.clinical_demo import (
    api_client,
    clinical_principal,
    require_isolated_profile,
)
from clinical.models import (
    AdministrativeReview,
    ClinicalOrganization,
    CoordinatorReview,
    ExtractionRun,
)
from support.i18n import LANGUAGES, text
from support.management.commands.showcase import source_identity

ROOT = "/api/clinical/v1/"


def context(data):
    return {
        "request_id": str(uuid4()),
        "expected_version": data["version"],
        "input_sha256": data["input_sha256"],
        "assessment_sha256": data["assessment"]["assessment_sha256"],
    }


def exercise():
    checks, cases = [], []

    def check(name, condition):
        if not condition:
            raise CommandError("Synthetic C3 acceptance failed: " + name)
        checks.append(name)

    def expect(name, response, status):
        check(name, response.status_code == status)
        return response.data

    organization = ClinicalOrganization.objects.create(name="Fictional extraction clinic")
    coordinator = clinical_principal(organization, "coordinator")
    clinician = clinical_principal(organization, "clinician")
    for language in LANGUAGES:
        editing, reviewing = api_client(coordinator, language), api_client(clinician, language)
        packet, evidence = extraction_example(language)
        data = expect(
            language + ": import",
            editing.post(
                ROOT + "workflows/",
                {
                    "request_id": str(uuid4()),
                    "packet": packet,
                    "evidence": evidence,
                },
                format="json",
            ),
            201,
        )
        path = ROOT + f"packets/{data['packet_id']}/"
        body = context(data)
        run = expect(
            language + ": extraction", editing.post(path + "extractions/", body, format="json"), 201
        )
        replay = expect(
            language + ": extraction replay",
            editing.post(path + "extractions/", body, format="json"),
            200,
        )
        check(language + ": exact replay", replay == run)
        check(
            language + ": proposal without model",
            run["result"]["status"] == "proposal" and run["result"]["model_calls"] == 0,
        )
        untouched = expect(language + ": original read", editing.get(path), 200)
        check(
            language + ": proposal grants no review",
            untouched["packet"] == packet
            and untouched["review"] is None
            and untouched["workflow"]["coordinator_review"] is None,
        )
        expect(
            language + ": completion blocked",
            reviewing.post(
                path + "complete/",
                context(data) | {"comment": "Automated synthetic role test only."},
                format="json",
            ),
            409,
        )
        corrected, sources = copy.deepcopy(packet), copy.deepcopy(evidence)
        for field in FIELDS:
            proposal = run["result"]["suggestions"][field]
            if field != "patient_id":
                corrected["referral"][field] = proposal["value"]
            sources[field] = proposal["evidence"]
        revised = expect(
            language + ": explicit correction",
            editing.post(
                path + "revisions/",
                context(data)
                | {
                    "packet": corrected,
                    "evidence": sources,
                    "comment": "Automated acceptance: stage literal source suggestions.",
                },
                format="json",
            ),
            201,
        )
        expect(
            language + ": old extraction rejected",
            editing.post(path + "extractions/", body, format="json"),
            409,
        )
        check(
            language + ": correction has no reviews",
            revised["review"] is None and revised["workflow"]["coordinator_review"] is None,
        )
        newer = ROOT + f"packets/{revised['packet_id']}/"
        accepted = expect(
            language + ": source review",
            editing.post(
                newer + "source-review/",
                context(revised)
                | {
                    "comment": "Automated coordinator source review; no human clinician.",
                },
                format="json",
            ),
            201,
        )
        completed = expect(
            language + ": administrative review",
            reviewing.post(
                newer + "complete/",
                context(accepted)
                | {
                    "comment": "Automated clinician-role administrative review; medical content unassessed.",
                },
                format="json",
            ),
            201,
        )
        exported = expect(
            language + ": reviewed export",
            reviewing.post(newer + "export/", context(completed), format="json"),
            201,
        )
        check(
            language + ": export matches reviewed correction",
            exported["body"]["packet"] == corrected
            and exported["body_sha256"] == input_digest(exported["body"]),
        )
        cases.append(
            {
                "language": language,
                "input_sha256": data["input_sha256"],
                "result_sha256": run["result"]["result_sha256"],
                "suggested_fields": len(FIELDS),
                "reviews_required": 2,
                "reviewed_export_verified": True,
            }
        )
    check("one extraction per replayed request", ExtractionRun.objects.count() == len(LANGUAGES))
    check(
        "separate source and administrative role reviews",
        CoordinatorReview.objects.count() == AdministrativeReview.objects.count() == len(LANGUAGES),
    )
    return {
        "report_version": "clinical-c3-engineering-v1",
        "classification": "authored_synthetic_acceptance",
        "clinical_quality_evidence": False,
        "real_clinician_participants": 0,
        "model_calls": 0,
        "network_calls": 0,
        "cases": cases,
        "checks": checks,
        "checks_passed": len(checks),
    }


class Command(BaseCommand):
    help = (
        "Reproduce C3 local extraction, manual correction and two reviews in a disposable database."
    )

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--language", choices=LANGUAGES, default="en")
        parser.add_argument("--allow-dirty", action="store_true")

    def handle(self, *args, **options):
        require_isolated_profile()
        output = options["output"]
        if output.exists():
            raise CommandError(
                "Use a new report directory; existing results are never overwritten."
            )
        identity = source_identity(options["allow_dirty"])

        def block_network(*args, **kwargs):
            raise AssertionError("Network is forbidden in the synthetic C3 demo.")

        with ExitStack() as stack:
            for target in [
                "socket.create_connection",
                "socket.getaddrinfo",
                "socket.socket.connect",
                "socket.socket.connect_ex",
            ]:
                stack.enter_context(patch(target, side_effect=block_network))
            call_command("migrate", interactive=False, verbosity=0, stdout=io.StringIO())
            report = exercise()
        report.update(
            {
                "code_revision": identity["revision"],
                "working_tree_dirty": identity["working_tree_dirty"],
                "requirements_sha256": identity["requirements_sha256"],
                "report_language": options["language"],
            }
        )
        output.mkdir(parents=True, exist_ok=False)
        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        (output / "report.md").write_text(
            "# "
            + text("Source suggestions", options["language"])
            + "\n\n"
            + text(
                "Draft suggestions only. Generating them does not record a review.",
                options["language"],
            )
            + "\n\nThe proposals require a separate correction and both role reviews before export. "
            + "This report records automated synthetic acceptance, not human or medical evaluation.\n\n"
            + f"Source: {identity['revision']}\n\nChecks passed: {report['checks_passed']}; languages: {len(report['cases'])}; model/network calls: 0.\n",
            encoding="utf-8",
            newline="\n",
        )
        self.stdout.write(
            json.dumps(
                {
                    "output": str(output),
                    "languages": len(report["cases"]),
                    "checks_passed": report["checks_passed"],
                    "model_calls": 0,
                    "network_calls": 0,
                }
            )
        )
