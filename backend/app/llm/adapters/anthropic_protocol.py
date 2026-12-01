"""Anthropic Messages API (raw HTTPS through the guarded client). Assistant turns are replayed with their original content
blocks (provider_state) so reasoning blocks stay intact across tool calls."""
import time

from app.llm.base import HTTPAdapter, elapsed_ms, parse_json_text, prompt_mode_instruction
from app.llm.errors import LLMError
from app.llm.schema import inline_refs
from app.llm.types import ChatRequest, ChatResponse, StreamEvent, ToolCall, Usage

API_VERSION = '2023-06-01'
FINISH = {'end_turn': 'stop', 'stop_sequence': 'stop', 'tool_use': 'tool_calls', 'max_tokens': 'length', 'refusal': 'refusal',
          'pause_turn': 'pause', 'model_context_window_exceeded': 'length'}
OPTION_KEYS = ('temperature', 'top_p', 'thinking')


class AnthropicAdapter(HTTPAdapter):
    protocol = 'anthropic'
    structured_native: bool | None = None

    def _headers(self) -> dict:
        return {'x-api-key': self.cfg.api_key or '', 'anthropic-version': API_VERSION}

    def _messages(self, req: ChatRequest) -> list[dict]:
        out: list[dict] = []
        for m in req.messages:
            if m.role == 'user':
                role, blocks = 'user', [{'type': 'text', 'text': m.text or ' '}]
            elif m.role == 'assistant':
                role = 'assistant'
                st = (m.provider_state or {}).get('anthropic')
                if st and isinstance(st.get('content'), list):
                    blocks = st['content']
                else:
                    blocks = ([{'type': 'text', 'text': m.text}] if m.text else []) + [
                        {'type': 'tool_use', 'id': c.id, 'name': c.name, 'input': c.arguments if isinstance(c.arguments, dict) else {}} for c in m.tool_calls]
                    blocks = blocks or [{'type': 'text', 'text': ' '}]
            else:
                role = 'user'
                blocks = [{'type': 'tool_result', 'tool_use_id': r.call_id, 'content': r.content, **({'is_error': True} if r.is_error else {})}
                          for r in m.tool_results] + ([{'type': 'text', 'text': m.text}] if m.text else [])
            if out and out[-1]['role'] == role:
                out[-1]['content'] = out[-1]['content'] + blocks         # the API expects alternating turns
            else:
                out.append({'role': role, 'content': blocks})
        return out

    def build_body(self, req: ChatRequest, native_structured: bool) -> dict:
        system = req.system
        oc: dict = {}
        if self.cfg.options.get('effort'): oc['effort'] = self.cfg.options['effort']
        if req.response_schema is not None:
            if native_structured: oc['format'] = {'type': 'json_schema', 'schema': inline_refs(req.response_schema)}
            else: system = f'{system}\n\n{prompt_mode_instruction(req.response_schema)}'.strip()
        body: dict = {'model': self.model, 'max_tokens': req.max_output_tokens or self.cfg.max_output_tokens, 'messages': self._messages(req)}
        if system: body['system'] = [{'type': 'text', 'text': system, 'cache_control': {'type': 'ephemeral'}}]
        if req.tools:
            tools = [{'name': t.name, 'description': t.description, 'input_schema': inline_refs(t.parameters)} for t in req.tools]
            tools[-1] = {**tools[-1], 'cache_control': {'type': 'ephemeral'}}
            body['tools'] = tools
        if oc: body['output_config'] = oc
        body.update({k: v for k, v in self.cfg.options.items() if k in OPTION_KEYS})
        return body

    def chat(self, req: ChatRequest) -> ChatResponse:
        t0 = time.perf_counter()
        native = req.response_schema is not None and self.structured_native is not False
        url = f'{self.base_url}/v1/messages'
        try:
            data = self._post(url, self.build_body(req, native), req)
        except LLMError as e:
            if not (native and e.code == 'LLM_UNSUPPORTED_CAPABILITY'): raise
            native = False
            data = self._post(url, self.build_body(req, False), req)
        return self.parse(data, req, native, elapsed_ms(t0))

    def parse(self, data: dict, req: ChatRequest, native: bool, ms: int) -> ChatResponse:
        blocks = data.get('content')
        if not isinstance(blocks, list):
            raise LLMError('LLM_INVALID_OUTPUT', 'Anthropic returned no content blocks.', provider=self.provider_id)
        text = ''.join(b.get('text', '') for b in blocks if isinstance(b, dict) and b.get('type') == 'text')
        calls = [ToolCall(id=str(b.get('id')), name=str(b.get('name') or ''), arguments=b.get('input') if isinstance(b.get('input'), dict) else None,
                          raw_arguments=None if isinstance(b.get('input'), dict) else str(b.get('input'))[:2000])
                 for b in blocks if isinstance(b, dict) and b.get('type') == 'tool_use']
        raw = data.get('stop_reason')
        finish = FINISH.get(raw or '', 'unknown')
        structured = parse_json_text(text) if req.response_schema is not None else None
        return ChatResponse(text=text, tool_calls=calls, finish_reason=finish, usage=_usage(data.get('usage')), model=str(data.get('model') or self.model),
                            provider=self.provider_id, duration_ms=ms, structured=structured,
                            structured_mode=('native' if native else 'prompt') if req.response_schema is not None else None,
                            provider_state={'anthropic': {'content': blocks}}, raw_finish_reason=raw)

    def stream(self, req: ChatRequest):
        body = self.build_body(req, False); body['stream'] = True
        inp = out = cr = cw = None; finish = None
        for ev in self._sse(f'{self.base_url}/v1/messages', body, req):
            t = ev.get('type')
            if t == 'error':
                raise LLMError('LLM_PROVIDER_ERROR', f'Anthropic stream error: {(ev.get("error") or {}).get("type", "unknown")}', provider=self.provider_id)
            if t == 'message_start':
                u = (ev.get('message') or {}).get('usage') or {}
                inp, cr, cw = u.get('input_tokens'), u.get('cache_read_input_tokens'), u.get('cache_creation_input_tokens')
            elif t == 'content_block_delta' and (ev.get('delta') or {}).get('type') == 'text_delta':
                yield StreamEvent('text', text=ev['delta'].get('text', ''))
            elif t == 'message_delta':
                out = (ev.get('usage') or {}).get('output_tokens', out)
                finish = FINISH.get((ev.get('delta') or {}).get('stop_reason') or '', finish)
        yield StreamEvent('done', usage=_usage({'input_tokens': inp, 'output_tokens': out, 'cache_read_input_tokens': cr,
                                                'cache_creation_input_tokens': cw}), finish_reason=finish or 'unknown')

    def list_models(self) -> list[dict]:
        data = self._get(f'{self.base_url}/v1/models?limit=1000')
        out = []
        for m in data.get('data') or []:
            if isinstance(m, dict) and m.get('id'):
                row = {'id': str(m['id']), 'label': m.get('display_name')}
                if m.get('max_input_tokens'): row['context_window'] = int(m['max_input_tokens'])
                out.append(row)
        return out

    def model_metadata(self) -> dict:
        try:
            m = self._get(f'{self.base_url}/v1/models/{self.model}')
        except LLMError:
            return {}
        return {'source': 'Anthropic models API', 'context_window': m.get('max_input_tokens'), 'max_output_tokens': m.get('max_tokens')}


def _usage(u) -> Usage:
    if not isinstance(u, dict): return Usage()
    i, o = u.get('input_tokens'), u.get('output_tokens')
    cr, cw = u.get('cache_read_input_tokens'), u.get('cache_creation_input_tokens')
    total = None if i is None else int(i) + int(cr or 0) + int(cw or 0)     # normalise: input includes cache reads/writes
    return Usage(total, int(o) if o is not None else None, int(cr) if cr is not None else None, int(cw) if cw is not None else None)
