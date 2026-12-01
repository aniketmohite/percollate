"""Provider profiles: which wire protocol a provider speaks and its default endpoint.

Profiles describe *connection* facts only; configuration always uses the same PERCOLLATE_LLM_* variables. They never claim
what a model can do: capabilities are determined per model (model metadata and bounded probes, see `capabilities.py`). No profile carries a default model: the model is configuration.
"""
from dataclasses import dataclass, field
from typing import Literal

Protocol = Literal['openai', 'anthropic', 'gemini']


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    protocol: Protocol
    base_url: str | None                 # None = must be configured (generic compatible endpoint)
    needs_key: bool = True
    local: bool = False                  # typically runs on the user's machine (Ollama, LM Studio)
    custom_base_url: bool = False        # base URL is expected to be supplied/overridden
    max_tokens_field: str = 'max_tokens'  # OpenAI protocol only
    hint: str = ''
    metadata: tuple[str, ...] = field(default_factory=tuple)   # optional model-metadata sources this endpoint offers


PROFILES: dict[str, Profile] = {p.id: p for p in (
    Profile('openai', 'OpenAI', 'openai', 'https://api.openai.com/v1', max_tokens_field='max_completion_tokens',
            hint='API key from platform.openai.com. Choose a chat model that supports function calling.'),
    Profile('anthropic', 'Anthropic', 'anthropic', 'https://api.anthropic.com',
            hint='API key from console.anthropic.com.'),
    Profile('gemini', 'Google Gemini', 'gemini', 'https://generativelanguage.googleapis.com',
            hint='API key from Google AI Studio (Gemini API, not Vertex AI).', metadata=('gemini_models',)),
    Profile('deepseek', 'DeepSeek (OpenAI-compatible)', 'openai', 'https://api.deepseek.com',
            hint='OpenAI-compatible API.'),
    Profile('openrouter', 'OpenRouter (OpenAI-compatible)', 'openai', 'https://openrouter.ai/api/v1',
            hint='Routes to many vendors; your workbook data goes to the vendor of the chosen model.', metadata=('openrouter_models',)),
    Profile('groq', 'Groq (OpenAI-compatible)', 'openai', 'https://api.groq.com/openai/v1', hint='OpenAI-compatible API.'),
    Profile('openai_compatible', 'Other OpenAI-compatible endpoint', 'openai', None, needs_key=False,
            custom_base_url=True, hint='Any server implementing /v1/chat/completions; set PERCOLLATE_LLM_BASE_URL.'),
    Profile('ollama', 'Ollama (local)', 'openai', 'http://localhost:11434/v1', needs_key=False, local=True, custom_base_url=True,
            hint='Run `ollama serve` and pull a tool-capable model.',
            metadata=('ollama_show',)),
    Profile('lmstudio', 'LM Studio (local)', 'openai', 'http://localhost:1234/v1', needs_key=False, local=True, custom_base_url=True,
            hint='Start the LM Studio server and load a model.',
            metadata=('lmstudio_models',)),
)}

# Hosts of the built-in hosted providers: always permitted (they are fixed vendor endpoints, not user-chosen addresses).
BUILTIN_HOSTS = frozenset({'api.openai.com', 'api.anthropic.com', 'generativelanguage.googleapis.com', 'api.deepseek.com',
                           'openrouter.ai', 'api.groq.com'})


def get_profile(provider: str) -> Profile:
    from app.llm.errors import LLMError
    p = PROFILES.get(provider)
    if p is None:
        raise LLMError('LLM_UNAVAILABLE', f'Unknown AI provider "{provider}". Supported: {", ".join(PROFILES)}.')
    return p
