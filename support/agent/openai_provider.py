import time

import httpx
from django.conf import settings
from openai import APIError, OpenAI

from support.agent.loop import instructions_for
from support.agent.protocol import AgentStop


class OpenAIProvider:
    name = "openai-responses"

    def __init__(self, *, model=None, client=None, language="en"):
        self.instructions = instructions_for(language)
        self.model = model or settings.OPENAI_MODEL
        if not self.model or (client is None and not settings.OPENAI_API_KEY):
            raise AgentStop("MODEL_NOT_CONFIGURED")
        self.client = client or OpenAI(
            api_key=settings.OPENAI_API_KEY,
            base_url="https://api.openai.com/v1",
            max_retries=0,
            # Do not send a configured API key through environment-provided proxies.
            http_client=httpx.Client(trust_env=False),
        )

    def close(self):
        self.client.close()

    def complete(self, history, tools, *, timeout, max_output_tokens, sequence, on_call=None):
        record = on_call(sequence, None) if on_call else None
        started = time.perf_counter()
        try:
            response = self.client.responses.create(
                model=self.model,
                instructions=self.instructions,
                input=history,
                tools=tools,
                tool_choice="required",
                parallel_tool_calls=False,
                store=False,
                include=["reasoning.encrypted_content"],
                max_output_tokens=max_output_tokens,
                timeout=timeout,
            )
            usage = response.usage
            if not usage:
                raise AgentStop("MODEL_USAGE_UNAVAILABLE")
            data = {
                "response_id": response.id,
                "model": response.model,
                "status": response.status,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cached_tokens": usage.input_tokens_details.cached_tokens,
                "output": [
                    item.model_dump(mode="json", exclude_none=True) for item in response.output
                ],
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
        except (APIError, AgentStop) as exc:
            code = exc.code if isinstance(exc, AgentStop) else "MODEL_UPSTREAM_UNAVAILABLE"
            if on_call:
                on_call(
                    sequence,
                    {
                        "error_code": code,
                        "status": "failed",
                        "latency_ms": int((time.perf_counter() - started) * 1000),
                    },
                    record,
                )
            raise AgentStop(code) from None
        if on_call:
            on_call(
                sequence, {key: value for key, value in data.items() if key != "output"}, record
            )
        return data
