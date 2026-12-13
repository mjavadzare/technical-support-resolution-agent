"""Lossless tool-output encoders. Previously appended history is never rewritten."""

import json

from support.agent.protocol import AgentStop

ENCODER_VERSION = "tool-json-v1"
LEGACY = "legacy-json-v1"
COMPACT = "compact-json-v1"
PROFILES = (LEGACY, COMPACT)


def encode_observation(observation, profile=LEGACY):
    if profile == LEGACY:
        return json.dumps(observation)
    if profile == COMPACT:
        return json.dumps(observation, ensure_ascii=False, separators=(",", ":"))
    raise AgentStop("CONTEXT_PROFILE_INVALID")


def context_bytes(instructions, tools, history):
    """UTF-8 context envelope only; not tokenizer counts or complete HTTP request bytes."""
    return len(
        json.dumps(
            {"instructions": instructions, "tools": tools, "input": history},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )
