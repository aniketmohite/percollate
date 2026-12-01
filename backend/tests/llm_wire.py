"""Recorded-response wire simulation for adapter contract tests (no network, no real model).

`Wire` is an httpx.MockTransport handler: it records every request the adapter actually sends (URL, headers, JSON body, SNI) and
answers with queued responses written in each provider's documented wire format. `encode()` produces those responses from a
provider-neutral description; `tool_results()` decodes the tool results an adapter submitted, per protocol.
"""
import json

import httpx

REMOTE_IP = '93.184.215.14'
KEY = 'test-key-ABCDEFGH12345678'


def resolver(host, port):
    return ['127.0.0.1'] if host in ('localhost', '127.0.0.1') else [REMOTE_IP]


class Wire:
    def __init__(self, responses=()):
        self.responses, self.requests = list(responses), []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = None
        if request.content:
            try: body = json.loads(request.content)
            except ValueError: body = request.content.decode(errors='replace')
        rec = {'method': request.method, 'url': str(request.url), 'path': request.url.path, 'host': request.headers.get('host'),
               'headers': {k.lower(): v for k, v in request.headers.items()}, 'body': body, 'sni': request.extensions.get('sni_hostname')}
        self.requests.append(rec)
        if not self.responses: return httpx.Response(500, json={'error': {'message': 'wire script exhausted'}})
        item = self.responses.pop(0)
        if callable(item): item = item(rec)
        if isinstance(item, Exception): raise item
        return item

    def transport(self):
        return httpx.MockTransport(self)


def protocol_of(provider: str) -> str:
    from app.llm.profiles import get_profile
    return get_profile(provider).protocol


def encode(protocol: str, text: str = '', calls=(), finish: str | None = None, usage=(120, 30, 0), with_ids: bool = True,
           structured=None) -> httpx.Response:
    """calls: [(id, name, args_dict_or_raw_string)]. usage: (total input, output, cached) or None for 'not reported'."""
    if structured is not None: text = json.dumps(structured)
    if protocol == 'openai':
        msg = {'role': 'assistant', 'content': text or None}
        if calls:
            msg['tool_calls'] = [{'id': i, 'type': 'function', 'function': {'name': n, 'arguments': a if isinstance(a, str) else json.dumps(a)}}
                                 for i, n, a in calls]
        d = {'id': 'chatcmpl-1', 'object': 'chat.completion', 'model': 'm', 'choices': [{'index': 0, 'message': msg,
             'finish_reason': finish or ('tool_calls' if calls else 'stop')}]}
        if usage: d['usage'] = {'prompt_tokens': usage[0], 'completion_tokens': usage[1], 'prompt_tokens_details': {'cached_tokens': usage[2]}}
        return httpx.Response(200, json=d)
    if protocol == 'anthropic':
        blocks = ([{'type': 'text', 'text': text}] if text else []) + [
            {'type': 'tool_use', 'id': i, 'name': n, 'input': a} for i, n, a in calls]
        d = {'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': 'm', 'content': blocks,
             'stop_reason': finish or ('tool_use' if calls else 'end_turn')}
        if usage: d['usage'] = {'input_tokens': usage[0] - usage[2], 'output_tokens': usage[1], 'cache_read_input_tokens': usage[2],
                                'cache_creation_input_tokens': 0}
        return httpx.Response(200, json=d)
    if protocol == 'gemini':
        parts = ([{'text': text}] if text else []) + [
            {'functionCall': {'name': n, 'args': a, **({'id': i} if with_ids else {})}, 'thoughtSignature': 'c2lnbmF0dXJl'} for i, n, a in calls]
        d = {'candidates': [{'content': {'role': 'model', 'parts': parts}, 'finishReason': finish or 'STOP'}], 'modelVersion': 'm'}
        if usage: d['usageMetadata'] = {'promptTokenCount': usage[0], 'candidatesTokenCount': usage[1], 'cachedContentTokenCount': usage[2]}
        return httpx.Response(200, json=d)
    raise ValueError(protocol)


def sse(protocol: str, chunks: list[str]) -> httpx.Response:
    lines = []
    if protocol == 'openai':
        lines = [f'data: {json.dumps({"choices": [{"delta": {"content": c}, "finish_reason": None}]})}' for c in chunks]
        lines += [f'data: {json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}})}', 'data: [DONE]']
    elif protocol == 'anthropic':
        lines = ['event: message_start', f'data: {json.dumps({"type": "message_start", "message": {"usage": {"input_tokens": 5}}})}']
        for c in chunks:
            lines += ['event: content_block_delta', f'data: {json.dumps({"type": "content_block_delta", "delta": {"type": "text_delta", "text": c}})}']
        lines += ['event: message_delta', f'data: {json.dumps({"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 2}})}']
    elif protocol == 'gemini':
        lines = [f'data: {json.dumps({"candidates": [{"content": {"parts": [{"text": c}]}}]})}' for c in chunks]
        lines.append(f'data: {json.dumps({"candidates": [{"content": {"parts": []}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2}})}')
    return httpx.Response(200, content=('\n\n'.join(lines) + '\n\n').encode(), headers={'content-type': 'text/event-stream'})


def tool_results(protocol: str, body: dict) -> list[tuple[dict, bool]]:
    """Decode the tool results an adapter submitted in its latest request: [(parsed {'tool_result': ...}, is_error)]."""
    out = []
    if protocol == 'openai':
        msgs = body['messages']
        i = max(k for k, m in enumerate(msgs) if m['role'] == 'assistant') if any(m['role'] == 'assistant' for m in msgs) else -1
        for m in msgs[i + 1:]:
            if m['role'] == 'tool':
                d = json.loads(m['content']); out.append((d, 'code' in d['tool_result'] and 'message' in d['tool_result']))
    elif protocol == 'anthropic':
        for b in body['messages'][-1]['content']:
            if b.get('type') == 'tool_result': out.append((json.loads(b['content']), bool(b.get('is_error'))))
    elif protocol == 'gemini':
        for p in body['contents'][-1]['parts']:
            fr = p.get('functionResponse')
            if fr: out.append((fr['response'].get('result', fr['response'].get('error')), 'error' in fr['response']))
    return out
