"""Bounded, read-only projections for the operator product. Polling creates no audits."""

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from rest_framework.response import Response

from support.access import membership_for, ticket_for, tickets_for
from support.actions import require_operator
from support.feedback import record_feedback
from support.i18n import localized_issues
from support.models import Feedback, SelfPilotSession, Ticket, Verification
from support.pilot import session_data, session_for, submit_pilot_feedback
from support.replacements import replacement_data
from support.search import search_text
from support.serializers import (
    EvidencePageSerializer,
    FeedbackSerializer,
    QueueSerializer,
    SelfPilotFeedbackSerializer,
)
from support.views import PrivateAPIView, operator_action_data


def ticket_data(ticket):
    return {
        "ticket_id": str(ticket.pk),
        "job_id": str(ticket.job_id),
        "state": ticket.state,
        "version": ticket.version,
        "message": ticket.message,
        "language": ticket.language,
        "created_at": ticket.created_at,
        "requester": ticket.requester.get_username(),
        "job_state": ticket.job.state,
    }


def feedback_data(item):
    return {
        "feedback_id": str(item.pk),
        "operator": item.operator.get_username(),
        "run_id": str(item.run_id) if item.run_id else None,
        "created_at": item.created_at,
        **{
            field: getattr(item, field)
            for field in [
                "verdict",
                "disposition",
                "summary",
                "reason",
                "customer_reply_draft",
                "handoff_target",
                "expected_ticket_version",
                "expected_job_version",
            ]
        },
    }


class OperatorIdentityView(PrivateAPIView):
    def get(self, request):
        require_operator(request.user)
        membership = membership_for(request.user)
        pilot = (
            SelfPilotSession.objects.filter(
                participant=request.user, organization=membership.organization
            )
            .order_by("-created_at")
            .first()
        )
        return Response(
            {
                "username": request.user.get_username(),
                "organization": membership.organization.name,
                "role": membership.role,
                "model_configured": bool(settings.OPENAI_API_KEY and settings.OPENAI_MODEL),
                "simulator_enabled": settings.SIMULATOR_ENABLED,
                "execution_mode": "inline" if settings.CELERY_TASK_ALWAYS_EAGER else "worker",
                "csv_max_bytes": settings.CSV_MAX_BYTES,
                "self_pilot_id": str(pilot.pk) if pilot else None,
            }
        )


class OperatorQueueView(PrivateAPIView):
    def get(self, request):
        require_operator(request.user)
        serializer = QueueSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        scoped = tickets_for(request.user)
        counts = dict(scoped.values_list("state").annotate(total=Count("id")))
        rows = scoped.select_related("job", "requester")
        if values["state"] != "all":
            rows = rows.filter(state=values["state"])
        if values["q"]:
            rows = rows.filter(search_message__contains=search_text(values["q"]))
        total = rows.count()
        start, limit = values["offset"], values["limit"]
        return Response(
            {
                "results": [
                    ticket_data(row)
                    for row in rows.order_by("-created_at", "-id")[start : start + limit]
                ],
                "total": total,
                "offset": start,
                "limit": limit,
                "counts": counts,
            }
        )


class OperatorTicketView(PrivateAPIView):
    def get(self, request, ticket_id):
        require_operator(request.user)
        ticket = ticket_for(request.user, ticket_id)
        serializer = EvidencePageSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        start, limit = serializer.validated_data["offset"], serializer.validated_data["limit"]
        job = ticket.job
        attempt = job.current_attempt
        runs = ticket.investigations.order_by("-created_at", "-id")
        evidence = ticket.evidence.order_by("-created_at", "-id")
        if "focus" in serializer.validated_data:
            focused = get_object_or_404(evidence, pk=serializer.validated_data["focus"])
            start = evidence.filter(
                Q(created_at__gt=focused.created_at)
                | Q(created_at=focused.created_at, id__gt=focused.pk)
            ).count()
        feedback = ticket.feedback.select_related("operator").order_by("-created_at", "-id")
        verification = (
            Verification.objects.filter(ticket=ticket, job_version=job.version)
            .filter(Q(artifact__job=job) | Q(artifact__isnull=True))
            .order_by("-created_at", "-id")
            .first()
        )
        return Response(
            {
                "ticket": ticket_data(ticket),
                "job": {
                    "job_id": str(job.pk),
                    "state": job.state,
                    "version": job.version,
                    "input_sha256": job.input_sha256,
                    "csv_locale": job.csv_locale,
                    "simulated": job.fault_mode != "none",
                    "attempt_id": str(attempt.pk) if attempt else None,
                    "attempt_number": attempt.number if attempt else None,
                    "failure_code": attempt.failure_code if attempt else None,
                    "validation_errors": localized_issues(attempt.validation_errors)
                    if attempt
                    else [],
                },
                "attempts": list(
                    job.attempts.order_by("-number").values(
                        "id", "number", "state", "failure_code", "queued_at", "finished_at"
                    )[:10]
                ),
                "investigations": [
                    {
                        "run_id": str(run.pk),
                        "is_current": run.created_at >= job.created_at,
                        "state": run.state,
                        "model": run.model,
                        "created_at": run.created_at,
                        "result": run.result,
                        "synthetic": bool(run.configuration.get("synthetic_fixture")),
                        "error_code": run.error_code,
                        "dispatch_error": run.dispatch_error,
                        "tool_calls": run.tool_calls,
                        "usage": run.model_calls.aggregate(
                            calls=Count("id"),
                            input_tokens=Sum("input_tokens"),
                            output_tokens=Sum("output_tokens"),
                        ),
                    }
                    for run in runs[:10]
                ],
                "investigation_count": runs.count(),
                "actions": [
                    operator_action_data(action)
                    for action in ticket.actions.order_by("-created_at", "-id")[:10]
                ],
                "evidence": {
                    "results": list(
                        evidence[start : start + limit].values(
                            "id",
                            "run_id",
                            "tool_name",
                            "job_version",
                            "observation",
                            "status",
                            "created_at",
                        )
                    ),
                    "total": evidence.count(),
                    "offset": start,
                    "limit": limit,
                },
                "verification": None
                if verification is None
                else {
                    "verification_id": str(verification.pk),
                    "passed": verification.passed,
                    "artifact_id": str(verification.artifact_id)
                    if verification.artifact_id
                    else None,
                    "checks": verification.checks,
                    "created_at": verification.created_at,
                },
                "report_summary": {
                    "row_count": verification.artifact.payload["content"]["row_count"],
                    "total_amount": verification.artifact.payload["content"]["total_amount"],
                }
                if verification and verification.passed and verification.artifact
                else None,
                "feedback": [feedback_data(item) for item in feedback[:20]],
                "feedback_count": feedback.count(),
                "replacements": [
                    replacement_data(row)
                    for row in ticket.replacements.select_related(
                        "job", "previous_job__current_attempt"
                    ).order_by("-created_at", "-id")[:5]
                ],
                "replacement_pending": ticket.replacements.filter(
                    finished_at__isnull=True
                ).exists(),
                "states": Ticket.State.values,
            }
        )


class OperatorFeedbackView(PrivateAPIView):
    def post(self, request, ticket_id):
        require_operator(request.user)
        ticket_for(request.user, ticket_id)
        serializer = FeedbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        feedback, created = record_feedback(request.user, ticket_id, **serializer.validated_data)
        return Response(
            feedback_data(Feedback.objects.select_related("operator").get(pk=feedback.pk)),
            status=201 if created else 200,
        )


class SelfPilotView(PrivateAPIView):
    def get(self, request, session_id):
        return Response(session_data(session_for(request.user, session_id)))

    def post(self, request, session_id):
        session_for(request.user, session_id)
        serializer = SelfPilotFeedbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session, created = submit_pilot_feedback(
            request.user, session_id, **serializer.validated_data
        )
        return Response(session_data(session), status=201 if created else 200)
