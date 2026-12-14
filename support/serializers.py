from collections.abc import Mapping

from rest_framework import serializers

from support.i18n import LANGUAGE_CHOICES
from support.models import Job, Ticket


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, Mapping):
            raise serializers.ValidationError(
                {"non_field_errors": ["An object of named arguments is required."]}
            )
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({"unexpected_fields": sorted(unknown)})
        return super().to_internal_value(data)


class UploadSerializer(StrictSerializer):
    file = serializers.FileField(allow_empty_file=True)
    message = serializers.CharField(max_length=4000, default="Please investigate this report job.")
    fault_mode = serializers.ChoiceField(choices=Job.Fault.choices, default=Job.Fault.NONE)
    language = serializers.ChoiceField(choices=LANGUAGE_CHOICES, required=False)
    csv_locale = serializers.ChoiceField(choices=LANGUAGE_CHOICES, default="en")


class ReplacementSerializer(StrictSerializer):
    file = serializers.FileField(allow_empty_file=True)
    csv_locale = serializers.ChoiceField(choices=LANGUAGE_CHOICES, required=False)
    request_id = serializers.UUIDField()
    expected_job_id = serializers.UUIDField()
    expected_ticket_version = serializers.IntegerField(min_value=1)
    expected_job_version = serializers.IntegerField(min_value=1)


class SelfPilotFeedbackSerializer(StrictSerializer):
    request_id = serializers.UUIDField()
    expected_job_id = serializers.UUIDField()
    expected_ticket_version = serializers.IntegerField(min_value=1)
    expected_job_version = serializers.IntegerField(min_value=1)
    outcome = serializers.ChoiceField(choices=["completed", "blocked"])
    clarity_rating = serializers.IntegerField(min_value=1, max_value=5)
    notes = serializers.CharField(min_length=10, max_length=2000)


class TicketToolSerializer(StrictSerializer):
    ticket_id = serializers.UUIDField(required=False)


class JobToolSerializer(StrictSerializer):
    job_id = serializers.UUIDField()


class EventToolSerializer(JobToolSerializer):
    start = serializers.DateTimeField(required=False)
    end = serializers.DateTimeField(required=False)
    limit = serializers.IntegerField(default=50, min_value=1, max_value=200)
    cursor = serializers.IntegerField(default=0, min_value=0, max_value=10_000)


class RunbookToolSerializer(StrictSerializer):
    query = serializers.CharField(default="", allow_blank=True, max_length=200)
    failure_code = serializers.CharField(default="", allow_blank=True, max_length=64)
    limit = serializers.IntegerField(default=3, min_value=1, max_value=5)


TOOL_SERIALIZERS = {
    "get_ticket": TicketToolSerializer,
    "get_job": JobToolSerializer,
    "get_job_events": EventToolSerializer,
    "search_runbooks": RunbookToolSerializer,
    "inspect_report": JobToolSerializer,
}


class ProposalToolSerializer(JobToolSerializer):
    expected_job_version = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(min_length=1, max_length=1000)
    evidence_ids = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=8)


class ActionToolSerializer(StrictSerializer):
    action_id = serializers.UUIDField()


AGENT_TOOL_SERIALIZERS = TOOL_SERIALIZERS | {
    "propose_retry": ProposalToolSerializer,
    "get_action": ActionToolSerializer,
}


class ExecuteActionSerializer(StrictSerializer):
    request_hash = serializers.RegexField(r"^[0-9a-f]{64}$")


class ReviewActionSerializer(ExecuteActionSerializer):
    decision = serializers.ChoiceField(choices=["approve", "reject"])
    expected_job_version = serializers.IntegerField(min_value=1)
    comment = serializers.CharField(max_length=1000, default="", allow_blank=True)


class QueueSerializer(StrictSerializer):
    state = serializers.ChoiceField(choices=["all", *Ticket.State.values], default="all")
    q = serializers.CharField(max_length=120, default="", allow_blank=True)
    offset = serializers.IntegerField(default=0, min_value=0, max_value=100_000)
    limit = serializers.IntegerField(default=25, min_value=1, max_value=50)


class EvidencePageSerializer(StrictSerializer):
    offset = serializers.IntegerField(default=0, min_value=0, max_value=100_000)
    limit = serializers.IntegerField(default=20, min_value=1, max_value=50)
    focus = serializers.UUIDField(required=False)


class FeedbackSerializer(StrictSerializer):
    request_id = serializers.UUIDField()
    expected_ticket_version = serializers.IntegerField(min_value=1)
    expected_job_version = serializers.IntegerField(min_value=1)
    run_id = serializers.UUIDField(default=None, allow_null=True)
    verdict = serializers.ChoiceField(choices=["accept", "correct", "handoff"])
    disposition = serializers.ChoiceField(choices=["keep", "waiting_on_customer", "escalated"])
    summary = serializers.CharField(max_length=2000)
    reason = serializers.CharField(max_length=1000)
    customer_reply_draft = serializers.CharField(max_length=4000, default="", allow_blank=True)
    handoff_target = serializers.CharField(max_length=120, default="", allow_blank=True)

    def validate(self, attrs):
        if attrs["verdict"] == "handoff" and (
            not attrs["handoff_target"] or attrs["disposition"] != "escalated"
        ):
            raise serializers.ValidationError(
                "A handoff requires a target and escalated disposition."
            )
        if attrs["verdict"] == "accept" and attrs["disposition"] != "keep":
            raise serializers.ValidationError("Accept preserves the current disposition.")
        return attrs
