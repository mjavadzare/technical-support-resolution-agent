import copy
import json
from datetime import UTC, datetime

from django.conf import settings
from django.test import SimpleTestCase

from support.agent.context import COMPACT, LEGACY, context_bytes, encode_observation
from support.agent.loop import INSTRUCTIONS, investigate
from support.agent.protocol import AgentStop
from support.agent.tools import definitions
from support.tests.agent_helpers import ScriptedProvider, finish


class FixtureClient:
    ticket_id = "offline-ticket"
    clock = datetime(2026, 12, 13, tzinfo=UTC)

    def __init__(self):
        self.calls = 0

    def call(self, name, **arguments):
        self.calls += 1
        return {
            "data": {
                "message": "ستون مبلغ را بررسی کن — café",
                "values": [None, True, 3, {"a": "b"}],
            },
            "evidence_id": f"stored-evidence-{self.calls}",
            "observed_at": self.clock.isoformat(),
            "job_version": 1,
        }


class CapturingProvider(ScriptedProvider):
    def __init__(self):
        super().__init__(
            [
                ("get_ticket", {}),
                ("get_ticket", {}),
                finish("escalate", "insufficient_evidence", "insufficient_evidence"),
            ]
        )
        self.histories = []

    def complete(self, history, *args, **kwargs):
        self.histories.append(copy.deepcopy(history))
        result = super().complete(history, *args, **kwargs)
        result["output"].insert(
            0,
            {
                "type": "reasoning",
                "id": f"opaque-{self.calls}",
                "encrypted_content": "opaque-fixture-not-real-reasoning",
            },
        )
        return result


class ContextTests(SimpleTestCase):
    def test_profiles_preserve_unicode_nested_values_and_error_citations(self):
        for observation in [
            FixtureClient().call("get_ticket"),
            {"error": {"code": "UPSTREAM_UNAVAILABLE"}, "evidence_id": "real-id"},
        ]:
            reference = encode_observation(observation, LEGACY)
            compact = encode_observation(observation, COMPACT)
            self.assertEqual(json.loads(reference), json.loads(compact))
            self.assertLess(len(compact.encode()), len(reference.encode()))
        with self.assertRaisesRegex(AgentStop, "CONTEXT_PROFILE_INVALID"):
            encode_observation({}, "invented")

    def test_production_loop_preserves_reasoning_prefix_and_records_context_size(self):
        totals = {}
        for profile in [LEGACY, COMPACT]:
            provider = CapturingProvider()
            records = []

            def record_call(sequence, values, record=None, records=records):
                if values is None:
                    record = {}
                    records.append(record)
                    return record
                record.update(values)

            investigate(
                FixtureClient(),
                provider,
                settings.INVESTIGATION_BUDGET,
                context_profile=profile,
                on_call=record_call,
            )
            for previous, latest in zip(provider.histories, provider.histories[1:], strict=False):
                self.assertEqual(previous, latest[: len(previous)])
            self.assertEqual(
                provider.histories[2][1]["encrypted_content"], "opaque-fixture-not-real-reasoning"
            )
            self.assertEqual(len(records), 3)
            for record, history in zip(records, provider.histories, strict=True):
                self.assertEqual(
                    record["context_bytes"], context_bytes(INSTRUCTIONS, definitions(), history)
                )
            totals[profile] = sum(record["context_bytes"] for record in records)
        self.assertLess(totals[COMPACT], totals[LEGACY])

    def test_context_limit_is_checked_before_provider_and_unknown_profile_stops(self):
        for options, budget in [
            ({}, settings.INVESTIGATION_BUDGET | {"max_context_bytes": 1}),
            ({"context_profile": "unknown"}, settings.INVESTIGATION_BUDGET),
        ]:
            provider = CapturingProvider()
            with self.assertRaises(AgentStop):
                investigate(FixtureClient(), provider, budget, **options)
            self.assertEqual(provider.calls, 0)
