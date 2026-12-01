"""Server-side LLM configuration (environment / git-ignored .env only).

The provider, model, key and endpoint are chosen by whoever deploys the application, never by end users, with the SAME
variables for every provider: PERCOLLATE_LLM_PROVIDER, PERCOLLATE_LLM_MODEL, PERCOLLATE_LLM_API_KEY, PERCOLLATE_LLM_BASE_URL
(plus optional PERCOLLATE_LLM_OPTIONS). Provider-specific variables such as OPENAI_API_KEY are not read.
Keys come from the process environment or the .env file and are never stored in the database or sent to the browser.
"""
import json, os

from app.core.config import ENV_FILES, dotenv_enabled, get_settings
from app.llm.base import ProviderConfig
from app.llm.errors import LLMError
from app.llm.profiles import get_profile

# Names some users set out of habit. Only their PRESENCE is checked, to give a rename hint; their values are never used.
LEGACY_KEY_VARS = ('OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'GEMINI_API_KEY', 'GOOGLE_API_KEY', 'DEEPSEEK_API_KEY', 'OPENROUTER_API_KEY',
                   'GROQ_API_KEY')
OPTION_KEYS = {'effort', 'temperature', 'top_p', 'topP', 'seed', 'reasoning_effort', 'parallel_tool_calls', 'thinking', 'thinkingConfig'}


def _options() -> dict:
    s = get_settings()
    try:
        o = json.loads(s.llm_options) if s.llm_options else {}
    except ValueError:
        o = {}
    return {k: v for k, v in o.items() if k in OPTION_KEYS} if isinstance(o, dict) else {}


def server_config() -> ProviderConfig | None:
    s = get_settings()
    if not s.llm_provider or s.llm_provider == 'none': return None
    get_profile(s.llm_provider)
    key = s.llm_api_key or None                                     # PERCOLLATE_LLM_API_KEY only (environment or .env)
    return ProviderConfig(provider=s.llm_provider, model=s.llm_model or '', api_key=key, base_url=s.llm_base_url, timeout_s=s.llm_timeout_seconds,
                          max_output_tokens=s.llm_max_tokens, options=_options(), source='server', trusted_endpoint=True,
                          max_response_bytes=int(s.llm_max_response_mb * (1 << 20)))


def server_summary() -> dict:
    """Presence-only description for readiness and the UI (never the key)."""
    s = get_settings()
    if not s.llm_provider or s.llm_provider == 'none':
        return {'configured': False, 'detail': 'No AI provider configured on the server (PERCOLLATE_LLM_PROVIDER).'}
    try:
        c = server_config()
    except LLMError as e:
        return {'configured': False, 'detail': e.message}
    prof = get_profile(c.provider)
    missing = []
    if not c.model: missing.append('model (PERCOLLATE_LLM_MODEL)')
    if prof.needs_key and not c.api_key:
        legacy = _legacy_present()
        missing.append('API key (PERCOLLATE_LLM_API_KEY)' + (f'; found {legacy}, rename it to PERCOLLATE_LLM_API_KEY' if legacy else ''))
    if prof.base_url is None and not c.base_url: missing.append('endpoint (PERCOLLATE_LLM_BASE_URL)')
    return {'configured': not missing, 'provider': c.provider, 'provider_label': prof.label, 'model': c.model or None,
            'detail': 'configured' if not missing else f'incomplete: missing {", ".join(missing)}'}


def _legacy_present() -> str | None:
    """Name of a provider-specific key variable that is set (environment or .env) - presence only, value never returned."""
    for v in LEGACY_KEY_VARS:
        if os.environ.get(v): return v
    if dotenv_enabled():
        from dotenv import dotenv_values
        for f in ENV_FILES:
            if f.exists():
                vals = dotenv_values(f)
                for v in LEGACY_KEY_VARS:
                    if vals.get(v): return v
    return None
