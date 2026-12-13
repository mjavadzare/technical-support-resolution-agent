import json

import httpx
from django.test import SimpleTestCase
from openai import OpenAI

from support.agent.openai_provider import OpenAIProvider
from support.agent.protocol import AgentStop, Decision
from support.agent.tools import definitions


class OpenAIProviderTests(SimpleTestCase):
    def provider(self, handler):
        client = OpenAI(
            api_key="unit-test-key",
            max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        self.addCleanup(client.close)
        return OpenAIProvider(model="unit-test-model", client=client)

    def test_sdk_request_and_usage_match_responses_api_contract(self):
        requests = []

        def handler(request):
            requests.append(json.loads(request.content))
            return httpx.Response(
                200,
                json={
                    "id": "resp_test",
                    "object": "response",
                    "created_at": 1,
                    "status": "completed",
                    "model": "unit-test-model",
                    "output": [
                        {
                            "type": "function_call",
                            "id": "fc_1",
                            "call_id": "call_1",
                            "name": "get_ticket",
                            "arguments": "{}",
                            "status": "completed",
                        }
                    ],
                    "usage": {
                        "input_tokens": 80,
                        "output_tokens": 12,
                        "total_tokens": 92,
                        "input_tokens_details": {"cached_tokens": 40},
                        "output_tokens_details": {"reasoning_tokens": 0},
                    },
                },
            )

        result = self.provider(handler).complete(
            [], definitions(), timeout=2, max_output_tokens=100, sequence=1
        )
        self.assertEqual(
            (result["input_tokens"], result["output_tokens"], result["cached_tokens"]), (80, 12, 40)
        )
        request = requests[0]
        self.assertFalse(request["store"])
        self.assertFalse(request["parallel_tool_calls"])
        self.assertEqual(request["tool_choice"], "required")
        self.assertEqual(request["include"], ["reasoning.encrypted_content"])
        self.assertTrue(all(tool["strict"] for tool in request["tools"]))

    def test_upstream_error_is_redacted_and_never_retried(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(
                429,
                json={
                    "error": {"message": "sensitive upstream detail", "type": "rate_limit_error"}
                },
            )

        with self.assertRaises(AgentStop) as error:
            self.provider(handler).complete(
                [], definitions(), timeout=2, max_output_tokens=100, sequence=1
            )
        self.assertEqual(str(error.exception), "MODEL_UPSTREAM_UNAVAILABLE")
        self.assertEqual(len(requests), 1)

    def test_invalid_finish_is_rejected_without_permissive_json_fallback(self):
        for value in ["not json", "[]", '{"disposition":"resolved"}']:
            with self.subTest(value=value), self.assertRaises(AgentStop):
                Decision.parse(value)
