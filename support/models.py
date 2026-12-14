import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from support.i18n import LANGUAGE_CHOICES
from support.search import search_text


class IdentifiedModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        abstract = True


class Organization(IdentifiedModel):
    name = models.CharField(max_length=120)
    slug = models.SlugField(unique=True)


class ServiceHeartbeat(models.Model):
    name = models.CharField(max_length=32, primary_key=True)
    observed_at = models.DateTimeField()
    healthy = models.BooleanField(default=False)
    release_id = models.CharField(max_length=40)


class CredentialEvent(IdentifiedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    operation = models.CharField(
        max_length=16, choices=[("created", "Created"), ("revoked", "Revoked")]
    )


class Membership(models.Model):
    class Role(models.TextChoices):
        CUSTOMER = "customer"
        OPERATOR = "operator"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.CUSTOMER)


class JobState(models.TextChoices):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Job(IdentifiedModel):
    class Fault(models.TextChoices):
        NONE = "none"
        TRANSIENT = "transient_dependency"
        QUEUE_DELAY = "queue_delay"

    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    input_bytes = models.BinaryField()
    input_sha256 = models.CharField(max_length=64)
    csv_locale = models.CharField(max_length=2, choices=LANGUAGE_CHOICES, default="en")
    state = models.CharField(max_length=16, choices=JobState.choices, default=JobState.QUEUED)
    version = models.PositiveIntegerField(default=1)
    fault_mode = models.CharField(max_length=32, choices=Fault.choices, default=Fault.NONE)
    current_attempt = models.ForeignKey(
        "JobAttempt", null=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        indexes = [models.Index(fields=["organization", "created_at"])]


class JobAttempt(IdentifiedModel):
    job = models.ForeignKey(Job, on_delete=models.PROTECT, related_name="attempts")
    number = models.PositiveIntegerField()
    state = models.CharField(max_length=16, choices=JobState.choices, default=JobState.QUEUED)
    queued_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    failure_code = models.CharField(max_length=64, blank=True)
    validation_errors = models.JSONField(default=list)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["job", "number"], name="unique_job_attempt_number"),
            models.UniqueConstraint(
                fields=["job"],
                condition=Q(state__in=["queued", "running"]),
                name="one_active_attempt_per_job",
            ),
            models.CheckConstraint(condition=Q(number__gte=1), name="positive_attempt_number"),
        ]


class Ticket(IdentifiedModel):
    class State(models.TextChoices):
        OPEN = "open"
        INVESTIGATING = "investigating"
        AWAITING_APPROVAL = "awaiting_approval"
        EXECUTING = "executing"
        VERIFYING = "verifying"
        WAITING_ON_CUSTOMER = "waiting_on_customer"
        RESOLVED = "resolved"
        ESCALATED = "escalated"

    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    job = models.OneToOneField(Job, on_delete=models.PROTECT, related_name="ticket")
    message = models.TextField(max_length=4000)
    search_message = models.TextField(default="", editable=False)
    language = models.CharField(max_length=2, choices=LANGUAGE_CHOICES, default="en")
    state = models.CharField(max_length=32, choices=State.choices, default=State.OPEN)
    version = models.PositiveIntegerField(default=1)

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if fields is None or "message" in fields:
            self.search_message = search_text(self.message)
            if fields is not None:
                kwargs["update_fields"] = [*fields, "search_message"]
        return super().save(*args, **kwargs)


class JobEvent(IdentifiedModel):
    job = models.ForeignKey(Job, on_delete=models.PROTECT, related_name="events")
    attempt = models.ForeignKey(JobAttempt, null=True, on_delete=models.PROTECT)
    code = models.CharField(max_length=64)
    details = models.JSONField(default=dict)

    class Meta:
        indexes = [models.Index(fields=["job", "created_at"])]


class ReportArtifact(IdentifiedModel):
    job = models.ForeignKey(Job, on_delete=models.PROTECT, related_name="artifacts")
    attempt = models.OneToOneField(JobAttempt, on_delete=models.PROTECT, related_name="artifact")
    input_sha256 = models.CharField(max_length=64)
    payload = models.JSONField()


class Dispatch(IdentifiedModel):
    class State(models.TextChoices):
        PENDING = "pending"
        SENT = "sent"
        HELD = "held"
        SUSPENDED = "suspended"

    attempt = models.OneToOneField(JobAttempt, on_delete=models.PROTECT, related_name="dispatch")
    state = models.CharField(max_length=16, choices=State.choices, default=State.PENDING)
    last_error = models.CharField(max_length=64, blank=True)
    last_attempt_at = models.DateTimeField(null=True)


class Evidence(IdentifiedModel):
    run = models.ForeignKey(
        "InvestigationRun", null=True, on_delete=models.PROTECT, related_name="evidence"
    )
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="evidence")
    principal = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    tool_name = models.CharField(max_length=64)
    job_version = models.PositiveIntegerField()
    observation = models.JSONField()
    arguments = models.JSONField(default=dict)
    status = models.CharField(max_length=32, default="ok")
    latency_ms = models.PositiveIntegerField(default=0)


class Verification(IdentifiedModel):
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT)
    artifact = models.ForeignKey(ReportArtifact, null=True, on_delete=models.PROTECT)
    job_version = models.PositiveIntegerField()
    passed = models.BooleanField()
    checks = models.JSONField()


class ReplacementUpload(IdentifiedModel):
    """Immutable input lineage plus the reconciled outcome of one explicit upload."""

    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="replacements")
    previous_job = models.OneToOneField(
        Job, on_delete=models.PROTECT, related_name="successor_upload"
    )
    job = models.OneToOneField(Job, on_delete=models.PROTECT, related_name="replacement_upload")
    attempt = models.OneToOneField(
        JobAttempt, on_delete=models.PROTECT, related_name="replacement_upload"
    )
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    expected_ticket_version = models.PositiveIntegerField()
    expected_job_version = models.PositiveIntegerField()
    deadline_at = models.DateTimeField()
    last_reconciled_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    outcome = models.CharField(
        max_length=32,
        default="processing",
        choices=[
            ("processing", "Processing"),
            ("unknown", "Unknown"),
            ("resolved", "Resolved"),
            ("waiting_on_customer", "Waiting on customer"),
            ("escalated", "Escalated"),
        ],
    )
    error_code = models.CharField(max_length=64, blank=True)
    verification = models.ForeignKey(Verification, null=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "request_id"], name="unique_replacement_request"
            ),
            models.CheckConstraint(
                condition=~Q(previous_job=models.F("job")), name="different_replacement_job"
            ),
        ]


class Runbook(IdentifiedModel):
    organization = models.ForeignKey(Organization, null=True, on_delete=models.PROTECT)
    slug = models.SlugField()
    revision = models.PositiveIntegerField(default=1)
    failure_code = models.CharField(max_length=64)
    title = models.CharField(max_length=160)
    content = models.TextField(max_length=4000)
    language = models.CharField(max_length=2, choices=LANGUAGE_CHOICES, default="en")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "slug", "revision", "language"],
                name="unique_scoped_runbook_revision",
            ),
            models.UniqueConstraint(
                fields=["slug", "revision", "language"],
                condition=Q(organization__isnull=True),
                name="unique_shared_runbook_revision",
            ),
        ]


class InvestigationRun(IdentifiedModel):
    class State(models.TextChoices):
        PENDING = "pending"
        RUNNING = "running"
        PAUSED = "paused"
        COMPLETED = "completed"
        FAILED = "failed"

    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="investigations")
    principal = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    state = models.CharField(max_length=16, choices=State.choices, default=State.PENDING)
    model = models.CharField(max_length=120)
    prompt_version = models.CharField(max_length=64, default="investigator-v1")
    budget = models.JSONField()
    configuration = models.JSONField(default=dict)
    started_at = models.DateTimeField(null=True)
    deadline_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    tool_calls = models.PositiveIntegerField(default=0)
    result = models.JSONField(null=True)
    error_code = models.CharField(max_length=64, blank=True)
    dispatch_error = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ticket"],
                condition=Q(state__in=["pending", "running"]),
                name="one_active_investigation_per_ticket",
            ),
        ]


class Action(IdentifiedModel):
    class State(models.TextChoices):
        PENDING_APPROVAL = "pending_approval"
        INVALIDATED = "invalidated"
        EXPIRED = "expired"
        AUTHORIZED = "authorized"
        DISPATCHING = "dispatching"
        SUCCEEDED = "succeeded"
        FAILED = "failed"
        UNKNOWN = "unknown"
        REJECTED = "rejected"

    run = models.ForeignKey(InvestigationRun, on_delete=models.PROTECT, related_name="actions")
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="actions")
    job = models.ForeignKey(Job, on_delete=models.PROTECT, related_name="actions")
    operation = models.CharField(max_length=32, default="retry_job")
    expected_job_version = models.PositiveIntegerField()
    request_hash = models.CharField(max_length=64)
    idempotency_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    state = models.CharField(max_length=32, choices=State.choices, default=State.PENDING_APPROVAL)
    evidence_ids = models.JSONField()
    reason = models.TextField(max_length=1000)
    expires_at = models.DateTimeField()
    error_code = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "operation"], name="one_retry_proposal_per_run"),
        ]


class Approval(IdentifiedModel):
    class Decision(models.TextChoices):
        APPROVE = "approve"
        REJECT = "reject"

    action = models.OneToOneField(Action, on_delete=models.PROTECT, related_name="approval")
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    decision = models.CharField(max_length=16, choices=Decision.choices)
    request_hash = models.CharField(max_length=64)
    expected_job_version = models.PositiveIntegerField()
    expires_at = models.DateTimeField()
    comment = models.CharField(max_length=1000, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(decision__in=["approve", "reject"]), name="valid_approval_decision"
            ),
        ]


class ActionExecution(IdentifiedModel):
    action = models.OneToOneField(Action, on_delete=models.PROTECT, related_name="execution")
    approval = models.OneToOneField(Approval, on_delete=models.PROTECT)
    attempt = models.OneToOneField(
        JobAttempt, on_delete=models.PROTECT, related_name="action_execution"
    )
    request_hash = models.CharField(max_length=64)
    idempotency_key = models.UUIDField(unique=True, editable=False)
    input_sha256 = models.CharField(max_length=64)
    deadline_at = models.DateTimeField()
    last_reconciled_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    verification = models.ForeignKey(Verification, null=True, on_delete=models.PROTECT)
    result = models.JSONField(null=True)


class ModelCall(IdentifiedModel):
    run = models.ForeignKey(InvestigationRun, on_delete=models.PROTECT, related_name="model_calls")
    sequence = models.PositiveIntegerField()
    response_id = models.CharField(max_length=160, blank=True)
    model = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=32, default="started")
    input_tokens = models.PositiveIntegerField(null=True)
    output_tokens = models.PositiveIntegerField(null=True)
    cached_tokens = models.PositiveIntegerField(null=True)
    context_bytes = models.PositiveIntegerField(null=True)
    latency_ms = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "sequence"], name="unique_run_model_call"),
        ]


class Feedback(IdentifiedModel):
    """Append-only operator review; the original investigation is never rewritten."""

    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="feedback")
    run = models.ForeignKey(InvestigationRun, null=True, on_delete=models.PROTECT)
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    expected_ticket_version = models.PositiveIntegerField()
    expected_job_version = models.PositiveIntegerField()
    verdict = models.CharField(
        max_length=16,
        choices=[("accept", "Accept"), ("correct", "Correct"), ("handoff", "Hand off")],
    )
    disposition = models.CharField(
        max_length=32,
        choices=[
            ("keep", "Keep state"),
            ("waiting_on_customer", "Wait for customer"),
            ("escalated", "Escalate"),
        ],
    )
    summary = models.CharField(max_length=2000)
    reason = models.CharField(max_length=1000)
    customer_reply_draft = models.CharField(max_length=4000, blank=True)
    handoff_target = models.CharField(max_length=120, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "request_id"], name="unique_ticket_feedback_request"
            ),
            models.CheckConstraint(
                condition=Q(verdict__in=["accept", "correct", "handoff"]),
                name="valid_feedback_verdict",
            ),
            models.CheckConstraint(
                condition=Q(disposition__in=["keep", "waiting_on_customer", "escalated"]),
                name="valid_feedback_disposition",
            ),
        ]


class SelfPilotSession(IdentifiedModel):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    participant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    ticket = models.OneToOneField(Ticket, on_delete=models.PROTECT, related_name="self_pilot")
    plan_version = models.CharField(max_length=32, default="self-pilot-v1")
    release_id = models.CharField(max_length=40)
    collection_method = models.CharField(
        max_length=32,
        default="self_test",
        choices=[("self_test", "Self test"), ("automated_acceptance", "Automated acceptance")],
    )
    feedback_request_id = models.UUIDField(null=True)
    feedback_hash = models.CharField(max_length=64, blank=True)
    outcome = models.CharField(
        max_length=16, blank=True, choices=[("completed", "Completed"), ("blocked", "Blocked")]
    )
    clarity_rating = models.PositiveSmallIntegerField(null=True)
    feedback_notes = models.CharField(max_length=2000, blank=True)
    feedback_at = models.DateTimeField(null=True)
    measurements = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(clarity_rating__isnull=True)
                | Q(clarity_rating__gte=1, clarity_rating__lte=5),
                name="valid_pilot_clarity_rating",
            )
        ]
