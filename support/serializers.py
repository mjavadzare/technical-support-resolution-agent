from collections.abc import Mapping

from rest_framework import serializers

from support.models import Job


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
