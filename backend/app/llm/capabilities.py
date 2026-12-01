"""Model capability detection: documented model metadata where the provider offers it, then small bounded probes.

Capabilities are never inferred from the provider name. Each value records how it was established (`source`). Probes send a
few short synthetic prompts (no workbook data) and may incur a small charge on paid providers.
"""
import threading, time
from datetime import datetime, timezone

from app.llm.errors import LLMError
from app.llm.pricing import estimate, price_for
from app.llm.types import Capabilities, Capability, ChatRequest, Message, ToolSpec, Usage

PROBE_TOOL = ToolSpec('probe_echo', 'Echo an integer back to the application. Used to verify tool calling.',
                      {'type': 'object', 'properties': {'value': {'type': 'integer', 'description': 'the integer to echo'}},
                       'required': ['value'], 'additionalProperties': False})
STRUCT_SCHEMA = {'type': 'object', 'properties': {'answer': {'type': 'integer'}}, 'required': ['answer'], 'additionalProperties': False}
SYSTEM = 'You are a connectivity probe for a software application. Follow the instruction exactly.'
PROBE_TOKENS = 1024
_SERVER_CACHE: dict[str, Capabilities] = {}
_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def apply_metadata(caps: Capabilities, meta: dict) -> None:
    src = meta.get('source', 'provider metadata')
    if meta.get('context_window'):
        caps.context_window, caps.context_window_source = int(meta['context_window']), 'model_metadata'
    if meta.get('max_output_tokens'): caps.max_output_tokens = int(meta['max_output_tokens'])
    for k in ('tools', 'structured_output'):
        if meta.get(k) is not None:
            setattr(caps, k, Capability(supported=bool(meta[k]), source='model_metadata', detail=f'declared by {src}'))


def detect(provider, probes: bool = True, stream_probe: bool = True) -> tuple[Capabilities, dict]:
    """Returns (capabilities, report). Authentication, model and connection errors from the first request propagate."""
    caps = Capabilities(); usage_total = Usage(0, 0); notes = []; t0 = time.perf_counter(); incomplete = [0]
    try:
        apply_metadata(caps, provider.model_metadata())
    except LLMError:
        pass

    def add(u: Usage):                                                   # keep what WAS reported; count calls that reported nothing
        if u.complete:
            usage_total.input_tokens += u.input_tokens; usage_total.output_tokens += u.output_tokens
            usage_total.cached_input_tokens = (usage_total.cached_input_tokens or 0) + (u.cached_input_tokens or 0)
        else:
            incomplete[0] += 1

    if probes:
        # 1. text (raises on auth / model / connection problems: the caller reports them as the connection result)
        r = provider.chat(ChatRequest(SYSTEM, [Message('user', 'Reply with exactly one word: ready')], max_output_tokens=PROBE_TOKENS, timeout_s=60))
        add(r.usage)
        if r.text.strip():
            caps.text = Capability(supported=True, source='probe', detail=f'replied "{r.text.strip()[:40]}"')
        elif r.finish_reason == 'length':
            caps.text = Capability(supported=None, source='probe', detail='inconclusive: output limit reached before any text')
        else:
            caps.text = Capability(supported=False, source='probe', detail=f'no text returned (finish: {r.finish_reason})')
        caps.usage_reporting = Capability(supported=r.usage.complete, source='probe',
                                          detail='token usage reported' if r.usage.complete else 'the endpoint did not report token usage')
        # 2. native tool calling
        try:
            r = provider.chat(ChatRequest(SYSTEM, [Message('user', 'Call the probe_echo tool with value 7. Do not reply in text.')],
                                          tools=[PROBE_TOOL], max_output_tokens=PROBE_TOKENS, timeout_s=60))
            add(r.usage)
            ok = [c for c in r.tool_calls if c.name == 'probe_echo' and isinstance(c.arguments, dict) and str(c.arguments.get('value')) == '7']
            if ok:
                caps.tools = Capability(supported=True, source='probe', detail='returned a valid probe_echo(value=7) call')
                caps.parallel_tool_calls = Capability(supported=None, source='unknown', detail='not probed')
            elif r.tool_calls:
                caps.tools = Capability(supported=False, source='probe', detail='returned a malformed or wrong tool call')
            elif r.finish_reason == 'length':
                caps.tools = Capability(supported=None, source='probe', detail='inconclusive: output limit reached')
            else:
                caps.tools = Capability(supported=False, source='probe', detail='answered in text instead of calling the tool')
        except LLMError as e:
            if e.code in ('LLM_UNSUPPORTED_CAPABILITY', 'LLM_REQUEST_REJECTED'):
                caps.tools = Capability(supported=False, source='probe', detail=e.message[:200])
            else:
                caps.tools = Capability(supported=None, source='probe', detail=f'inconclusive: {e.code}'); notes.append(e.message)
        # 3. structured output (native schema-constrained JSON)
        try:
            if hasattr(provider, 'structured_native'): provider.structured_native = None
            r = provider.chat(ChatRequest(SYSTEM, [Message('user', 'What is 2 + 3? Answer as JSON.')], response_schema=STRUCT_SCHEMA,
                                          schema_name='probe', max_output_tokens=PROBE_TOKENS, timeout_s=60))
            add(r.usage)
            good = isinstance(r.structured, dict) and r.structured.get('answer') == 5
            if r.structured_mode == 'native' and good:
                caps.structured_output = Capability(supported=True, source='probe', detail='schema-constrained JSON verified')
            elif good:
                caps.structured_output = Capability(supported=False, source='probe',
                                                    detail='native schema mode rejected; JSON-in-text works (validated by the application)')
            else:
                caps.structured_output = Capability(supported=False, source='probe', detail='did not return the requested JSON')
        except LLMError as e:
            caps.structured_output = Capability(supported=None if e.retryable else False, source='probe', detail=e.message[:200])
        # 4. streaming
        if stream_probe:
            try:
                got = ''
                for ev in provider.stream(ChatRequest(SYSTEM, [Message('user', 'Reply with exactly: ok')], max_output_tokens=PROBE_TOKENS, timeout_s=60)):
                    if ev.type == 'text': got += ev.text
                    elif ev.type == 'done': add(ev.usage or Usage())
                caps.streaming = Capability(supported=bool(got.strip()), source='probe',
                                            detail='streamed text received' if got.strip() else 'stream returned no text')
            except LLMError as e:
                caps.streaming = Capability(supported=None if e.retryable else False, source='probe', detail=e.message[:200])
    caps.checked_at = _now()
    pricing = price_for(provider.provider_id, provider.model)
    known_cost = estimate(usage_total, pricing)
    return caps, {'probe_usage': usage_total.__dict__, 'probe_calls_without_usage': incomplete[0],
                  'probe_cost_usd': known_cost if not incomplete[0] else None,          # unknown if any call reported no usage
                  'probe_cost_known_part_usd': known_cost, 'pricing_source': pricing.source if pricing else None,
                  'duration_ms': int((time.perf_counter() - t0) * 1000), 'notes': notes}


def ensure_agent_capable(provider, cached: Capabilities | None, fingerprint: str, report: dict | None = None) -> Capabilities:
    """Capabilities for the agent gate. Probes once if tool calling is unknown; results are cached per fingerprint.
    When a probe runs, its usage/cost report is written into `report` so the caller can account for it."""
    with _LOCK:
        c = cached or _SERVER_CACHE.get(fingerprint)
    if c is not None and c.tools.supported is not None:
        return c
    caps, rep = detect(provider, probes=True, stream_probe=False)
    caps.fingerprint = fingerprint
    if report is not None: report.update(rep)
    with _LOCK:
        _SERVER_CACHE[fingerprint] = caps
    return caps


def apply_to_adapter(provider, caps: Capabilities | None) -> None:
    if caps is not None and hasattr(provider, 'structured_native'):
        provider.structured_native = caps.structured_output.supported
