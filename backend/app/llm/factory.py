"""Build a provider adapter from configuration. The only place that maps a protocol to an adapter class."""
from app.llm.adapters.anthropic_protocol import AnthropicAdapter
from app.llm.adapters.gemini_protocol import GeminiAdapter
from app.llm.adapters.openai_protocol import OpenAIProtocolAdapter
from app.llm.base import ProviderConfig
from app.llm.netguard import resolve
from app.llm.profiles import get_profile

ADAPTERS = {'openai': OpenAIProtocolAdapter, 'anthropic': AnthropicAdapter, 'gemini': GeminiAdapter}


def build_provider(cfg: ProviderConfig, transport=None, resolver=resolve):
    return ADAPTERS[get_profile(cfg.provider).protocol](cfg, transport=transport, resolver=resolver)
