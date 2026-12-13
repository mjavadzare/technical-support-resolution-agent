import copy
import hashlib
import json

from django.conf import settings

from evaluation.types import Recommendation
from support.agent.context import ENCODER_VERSION, LEGACY
from support.agent.loop import INSTRUCTIONS, PROMPT_VERSION, investigate
from support.agent.openai_provider import OpenAIProvider
from support.agent.tools import definitions


class OpenAIInvestigator:
    """Uses the production loop; evaluation exposes observation tools only."""

    name = "openai-investigator-v1"
    uses_models = True

    def __init__(self, *, provider=None, budget=None, context_profile=LEGACY):
        self.provider = provider or OpenAIProvider()
        self.budget = copy.deepcopy(budget or settings.INVESTIGATION_BUDGET)
        self.last_model_usage = []
        self.context_profile = context_profile

    def metadata(self):
        return {
            "provider": self.provider.name,
            "requested_model": self.provider.model,
            "prompt_version": PROMPT_VERSION,
            "instructions_sha256": hashlib.sha256(INSTRUCTIONS.encode()).hexdigest(),
            "budget": self.budget,
            "proposal_tools_enabled": False,
            "context_profile": self.context_profile,
            "context_encoder_version": ENCODER_VERSION,
            "tools_sha256": hashlib.sha256(
                json.dumps(definitions(), sort_keys=True).encode()
            ).hexdigest(),
        }

    def close(self):
        if hasattr(self.provider, "close"):
            self.provider.close()

    def investigate(self, client):
        self.last_model_usage = []

        def record_call(sequence, values, record=None):
            if values is None:
                record = {
                    "sequence": sequence,
                    "status": "started",
                    "input_tokens": None,
                    "output_tokens": None,
                }
                self.last_model_usage.append(record)
                return record
            record.update(values)

        decision = investigate(
            client,
            self.provider,
            self.budget,
            on_call=record_call,
            context_profile=self.context_profile,
        )
        return Recommendation(
            decision.disposition,
            decision.diagnosis,
            decision.reason,
            tuple(decision.evidence_ids),
            decision.job_version,
            decision.validation_field,
        )
