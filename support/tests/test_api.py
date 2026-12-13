from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from support.models import Evidence, Job, Membership, Organization, Runbook
from support.processing import submit_upload
from support.tests.test_csv_report import EXPECTED_CONTENT, VALID_CSV


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, SIMULATOR_ENABLED=True)
class ApiTests(TestCase):
    def setUp(self):
        self.first = Organization.objects.create(name="First", slug="first")
        self.second = Organization.objects.create(name="Second", slug="second")
        self.customer = self.principal("customer", self.first)
        self.operator = self.principal("operator", self.first, Membership.Role.OPERATOR)
        self.foreign = self.principal("foreign", self.second)
        self.client = APIClient()
        self.client.force_authenticate(self.customer)

    def principal(self, name, organization, role=Membership.Role.CUSTOMER):
        user = get_user_model().objects.create_user(username=name)
        Membership.objects.create(user=user, organization=organization, role=role)
        return user

    def submit(self, user=None, raw=VALID_CSV):
        with self.captureOnCommitCallbacks(execute=True):
            ticket = submit_upload(user or self.customer, raw, "Where is my report?")
        ticket.refresh_from_db()
        return ticket

    def tool(self, ticket, name, data):
        return self.client.post(f"/api/tickets/{ticket.pk}/tools/{name}/", data, format="json")

    def test_token_authentication_and_anonymous_rejection(self):
        self.client = APIClient()
        self.assertEqual(self.client.get("/api/tickets/").status_code, 401)
        token = Token.objects.create(user=self.customer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        self.assertEqual(self.client.get("/api/tickets/").status_code, 200)

    def test_upload_process_and_download_verified_report(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                "/api/uploads/",
                {"file": SimpleUploadedFile("input.csv", VALID_CSV)},
                format="multipart",
            )
        self.assertEqual(response.status_code, 201)
        job_id = response.data["job_id"]
        status = self.client.get(f"/api/jobs/{job_id}/")
        self.assertEqual(status.data["data"]["state"], "succeeded")
        report = self.client.get(f"/api/jobs/{job_id}/report/")
        self.assertEqual(report.data["content"], EXPECTED_CONTENT)
        self.assertEqual(report["Cache-Control"], "no-store")

    def test_foreign_ticket_and_job_look_like_missing_objects(self):
        ticket = self.submit(user=self.foreign)
        self.assertEqual(self.client.get(f"/api/tickets/{ticket.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/jobs/{ticket.job_id}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/jobs/{ticket.job_id}/report/").status_code, 404)
        self.assertEqual(
            self.tool(ticket, "inspect_report", {"job_id": str(ticket.job_id)}).status_code, 404
        )

    def test_customer_cannot_read_colleague_ticket_but_operator_can(self):
        colleague = self.principal("colleague", self.first)
        ticket = self.submit(user=colleague)
        self.assertEqual(self.client.get(f"/api/tickets/{ticket.pk}/").status_code, 404)
        self.client.force_authenticate(self.operator)
        self.assertEqual(self.client.get(f"/api/tickets/{ticket.pk}/").status_code, 200)
        self.assertEqual(len(self.client.get("/api/tickets/").data["results"]), 1)

    def test_model_arguments_cannot_switch_bound_ticket_or_job(self):
        ticket = self.submit()
        other = self.submit(user=self.foreign)
        self.assertEqual(
            self.tool(ticket, "get_job", {"job_id": str(other.job_id)}).status_code, 404
        )
        self.assertEqual(
            self.tool(ticket, "get_ticket", {"ticket_id": str(other.pk)}).status_code, 404
        )
        self.assertEqual(
            self.tool(
                ticket,
                "get_job",
                {"job_id": str(ticket.job_id), "organization_id": str(self.second.pk)},
            ).status_code,
            400,
        )

    def test_upload_rejects_client_controlled_organization(self):
        response = self.client.post(
            "/api/uploads/",
            {
                "file": SimpleUploadedFile("input.csv", VALID_CSV),
                "organization_id": str(self.second.pk),
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Job.objects.exists())

    def test_event_pagination_and_bounds(self):
        ticket = self.submit()
        data = {"job_id": str(ticket.job_id), "limit": 1}
        response = self.tool(ticket, "get_job_events", data)
        self.assertEqual(len(response.data["data"]["events"]), 1)
        self.assertEqual(response.data["data"]["next_cursor"], 1)
        data.update(
            {
                "cursor": 1,
                "start": response.data["data"]["start"],
                "end": response.data["data"]["end"],
            }
        )
        page = self.tool(ticket, "get_job_events", data)
        self.assertNotEqual(
            response.data["data"]["events"][0]["event_id"],
            page.data["data"]["events"][0]["event_id"],
        )
        data["limit"] = 201
        self.assertEqual(self.tool(ticket, "get_job_events", data).status_code, 400)

    def test_events_reject_inverted_or_excessive_time_ranges(self):
        ticket = self.submit()
        for start, end in [
            ("2026-01-02T00:00:00Z", "2026-01-01T00:00:00Z"),
            ("2026-01-01T00:00:00Z", "2026-01-03T00:00:00Z"),
        ]:
            response = self.tool(
                ticket, "get_job_events", {"job_id": str(ticket.job_id), "start": start, "end": end}
            )
            self.assertEqual(response.status_code, 400)

    def test_runbook_search_only_returns_shared_and_own_scope(self):
        ticket = self.submit()
        for organization, slug in [
            (None, "shared"),
            (self.first, "ours"),
            (self.second, "foreign"),
        ]:
            Runbook.objects.create(
                organization=organization,
                slug=slug,
                failure_code="INPUT_VALIDATION_FAILED",
                title=slug,
                content="Correct the CSV.",
            )
        response = self.tool(ticket, "search_runbooks", {"limit": 5})
        self.assertEqual(
            {item["title"] for item in response.data["data"]["results"]}, {"shared", "ours"}
        )

    def test_observations_create_scoped_evidence(self):
        ticket = self.submit()
        response = self.tool(ticket, "inspect_report", {"job_id": str(ticket.job_id)})
        self.assertTrue(response.data["data"]["passed"])
        evidence = Evidence.objects.get(pk=response.data["evidence_id"])
        self.assertEqual(evidence.ticket_id, ticket.pk)
        self.assertEqual(evidence.principal, self.customer)
        self.assertEqual(evidence.job_version, ticket.job.version)

    def test_tampered_report_is_not_served(self):
        ticket = self.submit()
        artifact = ticket.job.artifacts.get()
        artifact.payload["content"]["total_amount"] = "999.00"
        artifact.save(update_fields=["payload"])
        self.assertEqual(self.client.get(f"/api/jobs/{ticket.job_id}/report/").status_code, 409)

    def test_invalid_input_produces_inspectable_validator_evidence(self):
        ticket = self.submit(raw=b"record_id,category\na,books\n")
        response = self.tool(ticket, "get_job", {"job_id": str(ticket.job_id)})
        self.assertEqual(response.data["data"]["validation_errors"][0]["field"], "amount")

    def test_customer_cannot_inject_fault_even_when_simulator_is_enabled(self):
        response = self.client.post(
            "/api/uploads/",
            {"file": SimpleUploadedFile("input.csv", VALID_CSV), "fault_mode": "queue_delay"},
            format="multipart",
        )
        self.assertEqual(response.status_code, 403)

    @override_settings(SIMULATOR_ENABLED=False)
    def test_operator_cannot_inject_fault_when_simulator_disabled(self):
        self.client.force_authenticate(self.operator)
        response = self.client.post(
            "/api/uploads/",
            {
                "file": SimpleUploadedFile("input.csv", VALID_CSV),
                "fault_mode": "transient_dependency",
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 403)

    @override_settings(CSV_MAX_BYTES=10)
    def test_oversized_upload_does_not_create_job(self):
        response = self.client.post(
            "/api/uploads/",
            {"file": SimpleUploadedFile("input.csv", VALID_CSV)},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Job.objects.exists())

    def test_arbitrary_write_tool_names_are_unavailable(self):
        ticket = self.submit()
        for name in ["execute_retry", "delete_job", "__dict__"]:
            self.assertEqual(self.tool(ticket, name, {}).status_code, 404)

    def test_tool_arguments_must_be_an_object(self):
        ticket = self.submit()
        self.assertEqual(
            self.tool(ticket, "get_job", [{"job_id": str(ticket.job_id)}]).status_code, 400
        )
