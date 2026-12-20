"""Thin model-provider interface: one request in, one reply out. No loop, no retries of our own.

- `BedrockProvider`: Claude Sonnet 5.5 on Amazon Bedrock through the AU geo inference profile,
  which keeps requests in ap-southeast-2 (Sydney) and ap-southeast-4 (Melbourne).
- `OllamaProvider`: a local Ollama server, for development at no cost.

Each provider offers the model exactly the one tool in the request and reports back whatever tool
calls the model made; deciding which calls are allowed is the toolbox's job, not the provider's.
"""

import json
import os
import urllib.request
from collections.abc import Callable
from typing import IO, Protocol, Self

import anthropic
import botocore.exceptions
from pydantic import BaseModel, ConfigDict, Field, ValidationError

BEDROCK_REGION = "ap-southeast-2"
BEDROCK_MODEL = "au.anthropic.claude-sonnet-5-5"
OLLAMA_HOST = "http://127.0.0.1:11434"


class ModelRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    system: str
    user: str
    tool: dict[str, object]
    max_tokens: int


class ToolCall(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    arguments: object


class ModelReply(BaseModel):
    model_config = ConfigDict(frozen=True)

    stop_reason: str | None
    tool_calls: tuple[ToolCall, ...]
    input_tokens: int
    output_tokens: int
    refusal_category: str | None = None


class ProviderError(RuntimeError):
    """The call failed. `reason` is a fixed code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Provider(Protocol):
    name: str

    def complete(self, request: ModelRequest) -> ModelReply: ...


def model_settings(model: str) -> dict[str, object]:
    """Thinking and effort for the model. Sonnet 5.5 rejects disabled thinking, so "between_tools"
    turns up-front thinking off there. Older models, such as the Claude Haiku 4.5 stopgap, take
    neither field and run without thinking when it is left out."""
    if model.endswith("claude-sonnet-5-5"):
        return {"thinking": {"type": "between_tools"}, "output_config": {"effort": "low"}}
    return {}


class BedrockProvider:
    name = "bedrock"

    def __init__(self, client: anthropic.AnthropicBedrock, model: str = BEDROCK_MODEL) -> None:
        self._client = client
        self.model = model

    @classmethod
    def from_env(cls) -> Self:
        region = os.environ.get("THREATLENS_BEDROCK_REGION", BEDROCK_REGION)
        client = anthropic.AnthropicBedrock(aws_region=region, max_retries=2, timeout=120)
        return cls(client, os.environ.get("THREATLENS_BEDROCK_MODEL", BEDROCK_MODEL))

    def complete(self, request: ModelRequest) -> ModelReply:
        # Sonnet 5.5 rejects forced tool_choice, so every model gets "auto" and the prompt names
        # the tool; strict mode holds the input to the schema.
        try:
            message = self._client.messages.create(
                model=self.model,
                max_tokens=request.max_tokens,
                system=request.system,
                messages=[{"role": "user", "content": request.user}],
                tools=[{**request.tool, "strict": True}],
                tool_choice={"type": "auto", "disable_parallel_tool_use": True},
                **model_settings(self.model),
            )
        except anthropic.APIStatusError as exc:
            raise ProviderError(f"api_status_{exc.status_code}") from exc
        except (anthropic.APIError, botocore.exceptions.BotoCoreError) as exc:
            raise ProviderError("api_unavailable") from exc
        return ModelReply(
            stop_reason=message.stop_reason,
            tool_calls=tuple(
                ToolCall(name=block.name, arguments=block.input)
                for block in message.content
                if block.type == "tool_use"
            ),
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            refusal_category=message.stop_details.category if message.stop_details else None,
        )


class _OllamaFunction(BaseModel):
    name: str
    arguments: object


class _OllamaToolCall(BaseModel):
    function: _OllamaFunction


class _OllamaMessage(BaseModel):
    tool_calls: list[_OllamaToolCall] = Field(default_factory=list)


class _OllamaReply(BaseModel):
    message: _OllamaMessage
    done_reason: str | None = None
    prompt_eval_count: int = 0
    eval_count: int = 0


Opener = Callable[..., IO[bytes]]


class OllamaProvider:
    name = "ollama"

    def __init__(
        self, model: str, host: str = OLLAMA_HOST, opener: Opener = urllib.request.urlopen
    ) -> None:
        if not host.startswith(("http://", "https://")):
            raise ValueError("Ollama host must be an http(s) URL")
        self.model = model
        self._url = host.rstrip("/") + "/api/chat"
        self._open = opener

    @classmethod
    def from_env(cls) -> Self:
        model = os.environ["THREATLENS_OLLAMA_MODEL"]
        return cls(model, os.environ.get("OLLAMA_HOST", OLLAMA_HOST))

    def complete(self, request: ModelRequest) -> ModelReply:
        body = {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
            "tools": [{"type": "function", "function": _ollama_function(request.tool)}],
            "options": {"num_predict": request.max_tokens, "temperature": 0},
        }
        http_request = urllib.request.Request(  # noqa: S310 (scheme checked in __init__)
            self._url,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self._open(http_request, timeout=300) as response:
                reply = _OllamaReply.model_validate_json(response.read())
        except (OSError, ValidationError) as exc:
            raise ProviderError("ollama_unavailable") from exc
        calls = tuple(
            ToolCall(name=c.function.name, arguments=c.function.arguments)
            for c in reply.message.tool_calls
        )
        return ModelReply(
            stop_reason="tool_use" if calls else reply.done_reason,
            tool_calls=calls,
            input_tokens=reply.prompt_eval_count,
            output_tokens=reply.eval_count,
        )


def _ollama_function(tool: dict[str, object]) -> dict[str, object]:
    return {
        "name": tool["name"],
        "description": tool["description"],
        "parameters": tool["input_schema"],
    }
