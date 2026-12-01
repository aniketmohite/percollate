"""Google Gemini API (generateContent, v1beta, API-key auth via header). Model turns are replayed with their original parts
(provider_state) so thought signatures required for multi-turn function calling are preserved."""
import json, time, uuid

from app.llm.base import HTTPAdapter, elapsed_ms, parse_json_text, prompt_mode_instruction
from app.llm.errors import LLMError
from app.llm.schema import restore_maps, to_gemini
from app.llm.types import ChatRequest, ChatResponse, StreamEvent, ToolCall, Usage

FILTERED = {'SAFETY', 'RECITATION', 'BLOCKLIST', 'PROHIBITED_CONTENT', 'SPII', 'IMAGE_SAFETY', 'LANGUAGE'}
OPTION_KEYS = ('temperature', 'topP', 'thinkingConfig')
GEN_PREFIX = 'gemini-gen-'


class GeminiAdapter(HTTPAdapter):
    protocol = 'gemini'
    structured_native: bool | None = None

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.model = self.model[7:] if self.model.startswith('models/') else self.model
        self._maps: dict[str, list] = {}

    def _headers(self) -> dict:
        return {'x-goog-api-key': self.cfg.api_key or ''}

    def _url(self, method: str) -> str:
        return f'{self.base_url}/v1beta/models/{self.model}:{method}'

    def _contents(self, req: ChatRequest) -> list[dict]:
        out: list[dict] = []
        for m in req.messages:
            if m.role == 'user':
                role, parts = 'user', [{'text': m.text or ' '}]
            elif m.role == 'assistant':
                role = 'model'
                st = (m.provider_state or {}).get('gemini')
                if st and isinstance(st.get('parts'), list):
                    parts = st['parts']
                else:
                    parts = ([{'text': m.text}] if m.text else []) + [
                        {'functionCall': {'name': c.name, 'args': c.arguments if isinstance(c.arguments, dict) else {},
                                          **({} if c.id.startswith(GEN_PREFIX) else {'id': c.id})}} for c in m.tool_calls]
                    parts = parts or [{'text': ' '}]
            else:
                role = 'user'
                parts = []
                for r in m.tool_results:
                    try: payload = json.loads(r.content)
                    except ValueError: payload = r.content
                    fr = {'name': r.name, 'response': {'error' if r.is_error else 'result': payload}}
                    if not r.call_id.startswith(GEN_PREFIX): fr['id'] = r.call_id
                    parts.append({'functionResponse': fr})
                if m.text: parts.append({'text': m.text})
            if out and out[-1]['role'] == role: out[-1]['parts'] = out[-1]['parts'] + parts
            else: out.append({'role': role, 'parts': parts})
        return out

    def build_body(self, req: ChatRequest, native_structured: bool) -> dict:
        system = req.system
        gen: dict = {'maxOutputTokens': req.max_output_tokens or self.cfg.max_output_tokens}
        if req.response_schema is not None:
            if native_structured:
                gen['responseMimeType'] = 'application/json'; gen['responseSchema'] = to_gemini(req.response_schema)[0]
            else:
                system = f'{system}\n\n{prompt_mode_instruction(req.response_schema)}'.strip()
        body: dict = {'contents': self._contents(req), 'generationConfig': gen}
        if system: body['systemInstruction'] = {'parts': [{'text': system}]}
        if req.tools:
            decls = []
            for t in req.tools:
                sch, maps = to_gemini(t.parameters)
                self._maps[t.name] = maps
                decls.append({'name': t.name, 'description': t.description, 'parameters': sch})
            body['tools'] = [{'functionDeclarations': decls}]
            body['toolConfig'] = {'functionCallingConfig': {'mode': 'AUTO'}}
        gen.update({k: v for k, v in self.cfg.options.items() if k in OPTION_KEYS})
        return body

    def chat(self, req: ChatRequest) -> ChatResponse:
        t0 = time.perf_counter()
        native = req.response_schema is not None and self.structured_native is not False
        try:
            data = self._post(self._url('generateContent'), self.build_body(req, native), req)
        except LLMError as e:
            if not (native and e.code == 'LLM_UNSUPPORTED_CAPABILITY'): raise
            native = False
            data = self._post(self._url('generateContent'), self.build_body(req, False), req)
        return self.parse(data, req, native, elapsed_ms(t0))

    def parse(self, data: dict, req: ChatRequest, native: bool, ms: int) -> ChatResponse:
        cands = data.get('candidates')
        usage = _usage(data.get('usageMetadata'))
        if not cands:
            block = (data.get('promptFeedback') or {}).get('blockReason')
            if block:
                return ChatResponse('', [], 'content_filter', usage, self.model, self.provider_id, ms, raw_finish_reason=str(block))
            raise LLMError('LLM_INVALID_OUTPUT', 'Gemini returned no candidates.', provider=self.provider_id)
        c = cands[0] if isinstance(cands[0], dict) else {}
        raw = c.get('finishReason')
        if raw == 'MALFORMED_FUNCTION_CALL':
            raise LLMError('LLM_INVALID_OUTPUT', 'Gemini produced a malformed function call.', provider=self.provider_id)
        parts = (c.get('content') or {}).get('parts') or []
        text = ''.join(p.get('text', '') for p in parts if isinstance(p, dict) and 'text' in p and not p.get('thought'))
        calls = []
        for i, p in enumerate(parts):
            fc = p.get('functionCall') if isinstance(p, dict) else None
            if not fc: continue
            name = str(fc.get('name') or '')
            args = fc.get('args') if isinstance(fc.get('args'), dict) else ({} if fc.get('args') is None else None)
            calls.append(ToolCall(id=str(fc.get('id') or f'{GEN_PREFIX}{i}-{uuid.uuid4().hex[:8]}'), name=name,
                                  arguments=restore_maps(args, self._maps.get(name, [])), raw_arguments=None if args is not None else str(fc.get('args'))[:2000]))
        if raw in FILTERED: finish = 'content_filter'
        elif raw == 'MAX_TOKENS': finish = 'length'
        elif calls: finish = 'tool_calls'
        elif raw == 'STOP': finish = 'stop'
        else: finish = 'unknown'
        structured = parse_json_text(text) if req.response_schema is not None else None
        return ChatResponse(text=text, tool_calls=calls, finish_reason=finish, usage=usage, model=str(data.get('modelVersion') or self.model),
                            provider=self.provider_id, duration_ms=ms, structured=structured,
                            structured_mode=('native' if native else 'prompt') if req.response_schema is not None else None,
                            provider_state={'gemini': {'parts': parts}}, raw_finish_reason=raw)

    def stream(self, req: ChatRequest):
        usage = None; finish = None
        for ev in self._sse(self._url('streamGenerateContent') + '?alt=sse', self.build_body(req, False), req):
            if ev.get('usageMetadata'): usage = _usage(ev['usageMetadata'])
            for c in ev.get('candidates') or []:
                for p in (c.get('content') or {}).get('parts') or []:
                    if isinstance(p, dict) and p.get('text') and not p.get('thought'): yield StreamEvent('text', text=p['text'])
                if c.get('finishReason'): finish = 'stop' if c['finishReason'] == 'STOP' else ('length' if c['finishReason'] == 'MAX_TOKENS' else 'unknown')
        yield StreamEvent('done', usage=usage or Usage(), finish_reason=finish or 'unknown')

    def list_models(self) -> list[dict]:
        data = self._get(f'{self.base_url}/v1beta/models?pageSize=1000')
        out = []
        for m in data.get('models') or []:
            if not isinstance(m, dict) or 'generateContent' not in (m.get('supportedGenerationMethods') or []): continue
            out.append({'id': str(m.get('name', '')).removeprefix('models/'), 'label': m.get('displayName'),
                        'context_window': m.get('inputTokenLimit'), 'max_output_tokens': m.get('outputTokenLimit')})
        return out

    def model_metadata(self) -> dict:
        try:
            m = self._get(f'{self.base_url}/v1beta/models/{self.model}')
        except LLMError:
            return {}
        return {'source': 'Gemini models API', 'context_window': m.get('inputTokenLimit'), 'max_output_tokens': m.get('outputTokenLimit')}


def _usage(u) -> Usage:
    if not isinstance(u, dict): return Usage()
    p, c, th, cached = u.get('promptTokenCount'), u.get('candidatesTokenCount'), u.get('thoughtsTokenCount'), u.get('cachedContentTokenCount')
    out = None if c is None and th is None else int(c or 0) + int(th or 0)
    return Usage(int(p) if p is not None else None, out, int(cached) if cached is not None else None, None, int(th) if th is not None else None)
