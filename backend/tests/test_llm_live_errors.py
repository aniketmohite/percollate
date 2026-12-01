"""Opt-in checks against the REAL provider endpoints WITHOUT credentials (PERCOLLATE_LIVE_NET=1).

Each request carries a deliberately invalid key and a one-word synthetic prompt - no workbook data, no account data. This verifies
TLS + address pinning through the SSRF guard and the normalisation of each provider's real authentication error, plus real model
metadata from OpenRouter's public model list. It does NOT verify any model's behaviour (that needs test_agent_live.py and keys).
"""
import os

import pytest

from app.llm import ChatRequest, LLMError, Message, ProviderConfig, build_provider
from app.llm.capabilities import detect

pytestmark = pytest.mark.skipif(os.environ.get('PERCOLLATE_LIVE_NET') != '1', reason='set PERCOLLATE_LIVE_NET=1 to contact real provider endpoints')
BAD_KEY = 'invalid-key-percollate-contract-check-0000'


@pytest.mark.parametrize('provider,model', [('openai', 'gpt-test'), ('anthropic', 'claude-opus-5-5'), ('gemini', 'gemini-test'),
                                            ('deepseek', 'deepseek-chat'), ('openrouter', 'openai/gpt-test'), ('groq', 'test-model')])
def test_real_endpoint_rejects_invalid_key_with_normalised_error(provider, model):
    p = build_provider(ProviderConfig(provider=provider, model=model, api_key=BAD_KEY, timeout_s=30))
    with pytest.raises(LLMError) as e:
        p.chat(ChatRequest('probe', [Message('user', 'hi')], max_output_tokens=16))
    assert e.value.code == 'LLM_AUTH_FAILED', (e.value.code, e.value.message, e.value.status)
    assert BAD_KEY not in e.value.message and BAD_KEY[:12] not in e.value.message


def test_real_openrouter_model_metadata():
    p = build_provider(ProviderConfig(provider='openrouter', model='placeholder', api_key=BAD_KEY, timeout_s=30))
    models = p.list_models()                                  # public endpoint
    assert len(models) > 10 and all('id' in m for m in models)
    with_tools = next(m for m in models if 'tools' in (m.get('supported_parameters') or []))
    p2 = build_provider(ProviderConfig(provider='openrouter', model=with_tools['id'], api_key=BAD_KEY, timeout_s=30))
    caps, _ = detect(p2, probes=False)
    assert caps.tools.supported is True and caps.tools.source == 'model_metadata' and caps.context_window
