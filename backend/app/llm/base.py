"""Application-owned provider interface and shared HTTP plumbing for adapters.

The agent and the semantic review depend only on `LLMProvider`. Concrete adapters (OpenAI-protocol, Anthropic, Gemini) live in
`app/llm/adapters/`; all of them send requests through the SSRF-guarded client, never follow redirects, honour timeouts and
cancellation, and map failures to `LLMError` codes with credentials redacted.
"""
import contextlib, json, re, threading, time
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field

import httpx

from app.llm.errors import LLMError, redact
from app.llm.netguard import EndpointPolicy, GuardedTransport, policy_for, resolve, validate_base_url
from app.llm.profiles import Profile, get_profile
from app.llm.types import ChatRequest, ChatResponse, StreamEvent


@dataclass
class ProviderConfig:
    provider: str
    model: str
    api_key: str | None = None
    base_url: str | None = None
    timeout_s: float = 120.0
    max_output_tokens: int = 4096
    options: dict = field(default_factory=dict)          # administrator-set provider options (allowlisted per protocol)
    source: str = 'server'                               # 'server' | 'user' | 'test'
    trusted_endpoint: bool = True                        # True only for administrator-configured endpoints
    max_response_bytes: int = 16 << 20                  # a provider response above this is refused (memory guard)

    def fingerprint(self) -> str:
        import hashlib
        return hashlib.sha256(f'{self.provider}|{self.model}|{self.effective_base_url()}'.encode()).hexdigest()[:16]

    def effective_base_url(self) -> str | None:
        return (self.base_url or get_profile(self.provider).base_url or '').rstrip('/') or None

    def public(self) -> dict:
        return {'provider': self.provider, 'model': self.model, 'base_url': self.effective_base_url(), 'source': self.source}


class LLMProvider(ABC):
    """What the application needs from any language-model provider."""
    provider_id: str
    model: str

    @abstractmethod
    def chat(self, req: ChatRequest) -> ChatResponse: ...

    def stream(self, req: ChatRequest) -> Iterator[StreamEvent]:
        raise LLMError('LLM_UNSUPPORTED_CAPABILITY', 'Streaming is not implemented for this provider.')

    def list_models(self) -> list[dict]:
        raise LLMError('LLM_UNSUPPORTED_CAPABILITY', 'Model discovery is not supported by this provider.')

    def model_metadata(self) -> dict:
        """Best-effort documented model facts from the provider (context window, declared features). {} when unavailable."""
        return {}

    def close(self) -> None:
        pass


class HTTPAdapter(LLMProvider):
    protocol = ''

    def __init__(self, cfg: ProviderConfig, transport: httpx.BaseTransport | None = None, resolver=resolve):
        self.cfg, self.profile = cfg, get_profile(cfg.provider)
        self.provider_id, self.model = cfg.provider, cfg.model
        if self.profile.protocol != self.protocol:
            raise LLMError('LLM_UNAVAILABLE', f'{cfg.provider} does not use the {self.protocol} protocol.')
        if not cfg.model or not str(cfg.model).strip():
            raise LLMError('LLM_MODEL_UNAVAILABLE', 'No model is configured. Enter a model identifier in AI Settings.')
        if len(cfg.model) > 200 or re.search(r'[\s\x00-\x1f?#]|\.\.', cfg.model) or (self.protocol != 'openai' and not re.fullmatch(r'(models/)?[A-Za-z0-9._:@-]+', cfg.model)):
            raise LLMError('LLM_MODEL_UNAVAILABLE', 'The model identifier contains characters that are not allowed.')
        base = cfg.effective_base_url()
        if not base:
            raise LLMError('LLM_UNAVAILABLE', 'This provider needs an endpoint URL (API base URL).')
        self.policy: EndpointPolicy = policy_for(cfg.trusted_endpoint)
        self.base_url = validate_base_url(base, self.policy)
        if self.profile.needs_key and not cfg.api_key:
            raise LLMError('LLM_MISSING_CREDENTIALS', f'{self.profile.label} needs an API key.', provider=cfg.provider)
        if cfg.api_key and (len(cfg.api_key) > 512 or re.search(r'[\s\x00-\x1f]', cfg.api_key)):
            raise LLMError('LLM_AUTH_FAILED', 'The API key contains invalid characters.', provider=cfg.provider)
        self.client = httpx.Client(transport=GuardedTransport(self.policy, transport, resolver),
                                   timeout=httpx.Timeout(cfg.timeout_s, connect=min(10.0, cfg.timeout_s)), follow_redirects=False,
                                   headers={'User-Agent': 'percollate-bid-workbench'})

    # ---------------------------------------------------------------- helpers
    def _headers(self) -> dict:
        return {}

    def _secrets(self) -> tuple:
        return (self.cfg.api_key,)

    def _post(self, url: str, body: dict, req: ChatRequest | None = None, stream: bool = False):
        """The response is always read as a stream so that two bounds hold whatever the server does: a TOTAL deadline (httpx's
        timeout is per read, so a server trickling one byte at a time never tripped it - Phase 6B) and a size cap (a 400 MB
        body was buffered whole). Cancellation is checked between chunks."""
        self._check_cancel(req)
        timeout = (req.timeout_s if req and req.timeout_s else self.cfg.timeout_s)
        if stream:
            return self._bounded_stream(url, body, req, timeout)
        deadline = time.monotonic() + timeout
        try:
            with self.client.stream('POST', url, json=body, headers=self._headers(), timeout=timeout) as r:
                data = bytearray()
                for chunk in r.iter_bytes():
                    data += chunk
                    self._check_bounds(req, deadline, len(data), timeout)
                # iter_bytes() already decoded any content-encoding: drop it so the body is not decoded twice
                hdrs = [(k, v) for k, v in r.headers.multi_items() if k.lower() not in ('content-encoding', 'content-length')]
                resp = httpx.Response(r.status_code, headers=hdrs, content=bytes(data), request=r.request)
        except LLMError:
            raise
        except httpx.TimeoutException:
            raise LLMError('LLM_TIMEOUT', f'{self.profile.label} did not respond within {timeout:g}s.', provider=self.provider_id)
        except httpx.HTTPError as e:
            raise self._conn_error(e)
        self._check_cancel(req)
        return self._json_or_raise(resp)

    def _check_bounds(self, req, deadline: float, size: int, timeout: float) -> None:
        self._check_cancel(req)
        if time.monotonic() > deadline:
            raise LLMError('LLM_TIMEOUT', f'{self.profile.label} did not finish its response within {timeout:g}s.', provider=self.provider_id)
        if size > self.cfg.max_response_bytes:
            raise LLMError('LLM_INVALID_OUTPUT', f'{self.profile.label} sent a response larger than '
                           f'{self.cfg.max_response_bytes / (1 << 20):g} MB; it was refused.', retryable=False, provider=self.provider_id)

    @contextlib.contextmanager
    def _bounded_stream(self, url, body, req, timeout):
        deadline = time.monotonic() + timeout
        with self.client.stream('POST', url, json=body, headers=self._headers(), timeout=timeout) as r:
            seen = [0]
            orig = r.iter_lines

            def iter_lines():
                for line in orig():
                    seen[0] += len(line) + 1
                    self._check_bounds(req, deadline, seen[0], timeout)
                    yield line
            r.iter_lines = iter_lines
            yield r

    def _get(self, url: str, timeout: float = 20.0) -> dict:
        try:
            r = self.client.get(url, headers=self._headers(), timeout=timeout)
        except LLMError:
            raise
        except httpx.TimeoutException:
            raise LLMError('LLM_TIMEOUT', f'{self.profile.label} did not respond within {timeout:g}s.', provider=self.provider_id)
        except httpx.HTTPError as e:
            raise self._conn_error(e)
        return self._json_or_raise(r)

    def _conn_error(self, e: Exception) -> LLMError:
        host = httpx.URL(self.base_url).host
        if self.profile.local or host in ('localhost', '127.0.0.1', '::1'):
            return LLMError('LLM_LOCAL_UNAVAILABLE', f'No model server answered at {self.base_url}. Is {self.profile.label.split(" (")[0]} running?',
                            retryable=False, provider=self.provider_id)
        return LLMError('LLM_CONNECTION_FAILED', f'Could not connect to {self.profile.label} ({type(e).__name__}).', provider=self.provider_id)

    def _json_or_raise(self, r: httpx.Response) -> dict:
        if r.is_redirect:
            raise LLMError('LLM_CONNECTION_FAILED', 'The endpoint answered with a redirect, which is not followed for security reasons.',
                           provider=self.provider_id, status=r.status_code)
        if r.status_code >= 400:
            raise self.map_error(r)
        try:
            data = r.json()
        except ValueError:
            raise LLMError('LLM_INVALID_OUTPUT', f'{self.profile.label} returned a response that is not valid JSON.', provider=self.provider_id)
        if not isinstance(data, dict):
            raise LLMError('LLM_INVALID_OUTPUT', f'{self.profile.label} returned an unexpected response shape.', provider=self.provider_id)
        return data

    def _error_text(self, r: httpx.Response) -> tuple[str, str]:
        """(provider error message, provider error code/type), redacted."""
        try:
            d = r.json()
        except ValueError:
            return redact(r.text[:300], self._secrets()), ''
        e = d.get('error', d) if isinstance(d, dict) else {}
        if isinstance(e, str): return redact(e, self._secrets()), ''
        msg = e.get('message') or d.get('message') or ''
        code = str(e.get('code') or e.get('type') or e.get('status') or '')
        details = json.dumps(e.get('details', ''))[:300]
        return redact(f'{msg} {details if "API_KEY" in details else ""}'.strip(), self._secrets()), code

    def map_error(self, r: httpx.Response) -> LLMError:
        msg, code = self._error_text(r)
        st = r.status_code; low = f'{msg} {code}'.lower(); p = self.provider_id; label = self.profile.label
        ra = r.headers.get('retry-after')
        try: ra = float(ra) if ra else None
        except ValueError: ra = None
        if st in (401,) or 'api key not valid' in low or 'api_key_invalid' in low or 'invalid_api_key' in low or 'authentication' in low:
            hint = ' The key lacks a required permission (e.g. a restricted key without model-request scope).' if 'scope' in low or 'permission' in low else ''
            return LLMError('LLM_AUTH_FAILED', f'{label} rejected the API key ({st}).{hint} Provider says: {msg[:240]}', provider=p, status=st)
        if st == 403:
            return LLMError('LLM_AUTH_FAILED', f'{label} denied access for this key or region ({st}): {msg[:160]}', provider=p, status=st)
        if st == 404:
            return LLMError('LLM_MODEL_UNAVAILABLE', f'{label}: model "{self.model}" or endpoint not found ({msg[:160] or st}).', provider=p, status=st)
        if st == 429:
            if 'quota' in low or 'credit' in low or 'billing' in low or 'insufficient' in low:
                return LLMError('LLM_QUOTA_EXCEEDED', f'{label}: {msg[:200] or "quota exhausted"}', retryable=False, provider=p, status=st)
            return LLMError('LLM_RATE_LIMITED', f'{label} is rate limiting requests.', retry_after=ra, provider=p, status=st)
        if st == 408 or st == 504:
            return LLMError('LLM_TIMEOUT', f'{label} timed out ({st}).', provider=p, status=st)
        if st >= 500:
            return LLMError('LLM_PROVIDER_ERROR', f'{label} server error or overload ({st}).', retry_after=ra, provider=p, status=st)
        if any(k in low for k in ('context length', 'context_length', 'maximum context', 'too long', 'too many tokens',
                                  'exceeds the maximum number of tokens', 'context window')):
            return LLMError('LLM_CONTEXT_LIMIT', f'{label}: the request exceeded the model context window.', provider=p, status=st)
        if ('tool' in low or 'function' in low) and ('not support' in low or 'unsupported' in low):
            return LLMError('LLM_UNSUPPORTED_CAPABILITY', f'{label}: model "{self.model}" does not support tool calling ({msg[:160]}).',
                            provider=p, status=st)
        if ('response_format' in low or 'json_schema' in low or 'output_config' in low or 'responseschema' in low) and st == 400:
            return LLMError('LLM_UNSUPPORTED_CAPABILITY', f'{label}: structured output is not supported for "{self.model}" ({msg[:160]}).',
                            provider=p, status=st)
        if 'model' in low and ('not found' in low or 'does not exist' in low or 'not exist' in low or 'unknown model' in low):
            return LLMError('LLM_MODEL_UNAVAILABLE', f'{label}: model "{self.model}" is not available ({msg[:160]}).', provider=p, status=st)
        return LLMError('LLM_REQUEST_REJECTED', f'{label} rejected the request ({st}): {msg[:200]}', provider=p, status=st)

    @staticmethod
    def _check_cancel(req: ChatRequest | None) -> None:
        if req is not None and req.cancel is not None and req.cancel.is_set():
            raise LLMError('LLM_CANCELLED')

    def _sse(self, url: str, body: dict, req: ChatRequest) -> Iterator[dict]:
        """POST and yield JSON payloads of server-sent events; checks cancellation between events."""
        self._check_cancel(req)
        try:
            with self._post(url, body, req, stream=True) as r:
                if r.status_code >= 400:
                    r.read(); raise self.map_error(r)
                for line in r.iter_lines():
                    self._check_cancel(req)
                    if not line.startswith('data:'): continue
                    payload = line[5:].strip()
                    if not payload or payload == '[DONE]': continue
                    try: yield json.loads(payload)
                    except ValueError: raise LLMError('LLM_INVALID_OUTPUT', 'Malformed streaming event from the provider.', provider=self.provider_id)
        except LLMError:
            raise
        except httpx.TimeoutException:
            raise LLMError('LLM_TIMEOUT', provider=self.provider_id)
        except httpx.HTTPError as e:
            raise self._conn_error(e)

    def close(self) -> None:
        self.client.close()


def parse_json_text(text: str):
    """Parse a JSON object from model text (prompt-mode structured output): the whole text, a fenced block or the first {...}."""
    t = (text or '').strip()
    for cand in (t, *re.findall(r'```(?:json)?\s*(\{.*?\})\s*```', t, re.S)):
        try:
            v = json.loads(cand)
            if isinstance(v, dict): return v
        except ValueError:
            pass
    i, j = t.find('{'), t.rfind('}')
    if 0 <= i < j:
        try:
            v = json.loads(t[i:j + 1])
            if isinstance(v, dict): return v
        except ValueError:
            pass
    return None


def prompt_mode_instruction(schema: dict) -> str:
    return ('Respond with ONLY a JSON object (no prose, no code fences) that validates against this JSON Schema:\n'
            + json.dumps(schema)[:6000])


def elapsed_ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


_ = threading  # re-exported for adapters' type hints
