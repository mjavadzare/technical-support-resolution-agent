import io
import json

from django.core.management import call_command
from django.test import TransactionTestCase
from django.utils import timezone

from support.models import Organization, ServiceHeartbeat


class DatabaseSnapshotTests(TransactionTestCase):
    def snapshot(self):
        output = io.StringIO()
        call_command("database_snapshot", stdout=output)
        return json.loads(output.getvalue())

    def test_digest_detects_business_changes_without_dumping_rows(self):
        first = self.snapshot()
        organization = Organization.objects.create(slug="private-org", name="private-customer-text")
        second = self.snapshot()
        self.assertNotEqual(first["sha256"], second["sha256"])
        self.assertEqual(second["counts"]["support.Organization"], 1)
        self.assertNotIn("private", json.dumps(second))
        ServiceHeartbeat.objects.create(
            name="worker", observed_at=timezone.now(), healthy=True, release_id="a" * 40
        )
        self.assertEqual(second, self.snapshot())
        organization.name = "changed"
        organization.save()
        self.assertNotEqual(second["sha256"], self.snapshot()["sha256"])
