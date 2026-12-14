import json
from types import SimpleNamespace

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings

from clinical.contracts import input_digest
from clinical.fixtures import traceable_example
from clinical.ingestion import inspect_packet
from clinical.models import ReferralPacket
from clinical.seeding import seed_examples
from clinical.services import assessment_for
from clinical.tests.test_api import ClinicalAPITests
from support.i18n import LANGUAGES


class ClinicalLocaleUpgradeTests(SimpleTestCase):
    def test_existing_c2_fingerprint_is_unchanged_after_adding_arabic(self):
        reference = json.loads(
            (settings.BASE_DIR / "docs/evidence/clinical-c2-v1/report.json").read_text("utf-8")
        )["snapshots"][1]
        payload, evidence = traceable_example("fa")
        snapshot = SimpleNamespace(
            payload=payload,
            evidence=evidence,
            synthetic_only=True,
            traceable=True,
            revision=2,
            input_sha256=input_digest(payload),
        )
        self.assertEqual(snapshot.input_sha256, reference["input_sha256"])
        self.assertEqual(
            assessment_for(snapshot)["assessment_sha256"], reference["assessment_sha256"]
        )

    def test_v2_provenance_binds_the_v2_schema_and_preserves_literal_arabic_sources(self):
        payload, _ = traceable_example("ar")
        assessment = inspect_packet(payload)
        self.assertEqual(
            assessment["provenance"]["pipeline_version"], "synthetic-referral-ingest-v2"
        )
        self.assertEqual(assessment["provenance"]["input_sha256"], input_digest(payload))
        self.assertNotEqual(
            assessment["provenance"]["schema_sha256"],
            inspect_packet(traceable_example("en")[0])["provenance"]["schema_sha256"],
        )


@override_settings(CLINICAL_SANDBOX_ENABLED=True)
class ClinicalSeedUpgradeTests(TestCase):
    setUp = ClinicalAPITests.setUp
    login = ClinicalAPITests.login

    def test_seed_adds_new_languages_without_rewriting_existing_snapshots(self):
        from uuid import uuid4

        from clinical.workflow import create_snapshot

        packet, evidence = traceable_example("fa")
        original, _ = create_snapshot(
            self.coordinator, request_id=str(uuid4()), packet=packet, evidence=evidence
        )
        before = (original.input_sha256, original.payload, original.version)
        self.assertEqual(
            seed_examples(self.coordinator, self.organization), 2 * (len(LANGUAGES) - 1)
        )
        self.assertEqual(seed_examples(self.coordinator, self.organization), 0)
        original.refresh_from_db()
        self.assertEqual((original.input_sha256, original.payload, original.version), before)
        self.assertEqual(
            set(ReferralPacket.objects.values_list("payload__language", flat=True)),
            set(LANGUAGES),
        )
