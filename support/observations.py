from datetime import timedelta

from django.conf import settings
from django.db.models import Case, IntegerField, Q, Value, When
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from support.access import job_for, membership_for, ticket_for
from support.i18n import localized_issues
from support.models import Evidence, Runbook
from support.processing import verify_report


def timestamp(value):
    return value.isoformat().replace("+00:00", "Z")


class ObservationTools:
    """The principal and ticket binding are supplied by the authenticated control plane."""

    def __init__(self, user, ticket_id, *, run=None):
        self.user = user
        self.ticket = ticket_for(user, ticket_id)
        if run is not None and (run.ticket_id != self.ticket.pk or run.principal_id != user.pk):
            raise NotFound()
        self.run = run
        self.language = (
            run.configuration.get("language", self.ticket.language) if run else self.ticket.language
        )

    def _job(self, job_id):
        if str(job_id) != str(self.ticket.job_id):
            raise NotFound()
        return job_for(self.user, job_id)

    def _record(self, tool_name, data, job_version):
        evidence = Evidence.objects.create(
            run=self.run,
            ticket=self.ticket,
            principal=self.user,
            tool_name=tool_name,
            job_version=job_version,
            observation=data,
        )
        return {
            "data": data,
            "evidence_id": str(evidence.pk),
            "observed_at": timestamp(evidence.created_at),
            "job_version": job_version,
        }

    def get_ticket(self, ticket_id=None):
        if ticket_id is not None and str(ticket_id) != str(self.ticket.pk):
            raise NotFound()
        job = self._job(self.ticket.job_id)
        return self._record(
            "get_ticket",
            {
                "ticket_id": str(self.ticket.pk),
                "job_id": str(job.pk),
                "state": self.ticket.state,
                "version": self.ticket.version,
                "message": self.ticket.message,
                "language": self.ticket.language,
            },
            job.version,
        )

    def get_job(self, job_id):
        job = self._job(job_id)
        attempt = job.current_attempt
        return self._record(
            "get_job",
            {
                "job_id": str(job.pk),
                "state": job.state,
                "version": job.version,
                "input_sha256": job.input_sha256,
                "csv_locale": job.csv_locale,
                "attempt_id": str(attempt.pk) if attempt else None,
                "attempt_number": attempt.number if attempt else None,
                "queued_at": timestamp(attempt.queued_at) if attempt else None,
                "failure_code": attempt.failure_code if attempt else "",
                "validation_errors": localized_issues(attempt.validation_errors, self.language)
                if attempt
                else [],
                "queue_delay_seconds": settings.QUEUE_DELAY_SECONDS,
                "worker_observation_seconds": settings.WORKER_OBSERVATION_SECONDS,
                "simulated": job.fault_mode != "none",
            },
            job.version,
        )

    def get_job_events(self, job_id, *, start=None, end=None, limit=50, cursor=0):
        job = self._job(job_id)
        end = end or timezone.now()
        start = start or end - timedelta(days=1)
        if start >= end or end - start > timedelta(days=1):
            raise ValidationError("Event windows must be positive and at most 24 hours.")
        if not 1 <= limit <= 200 or not 0 <= cursor <= 10_000:
            raise ValidationError("Invalid event page bounds.")
        events = list(
            job.events.filter(created_at__gte=start, created_at__lte=end).order_by(
                "created_at", "id"
            )[cursor : cursor + limit + 1]
        )
        allowed = {"simulated", "eligible_workers", "queue", "validation_errors"}
        data = {
            "events": [
                {
                    "event_id": str(event.pk),
                    "code": event.code,
                    "observed_at": timestamp(event.created_at),
                    "details": {
                        key: value for key, value in event.details.items() if key in allowed
                    },
                }
                for event in events[:limit]
            ],
            "next_cursor": cursor + limit if len(events) > limit else None,
            "start": timestamp(start),
            "end": timestamp(end),
        }
        return self._record("get_job_events", data, job.version)

    def search_runbooks(self, query="", failure_code="", limit=3):
        job = self._job(self.ticket.job_id)
        if not 1 <= limit <= 5 or len(query) > 200 or len(failure_code) > 64:
            raise ValidationError("Invalid runbook search bounds.")
        membership = membership_for(self.user)
        books = (
            Runbook.objects.filter(
                Q(organization=membership.organization) | Q(organization__isnull=True)
            )
            .filter(language__in={self.language, "en"})
            .annotate(
                language_priority=Case(
                    When(language=self.language, then=Value(0)),
                    default=Value(1),
                    output_field=IntegerField(),
                )
            )
        )
        if query:
            books = books.filter(
                Q(title__icontains=query)
                | Q(content__icontains=query)
                | Q(failure_code__icontains=query)
            )
        if failure_code:
            books = books.filter(failure_code=failure_code)
        data = {
            "results": [
                {
                    "runbook_id": str(book.pk),
                    "revision": book.revision,
                    "title": book.title,
                    "language": book.language,
                    "failure_code": book.failure_code,
                    "excerpt": book.content[:1500],
                }
                for book in books.order_by("language_priority", "slug", "-revision", "id")[:limit]
            ]
        }
        return self._record("search_runbooks", data, job.version)

    def inspect_report(self, job_id):
        self._job(job_id)
        verification = verify_report(self.ticket)
        return self._record(
            "inspect_report",
            {
                "verification_id": str(verification.pk),
                "passed": verification.passed,
                "artifact_id": str(verification.artifact_id) if verification.artifact_id else None,
                "verified_at": timestamp(verification.created_at),
                "checks": verification.checks,
            },
            verification.job_version,
        )
