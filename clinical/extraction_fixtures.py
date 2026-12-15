"""Labelled synthetic text; not a medical benchmark or held-out evaluation set."""

from clinical.evidence import FIELDS, field_values
from clinical.extraction import LABELS
from clinical.fixtures import fixture_bundle
from clinical.models import ReferralPacket
from clinical.workflow import create_snapshot


def extraction_example(language):
    packet = next(
        case["packet"] for case in fixture_bundle()["cases"] if case["id"] == "complete-" + language
    )
    packet["referral"]["synthetic_id"] = "SYN-REFERRAL-EXTRACT-" + language.upper()
    values = field_values(packet)
    packet["documents"][0]["text"] = "\n".join(
        label + ": " + values[field] for field, label in zip(FIELDS, LABELS[language], strict=True)
    )
    for field in FIELDS[1:]:
        packet["referral"][field] = None
    return packet, {field: None for field in FIELDS}


def seed_extraction_examples(user, organization):
    from uuid import uuid4

    from support.i18n import LANGUAGES

    count = 0
    for language in LANGUAGES:
        if ReferralPacket.objects.filter(
            organization=organization,
            payload__referral__synthetic_id="SYN-REFERRAL-EXTRACT-" + language.upper(),
        ).exists():
            continue
        packet, evidence = extraction_example(language)
        create_snapshot(user, request_id=str(uuid4()), packet=packet, evidence=evidence)
        count += 1
    return count
