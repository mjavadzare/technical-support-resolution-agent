"""One declared self-test, with participant feedback separate from automated acceptance."""

import hashlib
import json
import re
import shutil
import subprocess

from django.conf import settings
from django.core.management.base import CommandError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from support.access import membership_for
from support.actions import PolicyError, require_operator
from support.models import Feedback, Job, ModelCall, SelfPilotSession, Ticket, Verification


def source_revision():
    if re.fullmatch(r"[a-f0-9]{40}", settings.RELEASE_ID):
        return settings.RELEASE_ID
    git_bin = shutil.which("git") or "git"
    try:
        dirty = subprocess.check_output(  # noqa: S603  # resolved git binary, fixed args
            [git_bin, "status", "--porcelain"], cwd=settings.BASE_DIR, text=True
        )
        revision = subprocess.check_output(  # noqa: S603  # resolved git binary, fixed args
            [git_bin, "rev-parse", "HEAD"], cwd=settings.BASE_DIR, text=True
        ).strip()
    except (OSError, subprocess.SubprocessError):
        raise CommandError(
            "A committed source revision or container RELEASE_ID is required."
        ) from None
    if dirty.strip() or not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise CommandError("Commit source changes before preparing a self-test.")
    return revision


def session_for(user, session_id):
    require_operator(user)
    membership = membership_for(user)
    return get_object_or_404(
        SelfPilotSession, pk=session_id, participant=user, organization=membership.organization
    )


def measurements(session):
    if session.feedback_at:
        return session.measurements
    ticket = Ticket.objects.select_related("job").get(pk=session.ticket_id)
    return {
        "replacement_uploads": ticket.replacements.count(),
        "verified_replacements": ticket.replacements.filter(
            outcome="resolved", verification__passed=True
        ).count(),
        "participant_reviews": Feedback.objects.filter(
            ticket=ticket,
            operator=session.participant,
            created_at__gte=session.created_at,
            expected_job_version=ticket.job.version,
        ).count(),
        "model_calls": ModelCall.objects.filter(run__ticket=ticket).count(),
        "elapsed_seconds_including_idle": max(
            0, int((timezone.now() - session.created_at).total_seconds())
        ),
    }


def session_data(session):
    values = measurements(session)
    return {
        "session_id": str(session.pk),
        "ticket_id": str(session.ticket_id),
        "plan_version": session.plan_version,
        "release_id": session.release_id,
        "collection_method": session.collection_method,
        "authored_fixture": True,
        "external_user_pilot": False,
        "feedback_submitted": session.feedback_at is not None,
        "outcome": session.outcome or None,
        "clarity_rating": session.clarity_rating,
        "measurements": values,
        "feedback_notes": session.feedback_notes,
    }


@transaction.atomic
def submit_pilot_feedback(user, session_id, **values):
    context = session_for(user, session_id)
    scoped = Ticket.objects.get(pk=context.ticket_id)
    job = Job.objects.select_for_update().get(pk=scoped.job_id)
    ticket = Ticket.objects.select_for_update().get(pk=scoped.pk)
    session = SelfPilotSession.objects.select_for_update().get(pk=context.pk)
    digest = hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()
    if session.feedback_at:
        if session.feedback_request_id != values["request_id"] or session.feedback_hash != digest:
            raise PolicyError("IDEMPOTENCY_CONFLICT")
        return session, False
    if ticket.job_id != job.pk or (ticket.version, job.version, job.pk) != (
        values["expected_ticket_version"],
        values["expected_job_version"],
        values["expected_job_id"],
    ):
        raise PolicyError("STALE_REVIEW")
    captured = measurements(session)
    proof = Verification.objects.filter(
        ticket=ticket,
        artifact__job=job,
        artifact__attempt_id=job.current_attempt_id,
        job_version=job.version,
        passed=True,
    ).exists()
    if values["outcome"] == "completed" and (
        ticket.state != "resolved"
        or not proof
        or captured["verified_replacements"] < 1
        or captured["participant_reviews"] < 1
        or captured["model_calls"] != 0
    ):
        raise PolicyError("SELF_TEST_INCOMPLETE")
    session.feedback_request_id, session.feedback_hash = values["request_id"], digest
    session.outcome, session.clarity_rating = values["outcome"], values["clarity_rating"]
    session.feedback_notes, session.feedback_at = values["notes"], timezone.now()
    session.measurements = captured
    session.save(
        update_fields=[
            "feedback_request_id",
            "feedback_hash",
            "outcome",
            "clarity_rating",
            "feedback_notes",
            "feedback_at",
            "measurements",
        ]
    )
    return session, True


def shareable_report(session):
    data = session_data(session)
    return {
        key: value for key, value in data.items() if key not in {"feedback_notes", "ticket_id"}
    } | {
        "mode": "self_test",
        "participant_accounts": 1,
        "participant_evidence": session.collection_method == "self_test"
        and session.feedback_at is not None,
        "model_quality_measured": False,
        "feedback_to_release_cycle": "pending",
    }
