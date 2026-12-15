"""Provider-neutral types for the LLM gateway.

Messages, stream events and the provider ports.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

# ---- types -------------------------------------------------------------------------------------
Role = Literal["system", "user", "assistant", "tool"]


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    id: str | None = None


class ChatMessage(BaseModel):
    role: Role
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_name: str | None = None  # for role="tool"


class ChatOptions(BaseModel):
    model: str
    temperature: float = 0.2
    max_output_tokens: int = 600


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""
    provider: str = ""


class StreamEvent(BaseModel):
    """One event from a streamed chat completion.

    ``kind="token"`` carries text, ``kind="tool_calls"`` carries the calls the model
    made, ``kind="done"`` carries usage. Exactly one ``done`` ends every stream.
    """

    kind: Literal["token", "tool_calls", "done"]
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: Usage | None = None


class LLMError(RuntimeError):
    """Base gateway error."""


class ProviderUnavailableError(LLMError):
    """Connection/5xx failure before any output: safe to retry on a fallback."""


class ProviderResponseError(LLMError):
    """The provider answered with an error we should not retry (4xx, bad payload)."""


class ChatProvider(Protocol):
    name: str

    def stream_chat(
        self,
        messages: list[ChatMessage],
        options: ChatOptions,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[StreamEvent]: ...
