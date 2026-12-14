import io
import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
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

    def test_auth_many_to_many_links_are_part_of_the_restore_digest(self):
        user = get_user_model().objects.create_user("restore-user")
        group = Group.objects.create(name="restore-group")
        before = self.snapshot()
        user.groups.add(group)
        after = self.snapshot()
        self.assertNotEqual(before["sha256"], after["sha256"])
        self.assertEqual(after["counts"]["auth.User_groups"], 1)
