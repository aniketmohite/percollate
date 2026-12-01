"""Configurable pricing. Cost is estimated only when both usage and a price are known; otherwise it is reported as unknown.

Price sources, in order: the user's AI settings (their own config), PERCOLLATE_LLM_PRICING_TABLE (JSON, keys "provider:model" or
"*:model"), PERCOLLATE_LLM_PRICE_* (server-configured model), the small built-in table below, local runtimes (no per-token API
charge). Nothing else is assumed: other providers' list prices change and are not guessed.
"""
import json
from dataclasses import dataclass

from app.llm.types import Usage

# USD per million tokens. Source: Anthropic list prices cached 2026-11-03 (Claude API reference). Verify before relying on them.
BUILTIN_SOURCE = 'built-in table: Anthropic list prices as cached 2026-11-03 (verify current pricing)'
BUILTIN = {('anthropic', 'claude-opus-5-5'): (4.0, 20.0), ('anthropic', 'claude-sonnet-5-5'): (2.0, 10.0),
           ('anthropic', 'claude-haiku-5-5'): (0.10, 0.50), ('anthropic', 'claude-fable-5-2'): (8.0, 40.0),
           ('anthropic', 'claude-opus-5'): (5.0, 25.0), ('anthropic', 'claude-sonnet-5'): (2.0, 10.0)}
LOCAL = {'ollama', 'lmstudio'}


@dataclass
class Pricing:
    input_per_mtok: float
    output_per_mtok: float
    cached_input_per_mtok: float | None = None
    cache_write_per_mtok: float | None = None
    source: str = ''

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def price_for(provider: str, model: str, user_pricing: dict | None = None) -> Pricing | None:
    from app.core.config import get_settings
    s = get_settings()
    if user_pricing and user_pricing.get('input_per_mtok') is not None and user_pricing.get('output_per_mtok') is not None:
        return _mk(user_pricing, 'user-configured pricing')
    try:
        table = json.loads(s.llm_pricing_table) if s.llm_pricing_table else {}
    except ValueError:
        table = {}
    for k in (f'{provider}:{model}', f'*:{model}'):
        if isinstance(table.get(k), dict): return _mk(table[k], f'PERCOLLATE_LLM_PRICING_TABLE[{k}]')
    if (s.llm_price_input_per_mtok is not None and s.llm_price_output_per_mtok is not None and provider == s.llm_provider
            and model == s.llm_model):
        return Pricing(s.llm_price_input_per_mtok, s.llm_price_output_per_mtok, s.llm_price_cached_input_per_mtok, None, 'PERCOLLATE_LLM_PRICE_*')
    if (provider, model) in BUILTIN:
        i, o = BUILTIN[(provider, model)]
        return Pricing(i, o, round(i * 0.1, 6), round(i * 1.25, 6), BUILTIN_SOURCE)
    if provider in LOCAL:
        return Pricing(0.0, 0.0, 0.0, 0.0, 'local runtime: no per-token API charge (hardware and energy costs not included)')
    return None


def _mk(d: dict, source: str) -> Pricing:
    f = lambda k: float(d[k]) if d.get(k) is not None else None
    return Pricing(float(d['input_per_mtok']), float(d['output_per_mtok']), f('cached_input_per_mtok'), f('cache_write_per_mtok'), source)


def estimate(usage: Usage, pricing: Pricing | None) -> float | None:
    """USD, or None when usage or pricing is unknown."""
    if pricing is None or not usage.complete: return None
    cached = usage.cached_input_tokens or 0; write = usage.cache_write_tokens or 0
    fresh = max(0, usage.input_tokens - cached - write)
    cin = pricing.cached_input_per_mtok if pricing.cached_input_per_mtok is not None else pricing.input_per_mtok
    cwr = pricing.cache_write_per_mtok if pricing.cache_write_per_mtok is not None else pricing.input_per_mtok
    return round((fresh * pricing.input_per_mtok + cached * cin + write * cwr + usage.output_tokens * pricing.output_per_mtok) / 1e6, 6)
