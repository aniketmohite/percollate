"""A scriptable OpenAI-compatible endpoint on 127.0.0.1 for provider fault injection (no real model, no network).

Capability probes are answered correctly so the application accepts the 'model'; every OTHER request gets the current fault:
  ok        normal final answer (text)          slow      sleeps `delay` seconds before answering
  trickle   200 + one byte every 2 s, forever   huge      a valid JSON body of `mb` megabytes
  garbage   200 + non-JSON body                 reset     closes the connection without a response
  http429   always 429 (Retry-After: 1)         http500   always 500
  toolloop  always asks for another tool call (step/budget limits must stop it)
  cut       declares a body, sends part of it, then resets the connection (interrupted response)
"""
import json, socket, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeLLM:
    def __init__(self, mode='ok', **opts):
        self.mode, self.opts, self.requests, self.active = mode, opts, [], 0
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *a): pass

            def _json(self, code, obj, extra=None):
                b = json.dumps(obj).encode()
                self.send_response(code); self.send_header('content-type', 'application/json'); self.send_header('content-length', str(len(b)))
                for k, v in (extra or {}).items(): self.send_header(k, v)
                self.end_headers(); self.wfile.write(b)

            def do_GET(self):
                if self.path.rstrip('/').endswith('/models'):
                    return self._json(200, {'object': 'list', 'data': [{'id': 'fake-model', 'object': 'model'}]})
                self._json(404, {'error': {'message': 'not found'}})

            def do_POST(self):
                n = int(self.headers.get('content-length') or 0); raw = self.rfile.read(n)
                try: body = json.loads(raw)
                except ValueError: body = {}
                text = json.dumps(body.get('messages', []))
                probe = 'probe_echo' in text or 'connectivity probe' in text
                outer.requests.append({'t': time.time(), 'probe': probe, 'stream': bool(body.get('stream')), 'tools': len(body.get('tools') or [])})
                outer.active += 1
                try:
                    return self._answer(body, probe)
                finally:
                    outer.active -= 1

            def _answer(self, body, probe):
                mode = 'ok' if probe else outer.mode
                if mode == 'slow': time.sleep(outer.opts.get('delay', 60)); mode = 'ok'
                if mode == 'http429': return self._json(429, {'error': {'message': 'rate limited', 'type': 'rate_limit'}}, {'retry-after': '1'})
                if mode == 'http500': return self._json(500, {'error': {'message': 'upstream failure'}})
                if mode == 'reset':                                   # RST: abortive close before any response byte
                    import struct
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                    self.close_connection = True; self.connection.close(); return
                if mode == 'cut':                                     # interrupted response: half the declared body, then the connection drops
                    import struct
                    self.send_response(200); self.send_header('content-type', 'application/json'); self.send_header('content-length', '4000'); self.end_headers()
                    self.wfile.write(b'{"id":"c","choices":[{"index":0,"message":{"role":"assistant","content":"' + b'x' * 1000); self.wfile.flush()
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                    self.close_connection = True; self.connection.close(); return
                if mode == 'garbage':
                    b = b'<html>definitely not json'; self.send_response(200); self.send_header('content-type', 'application/json')
                    self.send_header('content-length', str(len(b))); self.end_headers(); self.wfile.write(b); return
                if mode == 'trickle':
                    self.send_response(200); self.send_header('content-type', 'text/event-stream' if body.get('stream') else 'application/json')
                    self.end_headers()
                    try:
                        for _ in range(100000):
                            self.wfile.write(b' '); self.wfile.flush(); time.sleep(2)
                    except OSError:
                        return
                if mode == 'huge':
                    mb = outer.opts.get('mb', 300)
                    pad = 'x' * (1 << 20)
                    self.send_response(200); self.send_header('content-type', 'application/json')
                    head = b'{"id":"c","object":"chat.completion","model":"fake-model","choices":[{"index":0,"finish_reason":"stop","message":{"role":"assistant","content":"'
                    tail = b'"}}],"usage":{"prompt_tokens":1,"completion_tokens":1}}'
                    self.send_header('content-length', str(len(head) + len(tail) + mb * len(pad))); self.end_headers()
                    try:
                        self.wfile.write(head)
                        for _ in range(mb): self.wfile.write(pad.encode())
                        self.wfile.write(tail)
                    except OSError:
                        pass
                    return
                msg = self._reply(body, probe, mode)
                if body.get('stream'):
                    self.send_response(200); self.send_header('content-type', 'text/event-stream'); self.end_headers()
                    delta = {'content': msg.get('content')} if not msg.get('tool_calls') else {'tool_calls': [dict(tc, index=i) for i, tc in enumerate(msg['tool_calls'])]}
                    for ev in ({'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]},
                               {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls' if msg.get('tool_calls') else 'stop'}],
                                'usage': {'prompt_tokens': 10, 'completion_tokens': 5}}):
                        self.wfile.write(f'data: {json.dumps(ev)}\n\n'.encode())
                    self.wfile.write(b'data: [DONE]\n\n'); self.wfile.flush(); self.close_connection = True; return
                self._json(200, {'id': 'c1', 'object': 'chat.completion', 'model': 'fake-model',
                                 'choices': [{'index': 0, 'message': msg, 'finish_reason': 'tool_calls' if msg.get('tool_calls') else 'stop'}],
                                 'usage': {'prompt_tokens': 10, 'completion_tokens': 5}})

            def _reply(self, body, probe, mode):
                text = json.dumps(body.get('messages', []))
                if probe and body.get('tools') and 'probe_echo' in text:
                    return {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'p1', 'type': 'function', 'function': {'name': 'probe_echo', 'arguments': '{"value": 7}'}}]}
                if probe and body.get('response_format'):
                    return {'role': 'assistant', 'content': json.dumps({'value': 7, 'word': 'seven', 'ok': True})}
                if mode == 'toolloop' and body.get('tools'):
                    name = body['tools'][0]['function']['name']
                    return {'role': 'assistant', 'content': None, 'tool_calls': [{'id': f't{len(outer.requests)}', 'type': 'function', 'function': {'name': name, 'arguments': '{}'}}]}
                return {'role': 'assistant', 'content': 'OK' if probe else 'I could not determine that from the workbook.'}

        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.srv.daemon_threads = True
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def base_url(self): return f'http://127.0.0.1:{self.port}/v1'

    def close(self): self.srv.shutdown(); self.srv.server_close()
