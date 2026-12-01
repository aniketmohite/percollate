"""Shared provider-adapter CONTRACT tests on recorded wire responses (httpx.MockTransport). Every adapter / profile must pass the
same checks. These verify request/response translation, error normalisation, streaming, cancellation and secret handling.
They are NOT evidence that any real provider or model behaves this way - see test_agent_live.py for real verification."""
import json, threading

import httpx
import pytest

from app.agent import tools as T
from app.llm import ChatRequest, LLMError, Message, ProviderConfig, ToolCall, ToolResult, build_provider, call_with_retry
from app.llm.capabilities import detect
from app.llm.pricing import estimate, price_for
from tests.llm_wire import KEY, Wire, encode, protocol_of, resolver, sse, tool_results

PROFILES = ['openai', 'anthropic', 'gemini', 'deepseek', 'openrouter', 'groq', 'openai_compatible', 'ollama', 'lmstudio']
PROTOCOLS = ['openai', 'anthropic', 'gemini']
REP = {'openai': 'openai', 'anthropic': 'anthropic', 'gemini': 'gemini'}       # representative profile per protocol


def mk(provider, wire, key=KEY, model='test-model', **kw):
    base = 'https://llm.example.com/v1' if provider == 'openai_compatible' else None
    cfg = ProviderConfig(provider=provider, model=model, api_key=key, base_url=kw.pop('base_url', base), trusted_endpoint=kw.pop('trusted', True), **kw)
    return build_provider(cfg, transport=wire.transport(), resolver=resolver)


def conversation():
    return [Message('user', 'What is the equity IRR?'),
            Message('assistant', 'Checking.', tool_calls=[ToolCall('c1', 'inspect_cell', {'cell': 'equity_irr'}),
                                                         ToolCall('c2', 'run_financial_scenario', {'inputs': {'tariff': {'value': 2.5}}, 'outputs': ['equity_irr']})]),
            Message('tool', 'Answer now.', tool_results=[ToolResult('c1', 'inspect_cell', json.dumps({'tool_result': {'fresh_value': 0.21}})),
                                                         ToolResult('c2', 'run_financial_scenario', json.dumps({'tool_result': {'code': 'X', 'message': 'bad'}}), True)])]


# ------------------------------------------------------------------ request translation
@pytest.mark.parametrize('provider', PROFILES)
def test_message_tool_schema_and_auth_conversion(provider):
    proto = protocol_of(provider); w = Wire([encode(proto, text='ok')])
    p = mk(provider, w)
    r = p.chat(ChatRequest('SYSTEM PROMPT', conversation(), tools=T.tool_specs(), max_output_tokens=777))
    assert r.text == 'ok' and r.finish_reason == 'stop'
    req = w.requests[0]; b = req['body']; raw = json.dumps(b)
    assert KEY not in raw and KEY not in req['url']                                     # secret only in the auth header
    assert '$ref' not in raw and '$defs' not in raw                                     # schemas inlined for every protocol
    assert req['host'].split(':')[0] in ('api.openai.com', 'api.anthropic.com', 'generativelanguage.googleapis.com', 'api.deepseek.com',
                                         'openrouter.ai', 'api.groq.com', 'llm.example.com', 'localhost')
    if proto == 'openai':
        assert req['path'].endswith('/chat/completions')
        if p.profile.local and not KEY: assert 'authorization' not in req['headers']
        else: assert req['headers']['authorization'] == f'Bearer {KEY}'
        assert [m['role'] for m in b['messages']] == ['system', 'user', 'assistant', 'tool', 'tool', 'user']
        assert b['messages'][2]['tool_calls'][1]['function']['name'] == 'run_financial_scenario'
        assert json.loads(b['messages'][2]['tool_calls'][1]['function']['arguments'])['inputs']['tariff']['value'] == 2.5
        assert b['messages'][3]['tool_call_id'] == 'c1' and b[p.profile.max_tokens_field] == 777
        assert len(b['tools']) == len(T.TOOLS) and b['tools'][0]['type'] == 'function' and b['tool_choice'] == 'auto'
        assert ('max_completion_tokens' in b) == (provider == 'openai')
    elif proto == 'anthropic':
        assert req['path'] == '/v1/messages' and req['headers']['x-api-key'] == KEY and req['headers']['anthropic-version']
        assert b['system'][0]['text'] == 'SYSTEM PROMPT' and b['max_tokens'] == 777
        assert [m['role'] for m in b['messages']] == ['user', 'assistant', 'user']
        tr = [x for x in b['messages'][2]['content'] if x['type'] == 'tool_result']
        assert [x['tool_use_id'] for x in tr] == ['c1', 'c2'] and tr[1]['is_error'] is True
        assert b['messages'][2]['content'][-1] == {'type': 'text', 'text': 'Answer now.'}
        assert len(b['tools']) == len(T.TOOLS) and 'input_schema' in b['tools'][0] and b['tools'][-1]['cache_control']
    else:
        assert req['path'] == '/v1beta/models/test-model:generateContent' and req['headers']['x-goog-api-key'] == KEY
        assert b['systemInstruction']['parts'][0]['text'] == 'SYSTEM PROMPT' and b['generationConfig']['maxOutputTokens'] == 777
        assert [c['role'] for c in b['contents']] == ['user', 'model', 'user']
        frs = [x['functionResponse'] for x in b['contents'][2]['parts'] if 'functionResponse' in x]
        assert [f['id'] for f in frs] == ['c1', 'c2'] and 'error' in frs[1]['response'] and frs[0]['response']['result'] == {'tool_result': {'fresh_value': 0.21}}
        decls = {d['name']: d for d in b['tools'][0]['functionDeclarations']}
        def keys(n, acc):                                                               # schema keywords only (not property names)
            if isinstance(n, dict):
                for k, v in n.items():
                    if k != 'properties': acc.add(k)
                    keys(v, acc) if k != 'properties' else [keys(x, acc) for x in v.values()]
            elif isinstance(n, list): [keys(x, acc) for x in n]
            return acc
        used = keys([d['parameters'] for d in decls.values()], set())
        assert len(decls) == len(T.TOOLS) and used <= {'type', 'description', 'properties', 'required', 'items', 'enum', 'nullable', 'minimum', 'maximum',
                                              'minLength', 'maxLength', 'minItems', 'maxItems', 'anyOf', 'format', 'pattern'}, used
        assert decls['run_financial_scenario']['parameters']['properties']['inputs']['type'] == 'array'   # map expressed as key/value list
    if proto != 'openai' or not p.profile.local:
        assert req['sni'] == req['host'].split(':')[0] or req['host'].startswith('localhost')        # pinned IP keeps TLS host name


@pytest.mark.parametrize('proto', PROTOCOLS)
def test_multiple_tool_calls_parsed_and_gemini_maps_restored(proto):
    calls = [('id1', 'inspect_cell', {'cell': 'Summary!C5'}),
             ('id2', 'run_financial_scenario', {'inputs': [{'key': 'tariff', 'value': {'value': 2.5}}] if proto == 'gemini' else {'tariff': {'value': 2.5}},
                                                'outputs': ['equity_irr']})]
    w = Wire([encode(proto, calls=calls)])
    p = mk(REP[proto], w)
    r = p.chat(ChatRequest('s', [Message('user', 'q')], tools=T.tool_specs()))
    assert r.finish_reason == 'tool_calls' and [c.name for c in r.tool_calls] == ['inspect_cell', 'run_financial_scenario']
    assert [c.id for c in r.tool_calls] == ['id1', 'id2']
    assert r.tool_calls[1].arguments['inputs'] == {'tariff': {'value': 2.5}}          # application contract form on every protocol
    if proto in ('anthropic', 'gemini'):
        assert r.provider_state and proto in r.provider_state                          # replay data kept for the same provider only
    # a later turn replays the assistant message; Gemini keeps the thought signature, OpenAI sends no foreign state
    w.responses.append(encode(proto, text='done'))
    p.chat(ChatRequest('s', [Message('user', 'q'), r.as_message(), Message('tool', tool_results=[ToolResult('id1', 'inspect_cell', '{"tool_result": {}}')])]))
    raw = json.dumps(w.requests[1]['body'])
    assert ('thoughtSignature' in raw) == (proto == 'gemini') and 'provider_state' not in raw


def test_gemini_calls_without_ids_get_stable_generated_ids():
    w = Wire([encode('gemini', calls=[('x', 'inspect_cell', {'cell': 'A!B1'})], with_ids=False), encode('gemini', text='ok')])
    p = mk('gemini', w)
    r = p.chat(ChatRequest('s', [Message('user', 'q')], tools=T.tool_specs()))
    cid = r.tool_calls[0].id
    assert cid.startswith('gemini-gen-')
    p.chat(ChatRequest('s', [Message('user', 'q'), r.as_message(), Message('tool', tool_results=[ToolResult(cid, 'inspect_cell', '{"tool_result": 1}')])]))
    fr = [x for x in w.requests[1]['body']['contents'][-1]['parts'] if 'functionResponse' in x][0]['functionResponse']
    assert 'id' not in fr and fr['name'] == 'inspect_cell'                              # matched by name, no invented id sent


@pytest.mark.parametrize('proto', PROTOCOLS)
def test_malformed_tool_arguments_are_kept_raw_not_executed(proto):
    bad = '{"cell": ' if proto == 'openai' else 'not-an-object'
    w = Wire([encode(proto, calls=[('b1', 'inspect_cell', bad)])])
    r = mk(REP[proto], w).chat(ChatRequest('s', [Message('user', 'q')], tools=T.tool_specs()))
    assert r.tool_calls[0].arguments is None and r.tool_calls[0].raw_arguments


# ------------------------------------------------------------------ structured output
SCHEMA = {'type': 'object', 'properties': {'answer': {'type': 'integer'}}, 'required': ['answer'], 'additionalProperties': False}


@pytest.mark.parametrize('proto', PROTOCOLS)
def test_structured_output_native_then_validated_prompt_fallback(proto):
    w = Wire([encode(proto, structured={'answer': 5})])
    p = mk(REP[proto], w)
    r = p.chat(ChatRequest('s', [Message('user', '2+3?')], response_schema=SCHEMA))
    assert r.structured == {'answer': 5} and r.structured_mode == 'native'
    b = w.requests[0]['body']
    assert {'openai': 'response_format', 'anthropic': 'output_config', 'gemini': 'generationConfig'}[proto] in b
    # endpoint rejects schema mode -> one retry in prompt mode (the application still validates the JSON strictly)
    reject = httpx.Response(400, json={'error': {'message': 'response_format json_schema is not supported', 'type': 'invalid_request_error'}})
    w2 = Wire([reject, encode(proto, text='```json\n{"answer": 5}\n```')])
    r2 = mk(REP[proto], w2).chat(ChatRequest('s', [Message('user', '2+3?')], response_schema=SCHEMA))
    assert r2.structured == {'answer': 5} and r2.structured_mode == 'prompt' and len(w2.requests) == 2
    second = json.dumps(w2.requests[1]['body'])
    assert 'JSON Schema' in second and 'response_format' not in w2.requests[1]['body'] and 'responseSchema' not in second


# ------------------------------------------------------------------ usage and cost
@pytest.mark.parametrize('proto', PROTOCOLS)
def test_usage_normalised_and_missing_usage_stays_unknown(proto):
    w = Wire([encode(proto, text='a', usage=(1000, 50, 400)), encode(proto, text='b', usage=None)])
    p = mk(REP[proto], w)
    u = p.chat(ChatRequest('s', [Message('user', 'q')])).usage
    assert (u.input_tokens, u.output_tokens, u.cached_input_tokens) == (1000, 50, 400)       # input includes cached tokens everywhere
    u2 = p.chat(ChatRequest('s', [Message('user', 'q')])).usage
    assert u2.input_tokens is None and u2.output_tokens is None and not u2.complete
    assert estimate(u2, price_for('anthropic', 'claude-opus-5-5')) is None                  # unknown usage -> unknown cost
    assert price_for('openai', 'some-model') is None and estimate(u, None) is None          # no built-in guess for unpriced models
    cost = estimate(u, price_for('anthropic', 'claude-opus-5-5'))
    assert cost == pytest.approx((600 * 4 + 400 * 0.4 + 50 * 20) / 1e6)
    assert price_for('ollama', 'llama').input_per_mtok == 0.0


# ------------------------------------------------------------------ errors
ERRORS = [
    (401, {'error': {'message': f'Incorrect API key provided: {KEY}', 'code': 'invalid_api_key'}}, 'LLM_AUTH_FAILED'),
    (400, {'error': {'code': 400, 'message': 'API key not valid. Please pass a valid API key.', 'status': 'INVALID_ARGUMENT',
                     'details': [{'reason': 'API_KEY_INVALID'}]}}, 'LLM_AUTH_FAILED'),
    (403, {'error': {'message': 'permission denied'}}, 'LLM_AUTH_FAILED'),
    (401, {'error': {'message': 'You have insufficient permissions for this operation. Missing scopes: model.request.', 'code': 'missing_scope'}}, 'LLM_AUTH_FAILED'),
    (404, {'error': {'message': 'The model `nope` does not exist', 'code': 'model_not_found'}}, 'LLM_MODEL_UNAVAILABLE'),
    (429, {'error': {'message': 'Rate limit reached'}}, 'LLM_RATE_LIMITED'),
    (429, {'error': {'message': 'You exceeded your current quota, check your billing', 'code': 'insufficient_quota'}}, 'LLM_QUOTA_EXCEEDED'),
    (400, {'error': {'message': "This model's maximum context length is 8192 tokens", 'code': 'context_length_exceeded'}}, 'LLM_CONTEXT_LIMIT'),
    (400, {'type': 'error', 'error': {'type': 'invalid_request_error', 'message': 'prompt is too long: 250000 tokens > 200000 maximum'}}, 'LLM_CONTEXT_LIMIT'),
    (400, {'error': {'message': 'registry.ollama.ai/library/x does not support tools'}}, 'LLM_UNSUPPORTED_CAPABILITY'),
    (400, {'error': {'message': 'something else is wrong'}}, 'LLM_REQUEST_REJECTED'),
    (500, {'error': {'message': 'internal'}}, 'LLM_PROVIDER_ERROR'),
    (503, {'error': {'message': 'unavailable'}}, 'LLM_PROVIDER_ERROR'),
    (529, {'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'Overloaded'}}, 'LLM_PROVIDER_ERROR'),
    (504, {'error': {'message': 'gateway timeout'}}, 'LLM_TIMEOUT'),
]


@pytest.mark.parametrize('proto', PROTOCOLS)
@pytest.mark.parametrize('status,body,code', ERRORS)
def test_error_normalisation(proto, status, body, code):
    w = Wire([httpx.Response(status, json=body, headers={'retry-after': '3'})])
    with pytest.raises(LLMError) as e:
        mk(REP[proto], w).chat(ChatRequest('s', [Message('user', 'q')]))
    assert e.value.code == code and KEY not in e.value.message and KEY[:8] not in e.value.message
    if 'missing_scope' in json.dumps(body): assert 'Missing scopes: model.request' in e.value.message and 'restricted key' in e.value.message
    assert e.value.retryable == (code in ('LLM_RATE_LIMITED', 'LLM_PROVIDER_ERROR', 'LLM_TIMEOUT'))
    if code == 'LLM_RATE_LIMITED': assert e.value.retry_after == 3.0


@pytest.mark.parametrize('provider,exc,code', [
    ('openai', httpx.ReadTimeout('slow'), 'LLM_TIMEOUT'), ('anthropic', httpx.ConnectError('refused'), 'LLM_CONNECTION_FAILED'),
    ('gemini', httpx.ConnectError('dns'), 'LLM_CONNECTION_FAILED'), ('ollama', httpx.ConnectError('refused'), 'LLM_LOCAL_UNAVAILABLE'),
    ('lmstudio', httpx.ConnectError('refused'), 'LLM_LOCAL_UNAVAILABLE')])
def test_timeouts_and_connection_failures(provider, exc, code):
    with pytest.raises(LLMError) as e:
        mk(provider, Wire([exc]), key=None if provider in ('ollama', 'lmstudio') else KEY).chat(ChatRequest('s', [Message('user', 'q')]))
    assert e.value.code == code


@pytest.mark.parametrize('proto', PROTOCOLS)
def test_malformed_and_redirect_responses(proto):
    for resp in (httpx.Response(200, content=b'<html>not json</html>'), httpx.Response(200, json={'unexpected': True}),
                 httpx.Response(302, headers={'location': 'http://169.254.169.254/latest/meta-data'})):
        w = Wire([resp])
        with pytest.raises(LLMError) as e:
            mk(REP[proto], w).chat(ChatRequest('s', [Message('user', 'q')]))
        assert e.value.code in ('LLM_INVALID_OUTPUT', 'LLM_CONNECTION_FAILED') and len(w.requests) == 1   # redirect never followed


@pytest.mark.parametrize('provider', ['openai', 'anthropic', 'gemini', 'deepseek', 'openrouter', 'groq'])
def test_missing_credentials_detected_before_any_request(provider):
    w = Wire([])
    with pytest.raises(LLMError) as e:
        mk(provider, w, key=None)
    assert e.value.code == 'LLM_MISSING_CREDENTIALS' and w.requests == []


def test_invalid_model_identifiers_rejected_locally():
    for provider, model in (('openai', ''), ('gemini', '../../v1/files'), ('anthropic', 'claude x'), ('gemini', 'm?key=1'), ('openai', 'a' * 300)):
        with pytest.raises(LLMError) as e:
            mk(provider, Wire([]), model=model)
        assert e.value.code == 'LLM_MODEL_UNAVAILABLE'
    assert mk('openrouter', Wire([]), model='vendor/model-name:free').model == 'vendor/model-name:free'      # OpenRouter ids contain "/"


def test_bad_api_key_characters_rejected():
    with pytest.raises(LLMError) as e:
        mk('openai', Wire([]), key='abc\r\nX-Injected: 1')
    assert e.value.code == 'LLM_AUTH_FAILED'


def test_retry_on_rate_limit_then_success_and_no_provider_switch():
    w = Wire([httpx.Response(429, json={'error': {'message': 'slow down'}}, headers={'retry-after': '0'}), encode('openai', text='fine')])
    r = call_with_retry(mk('openai', w), ChatRequest('s', [Message('user', 'q')]))
    assert r.text == 'fine' and len(w.requests) == 2 and {x['host'] for x in w.requests} == {'api.openai.com'}


# ------------------------------------------------------------------ streaming and cancellation
@pytest.mark.parametrize('proto', PROTOCOLS)
def test_streaming_text_and_usage(proto):
    w = Wire([sse(proto, ['Hel', 'lo'])])
    evs = list(mk(REP[proto], w).stream(ChatRequest('s', [Message('user', 'q')])))
    assert ''.join(e.text for e in evs if e.type == 'text') == 'Hello'
    done = evs[-1]
    assert done.type == 'done' and done.usage.output_tokens == 2 and done.finish_reason == 'stop'
    assert w.requests[0]['body'].get('stream') is True or 'alt=sse' in w.requests[0]['url']


@pytest.mark.parametrize('proto', PROTOCOLS)
def test_cancellation_before_request_and_mid_stream(proto):
    ev = threading.Event(); ev.set()
    w = Wire([encode(proto, text='x')])
    with pytest.raises(LLMError) as e:
        mk(REP[proto], w).chat(ChatRequest('s', [Message('user', 'q')], cancel=ev))
    assert e.value.code == 'LLM_CANCELLED' and w.requests == []
    ev2 = threading.Event(); w2 = Wire([sse(proto, ['a', 'b', 'c', 'd'])]); got = []
    with pytest.raises(LLMError) as e2:
        for x in mk(REP[proto], w2).stream(ChatRequest('s', [Message('user', 'q')], cancel=ev2)):
            got.append(x); ev2.set()
    assert e2.value.code == 'LLM_CANCELLED' and len(got) == 1


# ------------------------------------------------------------------ discovery and capability detection
def test_model_listing_per_protocol():
    w = Wire([httpx.Response(200, json={'data': [{'id': 'm1'}, {'id': 'm2', 'context_length': 128000, 'supported_parameters': ['tools']}]})])
    assert [m['id'] for m in mk('openrouter', w).list_models()] == ['m1', 'm2'] and w.requests[0]['path'] == '/api/v1/models'
    w = Wire([httpx.Response(200, json={'data': [{'id': 'claude-x', 'display_name': 'Claude X'}]})])
    assert mk('anthropic', w).list_models()[0]['id'] == 'claude-x'
    w = Wire([httpx.Response(200, json={'models': [{'name': 'models/gem-a', 'supportedGenerationMethods': ['generateContent'], 'inputTokenLimit': 1000},
                                                    {'name': 'models/embed', 'supportedGenerationMethods': ['embedContent']}]})])
    ms = mk('gemini', w).list_models()
    assert ms == [{'id': 'gem-a', 'label': None, 'context_window': 1000, 'max_output_tokens': None}]


def _probe_wire(proto, tools_ok=True, structured_ok=True):
    def answer(req):
        if req['method'] == 'GET': return httpx.Response(404, json={'error': {'message': 'no metadata'}})
        b = req['body']; raw = json.dumps(b)
        if b.get('stream') or 'alt=sse' in req['url']: return sse(proto, ['o', 'k'])
        if 'probe_echo' in raw and ('"tools"' in raw or 'functionDeclarations' in raw):
            return encode(proto, calls=[('p1', 'probe_echo', {'value': 7})]) if tools_ok else encode(proto, text='I cannot call tools.')
        if 'answer' in raw and ('response_format' in raw or 'output_config' in raw or 'responseSchema' in raw):
            return encode(proto, structured={'answer': 5}) if structured_ok else httpx.Response(400, json={'error': {'message': 'response_format not supported'}})
        if 'JSON Schema' in raw: return encode(proto, text='{"answer": 5}')
        return encode(proto, text='ready')
    return Wire([answer] * 10)


@pytest.mark.parametrize('proto', PROTOCOLS)
def test_capability_probes(proto):
    caps, rep = detect(mk(REP[proto], _probe_wire(proto)))
    assert caps.text.supported and caps.tools.supported and caps.structured_output.supported and caps.streaming.supported
    assert caps.usage_reporting.supported and {caps.tools.source, caps.structured_output.source} == {'probe'} and caps.agent_ready()[0] is True
    assert rep['probe_usage']['input_tokens'] > 0
    caps2, _ = detect(mk(REP[proto], _probe_wire(proto, tools_ok=False, structured_ok=False)))
    assert caps2.tools.supported is False and 'text instead' in caps2.tools.detail and caps2.agent_ready()[0] is False
    assert caps2.structured_output.supported is False and 'JSON-in-text works' in caps2.structured_output.detail


def test_capabilities_from_documented_model_metadata():
    w = Wire([httpx.Response(200, json={'data': [{'id': 'vendor/m', 'context_length': 32000, 'supported_parameters': ['temperature']}]})])
    caps, _ = detect(mk('openrouter', w, model='vendor/m'), probes=False)
    assert caps.tools.supported is False and caps.tools.source == 'model_metadata' and caps.context_window == 32000
    w = Wire([httpx.Response(200, json={'capabilities': ['completion', 'tools'], 'model_info': {'llama.context_length': 8192}})])
    caps, _ = detect(mk('ollama', w, key=None, model='llama3.1:8b'), probes=False)
    assert caps.tools.supported is True and caps.context_window == 8192 and w.requests[0]['path'] == '/api/show'
    w = Wire([httpx.Response(200, json={'inputTokenLimit': 1048576, 'outputTokenLimit': 65536})])
    caps, _ = detect(mk('gemini', w), probes=False)
    assert caps.context_window == 1048576 and caps.tools.supported is None             # not declared -> unknown, not assumed


def test_openai_protocol_requests_stream_usage_and_falls_back_when_rejected():
    w = Wire([sse('openai', ['o', 'k'])])
    p = mk('openai', w)
    evs = list(p.stream(ChatRequest('s', [Message('user', 'q')])))
    assert w.requests[0]['body']['stream_options'] == {'include_usage': True} and evs[-1].usage.output_tokens == 2
    reject = httpx.Response(400, json={'error': {'message': "Unrecognized request argument supplied: stream_options"}})
    w2 = Wire([reject, sse('openai', ['o', 'k'])])
    p2 = mk('openai_compatible', w2)
    evs = list(p2.stream(ChatRequest('s', [Message('user', 'q')])))
    assert ''.join(e.text for e in evs if e.type == 'text') == 'ok' and 'stream_options' not in w2.requests[1]['body']
    assert p2.stream_usage_supported is False
    list(p2.stream(ChatRequest('s', [Message('user', 'q')]))) if w2.responses.append(sse('openai', ['x'])) is None else None
    assert 'stream_options' not in w2.requests[2]['body']                      # learned: not sent again to this endpoint


def test_probe_keeps_reported_usage_and_flags_calls_without_usage():
    def answer(req):
        if req['method'] == 'GET': return httpx.Response(404, json={'error': {'message': 'none'}})
        b = req['body']; raw = json.dumps(b)
        if b.get('stream'):                                                      # stream without usage
            return httpx.Response(200, content=b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
        if 'probe_echo' in raw and '"tools"' in raw: return encode('openai', calls=[('p', 'probe_echo', {'value': 7})], usage=(100, 10, 0))
        if 'response_format' in raw: return encode('openai', structured={'answer': 5}, usage=(100, 10, 0))
        return encode('openai', text='ready', usage=(100, 10, 0))
    caps, rep = detect(mk('openai', Wire([answer] * 10)))
    assert rep['probe_usage']['input_tokens'] == 300 and rep['probe_calls_without_usage'] == 1
    assert rep['probe_cost_usd'] is None and rep['probe_cost_known_part_usd'] is None    # no price configured for this test model
