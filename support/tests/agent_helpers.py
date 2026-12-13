"""Scripted protocol fixtures, not an LLM or a quality benchmark."""

import json


def observations(history):
    return [
        json.loads(item["output"]) for item in history if item.get("type") == "function_call_output"
    ]


class ScriptedProvider:
    name = "scripted-test"
    model = "scripted-test"

    def __init__(self, steps):
        self.steps = list(steps)
        self.calls = 0

    def complete(self, history, tools, *, timeout, max_output_tokens, sequence, on_call=None):
        self.calls += 1
        record = on_call(sequence, None) if on_call else None
        step = self.steps.pop(0)
        name, arguments = step(history) if callable(step) else step
        result = {
            "response_id": f"scripted-{self.calls}",
            "status": "completed",
            "input_tokens": 20,
            "output_tokens": 10,
            "cached_tokens": 0,
            "latency_ms": 0,
            "output": [
                {
                    "type": "function_call",
                    "name": name,
                    "arguments": json.dumps(arguments),
                    "call_id": f"call-{self.calls}",
                }
            ],
        }
        if on_call:
            on_call(
                sequence, {key: value for key, value in result.items() if key != "output"}, record
            )
        return result


def job_call(name):
    return lambda history: (name, {"job_id": observations(history)[0]["data"]["job_id"]})


def finish(disposition, diagnosis, reason, field=None):
    def step(history):
        values = observations(history)
        return "finish_investigation", {
            "disposition": disposition,
            "diagnosis": diagnosis,
            "reason": reason,
            "evidence_ids": [value["evidence_id"] for value in values],
            "job_version": values[-1]["job_version"],
            "validation_field": field,
            "summary": "Decision based on the scoped observations.",
            "uncertainty": "Synthetic test; operator review is required.",
            "customer_reply_draft": "We investigated the report. The next step needs review.",
        }

    return step
