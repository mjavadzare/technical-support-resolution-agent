"""Exercise the real C1 API in a disposable database; export no credentials."""

import hashlib
import io
import json
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from clinical.models import (
    AdministrativeReview,
    ClinicalMembership,
    ClinicalOrganization,
    ReferralPacket,
)
from support.demo import ensure_organization, ensure_principal
from support.i18n import LANGUAGES, text
from support.management.commands.showcase import source_identity
from support.models import Membership, ModelCall, Ticket

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "v1" / "packets.json"
ROOT = "/api/clinical/v1/"


def require_isolated_profile():
    if (
        not getattr(settings, "CLINICAL_DEMO_ISOLATED", False)
        or not settings.CLINICAL_SANDBOX_ENABLED
        or connection.vendor != "sqlite"
        or connection.settings_dict["NAME"] != ":memory:"
        or settings.OPENAI_API_KEY
        or settings.OPENAI_MODEL
        or settings.CELERY_BROKER_URL != "memory://"
        or settings.ALLOWED_HOSTS != ["testserver"]
    ):
        raise CommandError(
            "Use --settings=support_agent.clinical_demo_settings for the disposable C1 demo."
        )


def api_client(user, language):
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION="Token " + Token.objects.get_or_create(user=user)[0].key,
        HTTP_ACCEPT_LANGUAGE=language,
    )
    return client


def clinical_principal(organization, role):
    user = get_user_model().objects.create_user(username="synthetic-clinical-" + uuid4().hex)
    user.set_unusable_password()
    user.save(update_fields=["password"])
    ClinicalMembership.objects.create(user=user, organization=organization, role=role)
    return user


def exercise_api():
    checks = []

    def check(name, condition):
        if not condition:
            raise CommandError("Synthetic C1 acceptance failed: " + name)
        checks.append(name)

    def expect(name, response, status):
        check(name, response.status_code == status)
        return response.data

    fixtures = json.loads(FIXTURES.read_text("utf-8"))
    check(
        "authored synthetic fixture classification",
        fixtures["classification"] == "authored_synthetic_examples",
    )
    organization = ClinicalOrganization.objects.create(name="Fictional referral clinic")
    foreign_organization = ClinicalOrganization.objects.create(name="Other fictional clinic")
    coordinator = clinical_principal(organization, "coordinator")
    clinician = clinical_principal(organization, "clinician")
    foreign = clinical_principal(foreign_organization, "clinician")
    case_results, first_data, first_body = [], None, None
    for case in fixtures["cases"]:
        language = case["packet"]["language"]
        importing, reviewing = api_client(coordinator, language), api_client(clinician, language)
        body = {"request_id": str(uuid4()), "packet": case["packet"]}
        data = expect(
            case["id"] + ": import", importing.post(ROOT + "packets/", body, format="json"), 201
        )
        replay = expect(
            case["id"] + ": import replay",
            importing.post(ROOT + "packets/", body, format="json"),
            200,
        )
        check(
            case["id"] + ": same immutable packet on replay",
            replay["packet_id"] == data["packet_id"],
        )
        observed = [issue["code"] for issue in data["assessment"]["issues"]]
        check(
            case["id"] + ": expected independent fixture issues",
            observed == case["expected_issue_codes"],
        )
        check(case["id"] + ": input and nulls preserved", data["packet"] == case["packet"])
        review_body = {
            "request_id": str(uuid4()),
            "expected_version": data["version"],
            "input_sha256": data["input_sha256"],
            "assessment_sha256": data["assessment"]["assessment_sha256"],
            "comment": "Authored synthetic acceptance; administrative completeness only.",
        }
        url = ROOT + f"packets/{data['packet_id']}/"
        expect(
            case["id"] + ": coordinator cannot complete",
            importing.post(url + "complete/", review_body, format="json"),
            404,
        )
        response = reviewing.post(url + "complete/", review_body, format="json")
        ready = not case["expected_issue_codes"]
        if ready:
            completed = expect(case["id"] + ": clinician administrative review", response, 201)
            check(
                case["id"] + ": exact-context review",
                completed["review"]["input_sha256"] == data["input_sha256"]
                and completed["version"] == 2,
            )
            repeated = expect(
                case["id"] + ": completion replay",
                reviewing.post(url + "complete/", review_body, format="json"),
                200,
            )
            check(
                case["id"] + ": same review on replay",
                repeated["review"]["review_id"] == completed["review"]["review_id"],
            )
            if first_data is None:
                first_data, first_body = data, review_body
        else:
            denied = expect(case["id"] + ": incomplete packet blocked", response, 409)
            check(
                case["id"] + ": blocker policy",
                denied["error"]["code"] == "CLINICAL_PACKET_INCOMPLETE",
            )
        final = expect(case["id"] + ": detail", reviewing.get(url), 200)
        check(
            case["id"] + ": no clinical-validity or export claim",
            final["clinical_validity"] == "not_assessed" and final["export_available"] is False,
        )
        case_results.append(
            {
                "case_id": case["id"],
                "language": language,
                "classification": "synthetic",
                "state": final["state"],
                "input_sha256": data["input_sha256"],
                "assessment_sha256": data["assessment"]["assessment_sha256"],
                "issue_codes": observed,
                "issue_messages": [issue["message"] for issue in data["assessment"]["issues"]],
                "data_quality": data["assessment"]["data_quality"],
                "sources": data["assessment"]["sources"],
                "provenance": data["assessment"]["provenance"],
                "import_replay_created_packet": False,
                "completion_replay_created_review": False if ready else None,
            }
        )
    check("at least one complete authored case", first_data is not None)
    foreign_client = api_client(foreign, "en")
    url = ROOT + f"packets/{first_data['packet_id']}/"
    expect("cross-organization read denied", foreign_client.get(url), 404)
    expect(
        "cross-organization completion denied",
        foreign_client.post(url + "complete/", first_body, format="json"),
        404,
    )
    support_user = ensure_principal(
        "synthetic-support-only",
        ensure_organization("synthetic-support-only"),
        Membership.Role.OPERATOR,
    )
    expect(
        "support role grants no clinical access",
        api_client(support_user, "en").get(ROOT + "me/"),
        404,
    )
    expect(
        "clinical role grants no support access",
        api_client(clinician, "en").get("/api/operator/me/"),
        404,
    )
    expect(
        "clinician cannot import",
        api_client(clinician, "en").post(ROOT + "packets/", body, format="json"),
        404,
    )
    check(
        "import replays did not create more packets",
        ReferralPacket.objects.count() == len(fixtures["cases"]),
    )
    ready_count = sum(not case["expected_issue_codes"] for case in fixtures["cases"])
    check(
        "only complete cases have one review", AdministrativeReview.objects.count() == ready_count
    )
    check("support business workflow untouched", Ticket.objects.count() == 0)
    check("zero persisted model calls", ModelCall.objects.count() == 0)
    return {
        "measurement_scope": "synthetic_administrative_contract_acceptance",
        "clinical_quality_evidence": False,
        "participant_evidence": False,
        "fixture_version": fixtures["fixture_version"],
        "fixture_sha256": hashlib.sha256(FIXTURES.read_bytes()).hexdigest(),
        "cases": case_results,
        "case_count": len(case_results),
        "administratively_complete": ready_count,
        "blocked": len(case_results) - ready_count,
        "checks": checks,
        "checks_passed": len(checks),
        "model_calls": 0,
        "database": "disposable sqlite :memory:",
        "export_available": False,
    }


def markdown_report(report, language):
    def tr(value):
        return text(value, language)

    lines = [
        "# " + tr("Clinical referral sandbox · C1"),
        "",
        tr(
            "Authored synthetic examples only. Medical content and clinical usefulness are not assessed."
        ),
        "",
        f"{tr('Cases')}: {report['case_count']} · {tr('Checks passed')}: {report['checks_passed']} · {tr('Model calls')}: 0",
        "",
        "| "
        + " | ".join(
            tr(label)
            for label in [
                "Language",
                "Complete packet",
                "Unknown metadata",
                "Patient-reference mismatch",
            ]
        )
        + " |",
        "| --- | --- | --- | --- |",
    ]
    for name in LANGUAGES.values():
        lines.append(
            "| "
            + " | ".join([name, tr("Administratively complete"), tr("Blocked"), tr("Blocked")])
            + " |"
        )
    lines.extend(
        [
            "",
            tr(
                "Completion requires the clinician role, the exact packet hash, version and assessment context."
            ),
            "",
            tr(
                "Missing values remain unknown. A patient-reference mismatch blocks administrative completion."
            ),
            "",
            tr(
                "This phase provides a JSON API and reproducible report. The clinical document-review interface is planned for C2."
            ),
            "",
            f"{tr('Source revision')}: {report['code_revision']} · working_tree_dirty={report['working_tree_dirty']}",
            "",
            "report.json: " + tr("Source manifests, quality checks and replay evidence."),
            "",
        ]
    )
    return "\n".join(lines)


class Command(BaseCommand):
    help = "Reproduce C1 clinical administrative contracts in an isolated in-memory sandbox."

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
        attempts = []

        def block_network(*args, **kwargs):
            attempts.append(True)
            raise RuntimeError("Network access is forbidden in the synthetic clinical demo.")

        with ExitStack() as stack:
            for target in [
                "socket.create_connection",
                "socket.getaddrinfo",
                "socket.socket.connect",
                "socket.socket.connect_ex",
            ]:
                stack.enter_context(patch(target, side_effect=block_network))
            call_command("migrate", interactive=False, verbosity=0, stdout=io.StringIO())
            report = exercise_api()
        if attempts:
            raise CommandError("The synthetic demo attempted network access.")
        report.update(
            {
                "report_version": "clinical-c1-1.0",
                "code_revision": identity["revision"],
                "working_tree_dirty": identity["working_tree_dirty"],
                "requirements_sha256": identity["requirements_sha256"],
                "network_calls": 0,
                "report_language": options["language"],
            }
        )
        try:
            output.mkdir(parents=True, exist_ok=False)
            (output / "report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            (output / "report.md").write_text(
                markdown_report(report, options["language"]), encoding="utf-8", newline="\n"
            )
        except OSError as exc:
            raise CommandError("Could not create a fresh clinical report directory.") from exc
        self.stdout.write(
            json.dumps(
                {
                    "output": str(output),
                    "cases": report["case_count"],
                    "checks_passed": report["checks_passed"],
                    "model_calls": 0,
                    "network_calls": 0,
                    "clinical_quality_evidence": False,
                }
            )
        )
