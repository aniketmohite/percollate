"""OpenAI Chat Completions protocol. One adapter for OpenAI and every compatible endpoint (DeepSeek, OpenRouter, Groq, Ollama,
LM Studio, other /v1/chat/completions servers). Differences between endpoints are profile data (base URL, key, max-tokens
field) and per-model capabilities, never branches on the vendor name in business logic."""
import json, time, uuid

from app.llm.base import HTTPAdapter, elapsed_ms, parse_json_text, prompt_mode_instruction
from app.llm.errors import LLMError
from app.llm.schema import inline_refs
from app.llm.types import ChatRequest, ChatResponse, StreamEvent, ToolCall, Usage

FINISH = {'stop': 'stop', 'tool_calls': 'tool_calls', 'function_call': 'tool_calls', 'length': 'length', 'content_filter': 'content_filter'}
OPTION_KEYS = ('temperature', 'top_p', 'seed', 'reasoning_effort', 'parallel_tool_calls')


class OpenAIProtocolAdapter(HTTPAdapter):
    protocol = 'openai'
    structured_native: bool | None = None      # set from capabilities; None = try native, fall back to prompt mode if rejected

    def _headers(self) -> dict:
        return {'Authorization': f'Bearer {self.cfg.api_key}'} if self.cfg.api_key else {}

    # ---------------------------------------------------------------- request
    def _messages(self, req: ChatRequest, system: str) -> list[dict]:
        out = [{'role': 'system', 'content': system}] if system else []
        for m in req.messages:
            if m.role == 'user':
                out.append({'role': 'user', 'content': m.text})
            elif m.role == 'assistant':
                d = {'role': 'assistant', 'content': m.text or ('' if not m.tool_calls else None)}
                if m.tool_calls:
                    d['tool_calls'] = [{'id': c.id, 'type': 'function', 'function': {'name': c.name, 'arguments': _args_text(c)}} for c in m.tool_calls]
                out.append(d)
            else:
                for r in m.tool_results:
                    out.append({'role': 'tool', 'tool_call_id': r.call_id, 'content': r.content})
                if m.text: out.append({'role': 'user', 'content': m.text})
        return out

    def build_body(self, req: ChatRequest, native_structured: bool) -> dict:
        system = req.system
        body: dict = {'model': self.model}
        if req.response_schema is not None:
            if native_structured:
                body['response_format'] = {'type': 'json_schema', 'json_schema': {'name': req.schema_name, 'schema': inline_refs(req.response_schema), 'strict': bool(req.strict_schema)}}
            else:
                system = f'{system}\n\n{prompt_mode_instruction(req.response_schema)}'.strip()
        body['messages'] = self._messages(req, system)
        body[self.profile.max_tokens_field] = req.max_output_tokens or self.cfg.max_output_tokens
        if req.tools:
            body['tools'] = [{'type': 'function', 'function': {'name': t.name, 'description': t.description[:1024],
                                                                'parameters': inline_refs(t.parameters)}} for t in req.tools]
            body['tool_choice'] = 'auto'
        body.update({k: v for k, v in self.cfg.options.items() if k in OPTION_KEYS})
        return body

    def chat(self, req: ChatRequest) -> ChatResponse:
        t0 = time.perf_counter()
        native = req.response_schema is not None and self.structured_native is not False
        try:
            data = self._post(f'{self.base_url}/chat/completions', self.build_body(req, native), req)
        except LLMError as e:
            if not (native and e.code == 'LLM_UNSUPPORTED_CAPABILITY' and req.response_schema is not None): raise
            native = False                                           # endpoint rejected json_schema: strict app-side validation still applies
            data = self._post(f'{self.base_url}/chat/completions', self.build_body(req, False), req)
        return self.parse(data, req, native, elapsed_ms(t0))

    # ---------------------------------------------------------------- response
    def parse(self, data: dict, req: ChatRequest, native: bool, ms: int) -> ChatResponse:
        choices = data.get('choices')
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise LLMError('LLM_INVALID_OUTPUT', f'{self.profile.label} returned no choices.', provider=self.provider_id)
        msg = choices[0].get('message') or {}
        content = msg.get('content')
        if isinstance(content, list):
            content = ''.join(p.get('text', '') for p in content if isinstance(p, dict))
        text = content or ''
        calls = []
        for i, tc in enumerate(msg.get('tool_calls') or []):
            fn = (tc or {}).get('function') or {}
            raw = fn.get('arguments')
            args, raw_text = _parse_args(raw)
            calls.append(ToolCall(id=str(tc.get('id') or f'call_{i}_{uuid.uuid4().hex[:8]}'), name=str(fn.get('name') or ''), arguments=args, raw_arguments=raw_text))
        raw_finish = choices[0].get('finish_reason')
        finish = FINISH.get(raw_finish or '', 'unknown')
        if msg.get('refusal'):
            finish, text = 'refusal', text or str(msg['refusal'])
        if calls and finish in ('stop', 'unknown'): finish = 'tool_calls'
        structured = parse_json_text(text) if req.response_schema is not None else None
        return ChatResponse(text=text, tool_calls=calls, finish_reason=finish, usage=_usage(data.get('usage')), model=str(data.get('model') or self.model),
                            provider=self.provider_id, duration_ms=ms, structured=structured,
                            structured_mode=('native' if native else 'prompt') if req.response_schema is not None else None, raw_finish_reason=raw_finish)

    stream_usage_supported: bool | None = None   # learned per adapter: endpoints that reject stream_options are retried without it

    def stream(self, req: ChatRequest):
        body = self.build_body(req, False); body['stream'] = True
        if self.stream_usage_supported is not False:
            body['stream_options'] = {'include_usage': True}            # usage for streamed responses (otherwise not reported)
        try:
            yield from self._stream_events(body, req)
            if 'stream_options' in body: self.stream_usage_supported = True
        except LLMError as e:
            if 'stream_options' not in body or e.code not in ('LLM_REQUEST_REJECTED', 'LLM_UNSUPPORTED_CAPABILITY'): raise
            self.stream_usage_supported = False                         # compatible server without stream_options: usage stays unknown
            body.pop('stream_options')
            yield from self._stream_events(body, req)

    def _stream_events(self, body: dict, req: ChatRequest):
        usage = None; finish = None
        for ev in self._sse(f'{self.base_url}/chat/completions', body, req):
            if ev.get('usage'): usage = _usage(ev['usage'])
            for ch in ev.get('choices') or []:
                delta = (ch or {}).get('delta') or {}
                if delta.get('content'): yield StreamEvent('text', text=delta['content'])
                if ch.get('finish_reason'): finish = FINISH.get(ch['finish_reason'], 'unknown')
        yield StreamEvent('done', usage=usage or Usage(), finish_reason=finish or 'unknown')

    # ---------------------------------------------------------------- discovery
    def list_models(self) -> list[dict]:
        data = self._get(f'{self.base_url}/models')
        items = data.get('data') if isinstance(data.get('data'), list) else data.get('models') or []
        out = []
        for m in items:
            if not isinstance(m, dict) or not m.get('id'): continue
            row = {'id': str(m['id'])}
            if m.get('context_length'): row['context_window'] = int(m['context_length'])
            if isinstance(m.get('supported_parameters'), list): row['supported_parameters'] = m['supported_parameters']
            out.append(row)
        return out

    def model_metadata(self) -> dict:
        try:
            if 'openrouter_models' in self.profile.metadata:
                for m in self.list_models():
                    if m['id'] == self.model:
                        sp = m.get('supported_parameters') or []
                        return {'source': 'OpenRouter models API', 'context_window': m.get('context_window'),
                                'tools': ('tools' in sp) if sp else None,
                                'structured_output': ('structured_outputs' in sp or 'response_format' in sp) if sp else None}
                return {}
            root = self.base_url[:-3] if self.base_url.endswith('/v1') else self.base_url
            if 'ollama_show' in self.profile.metadata:
                d = self._post(f'{root}/api/show', {'model': self.model})
                caps = d.get('capabilities') if isinstance(d.get('capabilities'), list) else None
                ctx = next((v for k, v in (d.get('model_info') or {}).items() if k.endswith('.context_length')), None)
                return {'source': 'Ollama /api/show', 'tools': ('tools' in caps) if caps is not None else None, 'context_window': ctx}
            if 'lmstudio_models' in self.profile.metadata:
                d = self._get(f'{root}/api/v0/models/{self.model}')
                caps = d.get('capabilities') if isinstance(d.get('capabilities'), list) else None
                return {'source': 'LM Studio /api/v0/models', 'context_window': d.get('max_context_length'),
                        'tools': ('tool_use' in caps) if caps is not None else None}
        except LLMError:
            return {}
        return {}


def _args_text(c: ToolCall) -> str:
    if c.arguments is None and c.raw_arguments is not None: return c.raw_arguments
    return json.dumps(c.arguments if c.arguments is not None else {})


def _parse_args(raw):
    if isinstance(raw, dict): return raw, None
    if raw is None or raw == '': return {}, None
    try:
        v = json.loads(raw)
        return (v, None) if isinstance(v, dict) else (v, str(raw)[:2000])
    except (TypeError, ValueError):
        return None, str(raw)[:2000]


def _usage(u) -> Usage:
    if not isinstance(u, dict): return Usage()
    pt, ct = u.get('prompt_tokens'), u.get('completion_tokens')
    cached = (u.get('prompt_tokens_details') or {}).get('cached_tokens')
    if cached is None: cached = u.get('prompt_cache_hit_tokens')
    reasoning = (u.get('completion_tokens_details') or {}).get('reasoning_tokens')
    return Usage(int(pt) if pt is not None else None, int(ct) if ct is not None else None,
                 int(cached) if cached is not None else None, None, int(reasoning) if reasoning is not None else None)
