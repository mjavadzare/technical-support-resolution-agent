from django.contrib.auth import get_user_model

from support.i18n import LANGUAGES, text
from support.models import Membership, Organization, Runbook

VALID_INPUT = b"record_id,category,amount\nr-001,books,12.50\nr-002,books,7.50\nr-003,tools,10.00\n"
INVALID_INPUT = b"record_id,category\nr-001,books\n"


def ensure_principal(username, organization, role):
    user, created = get_user_model().objects.get_or_create(username=username)
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    membership, _ = Membership.objects.get_or_create(
        user=user,
        defaults={"organization": organization, "role": role},
    )
    if membership.organization_id != organization.pk or membership.role != role:
        raise ValueError("An existing demo principal has an unexpected membership.")
    return user


def ensure_runbooks():
    books = [
        (
            "transient-dependency",
            "DEPENDENCY_UNAVAILABLE",
            "Transient dependency failure",
            "Use job state and dependency events to establish a transient failure. An operator may approve one retry only for a failed job with no active attempt. Refresh the job version before proposing. Verify the resulting report before resolution.",
        ),
        (
            "queue-delay",
            "QUEUE_DELAY",
            "Delayed queue processing",
            "Compare queued_at with the configured delay threshold. Inspect worker observations and their freshness. Simulator observations are labeled. Do not retry queued or running jobs. Escalate confirmed infrastructure issues with evidence.",
        ),
        (
            "csv-validation",
            "INPUT_VALIDATION_FAILED",
            "Correcting CSV input",
            "Use the validator's field and error code. Required columns are record_id, category, amount. Explain the correction and request a replacement upload. Preserve the original input and failed attempt. A retry of unchanged invalid input will not repair it.",
        ),
    ]
    for slug, failure_code, title, content in books:
        for language in LANGUAGES:
            Runbook.objects.get_or_create(
                organization=None,
                slug=slug,
                revision=1,
                language=language,
                defaults={
                    "failure_code": failure_code,
                    "title": text(title, language),
                    "content": text(content, language),
                },
            )


def ensure_organization(slug):
    return Organization.objects.get_or_create(slug=slug, defaults={"name": slug})[0]
