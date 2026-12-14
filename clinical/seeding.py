from uuid import uuid4

from clinical.fixtures import traceable_example
from clinical.models import ReferralPacket
from clinical.workflow import create_snapshot
from support.i18n import LANGUAGES


def seed_examples(coordinator, organization):
    """Add examples for newly supported languages without replacing existing snapshots."""
    count = 0
    for language in LANGUAGES:
        if ReferralPacket.objects.filter(
            organization=organization, traceable=True, payload__language=language
        ).exists():
            continue
        for missing in [False, True]:
            packet, evidence = traceable_example(language, missing=missing)
            create_snapshot(coordinator, request_id=str(uuid4()), packet=packet, evidence=evidence)
            count += 1
    return count
