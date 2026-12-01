"""Resolve the AI provider. Configuration is server-side only (environment / .env); users cannot choose or supply providers."""
from app.llm import LLMError, build_provider
from app.llm.settings_store import server_config, server_summary


def provider_for_user(user_id: str):
    """Returns (provider, cached capabilities or None, pricing override or None). Raises LLMError when AI is not usable.
    `user_id` is accepted for interface stability; every user gets the server-configured provider."""
    cfg = server_config()
    if cfg is None:
        raise LLMError('LLM_UNAVAILABLE', f'AI is not configured on this server ({server_summary()["detail"]}). '
                       'Deterministic features keep working.')
    return build_provider(cfg), None, None
