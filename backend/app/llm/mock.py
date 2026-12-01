"""Scripted in-process provider for tests. It exercises the application's controls; it says nothing about real model quality.

Script items: a ChatResponse, a legacy dict {'text', 'tool_calls', 'finish', 'usage'}, an Exception (raised), or a
callable(messages) -> one of those, where `messages` are the normalised conversation as plain dicts."""
import json

from app.llm.base import LLMProvider
from app.llm.errors import LLMError
from app.llm.types import Capabilities, Capability, ChatRequest, ChatResponse, ToolCall, Usage


class MockProvider(LLMProvider):
    def __init__(self, script, model: str = 'mock-model', provider_id: str = 'mock', capabilities: Capabilities | None = None):
        self.script, self.model, self.provider_id, self.calls = list(script), model, provider_id, []
        self.capabilities = capabilities or Capabilities(text=Capability(supported=True, source='configuration'),
                                                         tools=Capability(supported=True, source='configuration'))

    def chat(self, req: ChatRequest) -> ChatResponse:
        msgs = [m.to_dict() for m in req.messages]
        self.calls.append({'system': req.system, 'messages': json.loads(json.dumps(msgs, default=str)), 'tools': [t.name for t in req.tools],
                           'response_schema': req.response_schema})
        if req.cancel is not None and req.cancel.is_set(): raise LLMError('LLM_CANCELLED')
        if not self.script: raise LLMError('LLM_INVALID_OUTPUT', 'mock script exhausted')
        item = self.script.pop(0)
        if isinstance(item, Exception): raise item
        if callable(item): item = item(msgs)
        if isinstance(item, Exception): raise item
        if isinstance(item, ChatResponse):
            item.provider, item.model = self.provider_id, item.model or self.model
            return item
        calls = [c if isinstance(c, ToolCall) else ToolCall(c['id'], c['name'], c.get('arguments')) for c in item.get('tool_calls', [])]
        u = item.get('usage', {'input_tokens': 1000, 'output_tokens': 100})
        usage = u if isinstance(u, Usage) else Usage(u.get('input_tokens'), u.get('output_tokens'), u.get('cached_input_tokens'))
        return ChatResponse(text=item.get('text', ''), tool_calls=calls, finish_reason=item.get('finish', 'tool_calls' if calls else 'stop'),
                            usage=usage, model=self.model, provider=self.provider_id,
                            structured=item.get('structured'), structured_mode='native' if 'structured' in item else None)
