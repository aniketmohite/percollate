"""Provider-independent message, tool, usage and capability contracts.

Everything the agent and the semantic review exchange with a language model goes through these types. Adapters translate
them to and from each provider's wire format; nothing outside `app/llm/adapters/` knows any provider's request shape.
"""
from __future__ import annotations

import threading
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal['user', 'assistant', 'tool']
FinishReason = Literal['stop', 'tool_calls', 'length', 'refusal', 'content_filter', 'pause', 'unknown']


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Any                       # parsed JSON object; None when the model produced unparsable arguments
    raw_arguments: str | None = None     # original text, kept only when parsing failed (for diagnostics)


@dataclass
class ToolResult:
    call_id: str
    name: str
    content: str                         # JSON text produced by the application
    is_error: bool = False


@dataclass
class Message:
    role: Role
    text: str = ''
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)
    # Opaque data an adapter needs to replay its own assistant turn exactly (e.g. reasoning blocks or signatures). Keyed by
    # provider id; ignored by every other adapter, so a conversation never leaks one provider's internals to another.
    provider_state: dict | None = None

    def to_dict(self) -> dict:
        d = asdict(self); d.pop('provider_state', None)
        return d


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict                     # JSON Schema (object) of the tool's validated input contract


@dataclass
class Usage:
    """Token usage as reported by the provider. None = not reported (never guessed).
    input_tokens counts ALL input tokens, including cache reads and writes (adapters normalise provider conventions)."""
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_input_tokens: int | None = None
    cache_write_tokens: int | None = None
    reasoning_tokens: int | None = None

    @property
    def complete(self) -> bool:
        return self.input_tokens is not None and self.output_tokens is not None


@dataclass
class ChatRequest:
    system: str
    messages: list[Message]
    tools: list[ToolSpec] = field(default_factory=list)
    response_schema: dict | None = None  # request a JSON object matching this schema (structured output)
    schema_name: str = 'response'
    max_output_tokens: int | None = None
    timeout_s: float | None = None
    cancel: threading.Event | None = None
    strict_schema: bool = False          # ask the provider to enforce the schema exactly where its protocol supports it


@dataclass
class ChatResponse:
    text: str
    tool_calls: list[ToolCall]
    finish_reason: FinishReason
    usage: Usage
    model: str
    provider: str
    duration_ms: int = 0
    structured: Any = None               # parsed JSON when response_schema was requested and parsing succeeded
    structured_mode: str | None = None   # 'native' | 'prompt' | None
    provider_state: dict | None = None
    raw_finish_reason: str | None = None

    def as_message(self) -> Message:
        return Message('assistant', self.text, list(self.tool_calls), [], self.provider_state)


@dataclass
class StreamEvent:
    type: Literal['text', 'done']
    text: str = ''
    usage: Usage | None = None
    finish_reason: FinishReason | None = None


# ------------------------------------------------------------------ capabilities (persisted / returned by the API)
CapSource = Literal['probe', 'model_metadata', 'protocol', 'configuration', 'unknown']


class Capability(BaseModel):
    model_config = ConfigDict(extra='forbid')
    supported: bool | None = None        # None = unknown (not verified)
    source: CapSource = 'unknown'
    detail: str = ''


class Capabilities(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: Capability = Field(default_factory=Capability)
    tools: Capability = Field(default_factory=Capability)
    structured_output: Capability = Field(default_factory=Capability)
    streaming: Capability = Field(default_factory=Capability)
    usage_reporting: Capability = Field(default_factory=Capability)
    parallel_tool_calls: Capability = Field(default_factory=Capability)
    context_window: int | None = None
    context_window_source: CapSource = 'unknown'
    max_output_tokens: int | None = None
    checked_at: str | None = None
    fingerprint: str | None = None       # provider|model|base_url hash the results belong to

    def agent_ready(self) -> tuple[bool | None, str]:
        """The agent needs text generation and native tool calling. Unknown is not ready (a probe must confirm)."""
        if self.tools.supported is False:
            return False, ('This model did not perform native tool calling. The financial assistant needs it to run calculations '
                           'through validated tools; choose a tool-capable model. Deterministic features still work.')
        if self.text.supported is False:
            return False, 'This model did not return text in the connection test.'
        if self.tools.supported and self.text.supported is not False:
            return True, 'Tool calling verified.'
        return None, 'Tool calling has not been verified yet: run "Test connection".'
