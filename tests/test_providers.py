import io
import json

import anthropic
import botocore.exceptions
import httpx2
import pytest

from agent.providers import (
    BEDROCK_MODEL,
    BEDROCK_REGION,
    BedrockProvider,
    ModelRequest,
    OllamaProvider,
    ProviderError,
)
from agent.tools import DRAFT_FINDING_TOOL

REQUEST = ModelRequest(
    system="system text",
    user="<evidence>\n{}\n</evidence>",
    tool=DRAFT_FINDING_TOOL,
    max_tokens=2048,
)
ARGUMENTS = {"category": "malware_sample"}


def _message(content, stop_reason="tool_use", stop_details=None):
    return anthropic.types.Message.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": BEDROCK_MODEL,
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "stop_details": stop_details,
            "usage": {"input_tokens": 1234, "output_tokens": 321},
        }
    )


class FakeMessages:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(result := self.result, Exception):
            raise result
        return result


class FakeClient:
    def __init__(self, result):
        self.messages = FakeMessages(result)


def _bedrock(result):
    client = FakeClient(result)
    return BedrockProvider(client), client.messages


def test_bedrock_defaults_keep_data_in_australia():
    assert BEDROCK_REGION == "ap-southeast-2"
    assert BEDROCK_MODEL == "au.anthropic.claude-sonnet-5-5"


def test_bedrock_request_shape():
    provider, messages = _bedrock(_message([]))
    provider.complete(REQUEST)
    [kwargs] = messages.calls
    assert kwargs["model"] == BEDROCK_MODEL
    assert kwargs["max_tokens"] == 2048
    assert kwargs["system"] == "system text"
    assert kwargs["messages"] == [{"role": "user", "content": REQUEST.user}]
    assert kwargs["tools"] == [{**DRAFT_FINDING_TOOL, "strict": True}]
    assert kwargs["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert kwargs["thinking"] == {"type": "between_tools"}
    assert kwargs["output_config"] == {"effort": "low"}
    assert "temperature" not in kwargs


def test_older_models_get_no_thinking_or_effort_settings():
    client = FakeClient(_message([]))
    BedrockProvider(client, "au.anthropic.claude-haiku-4-5-20251001-v1:0").complete(REQUEST)
    [kwargs] = client.messages.calls
    assert kwargs["model"] == "au.anthropic.claude-haiku-4-5-20251001-v1:0"
    assert "thinking" not in kwargs
    assert "output_config" not in kwargs
    assert kwargs["tools"] == [{**DRAFT_FINDING_TOOL, "strict": True}]


def test_bedrock_reply_carries_tool_calls_and_usage():
    content = [
        {"type": "text", "text": "Drafting."},
        {"type": "tool_use", "id": "toolu_1", "name": "draft_finding", "input": ARGUMENTS},
    ]
    provider, _ = _bedrock(_message(content))
    reply = provider.complete(REQUEST)
    assert reply.stop_reason == "tool_use"
    assert [(c.name, c.arguments) for c in reply.tool_calls] == [("draft_finding", ARGUMENTS)]
    assert (reply.input_tokens, reply.output_tokens) == (1234, 321)
    assert reply.refusal_category is None


def test_bedrock_refusal_keeps_its_category():
    details = {"type": "refusal", "category": "cyber", "explanation": None}
    provider, _ = _bedrock(_message([], stop_reason="refusal", stop_details=details))
    reply = provider.complete(REQUEST)
    assert (reply.stop_reason, reply.refusal_category, reply.tool_calls) == ("refusal", "cyber", ())


def _status_error(code):
    request = httpx2.Request("POST", "https://bedrock-runtime.ap-southeast-2.amazonaws.com")
    return anthropic.APIStatusError(
        "error", response=httpx2.Response(code, request=request), body=None
    )


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (_status_error(403), "api_status_403"),
        (_status_error(429), "api_status_429"),
        (
            anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x")),
            "api_unavailable",
        ),
        (botocore.exceptions.NoCredentialsError(), "api_unavailable"),
    ],
)
def test_bedrock_errors_become_fixed_codes(error, reason):
    provider, _ = _bedrock(error)
    with pytest.raises(ProviderError) as caught:
        provider.complete(REQUEST)
    assert caught.value.reason == reason


def _opener(payload):
    calls = []

    def open_(request, timeout):
        calls.append((request, timeout))
        if isinstance(payload, Exception):
            raise payload
        return io.BytesIO(payload if isinstance(payload, bytes) else json.dumps(payload).encode())

    return open_, calls


def test_ollama_request_shape():
    opener, calls = _opener({"message": {"content": "no"}, "done_reason": "stop"})
    OllamaProvider("local-model", opener=opener).complete(REQUEST)
    [(request, timeout)] = calls
    assert timeout == 300
    body = json.loads(request.data)
    assert request.full_url == "http://127.0.0.1:11434/api/chat"
    assert request.get_method() == "POST"
    assert body["model"] == "local-model"
    assert body["stream"] is False
    assert body["messages"] == [
        {"role": "system", "content": "system text"},
        {"role": "user", "content": REQUEST.user},
    ]
    [tool] = body["tools"]
    assert tool["function"]["name"] == "draft_finding"
    assert tool["function"]["parameters"] == DRAFT_FINDING_TOOL["input_schema"]
    assert body["options"]["num_predict"] == 2048


def test_ollama_reply_maps_tool_calls_and_counts():
    payload = {
        "message": {
            "content": "",
            "tool_calls": [{"function": {"name": "draft_finding", "arguments": ARGUMENTS}}],
        },
        "done_reason": "stop",
        "prompt_eval_count": 900,
        "eval_count": 200,
    }
    reply = OllamaProvider("m", opener=_opener(payload)[0]).complete(REQUEST)
    assert reply.stop_reason == "tool_use"
    assert [(c.name, c.arguments) for c in reply.tool_calls] == [("draft_finding", ARGUMENTS)]
    assert (reply.input_tokens, reply.output_tokens) == (900, 200)


def test_ollama_text_only_reply_has_no_tool_call():
    payload = {"message": {"content": "I think it is bad."}, "done_reason": "stop"}
    reply = OllamaProvider("m", opener=_opener(payload)[0]).complete(REQUEST)
    assert (reply.stop_reason, reply.tool_calls) == ("stop", ())


@pytest.mark.parametrize("payload", [ConnectionRefusedError(), b"not json", {"done": True}])
def test_ollama_failures_become_a_fixed_code(payload):
    with pytest.raises(ProviderError) as caught:
        OllamaProvider("m", opener=_opener(payload)[0]).complete(REQUEST)
    assert caught.value.reason == "ollama_unavailable"


def test_ollama_host_must_be_http():
    with pytest.raises(ValueError, match="http"):
        OllamaProvider("m", host="file:///etc/passwd")
