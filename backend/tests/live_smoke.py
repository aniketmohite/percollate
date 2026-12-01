"""Live smoke checks before the full suite. Never prints credentials.

  uv run python -m tests.live_smoke list  [--provider openai]            # model discovery (free)
  uv run python -m tests.live_smoke probe MODEL [MODEL...] [--provider openai]   # real capability probes (a few cents at most)

The key is PERCOLLATE_LLM_API_KEY (environment or git-ignored .env), the same variable the application uses. Probe spend is added to the live budget ledger
(tests/live_budget.py) using the configured PERCOLLATE_LLM_PRICING_TABLE; probes refuse to run when no price is configured.
"""
import json, sys

from app.core.config import env_value, get_settings
from app.llm import LLMError, ProviderConfig, build_provider
from app.llm.capabilities import detect
from app.llm.pricing import price_for
from app.llm.profiles import get_profile
from tests import live_budget


def _cfg(provider: str, model: str) -> ProviderConfig:
    prof = get_profile(provider)
    key = env_value(f'PERCOLLATE_LIVE_{provider.upper()}_API_KEY', True) or env_value('PERCOLLATE_LLM_API_KEY', True)
    if prof.needs_key and not key:
        raise SystemExit('No key found: set PERCOLLATE_LLM_API_KEY in the environment or the git-ignored .env')
    return ProviderConfig(provider=provider, model=model, api_key=key, timeout_s=60, source='test', trusted_endpoint=True)


def main(argv):
    provider = argv[argv.index('--provider') + 1] if '--provider' in argv else (env_value('PERCOLLATE_LLM_PROVIDER', True) or 'openai')
    args = [a for i, a in enumerate(argv) if not a.startswith('--') and (i == 0 or argv[i - 1] != '--provider')]
    if not args: raise SystemExit(__doc__)
    if args[0] == 'list':
        p = build_provider(_cfg(provider, 'list-models'))
        try: ids = sorted(m['id'] for m in p.list_models())
        except LLMError as e: raise SystemExit(f'{e.code}: {e.message}')
        print(json.dumps({'provider': provider, 'count': len(ids), 'models': ids}, indent=1))
        return
    if args[0] == 'probe':
        get_settings.cache_clear()
        for model in args[1:]:
            if price_for(provider, model) is None:
                print(f'{model}: SKIPPED - no price configured (PERCOLLATE_LLM_PRICING_TABLE), so spend cannot be tracked'); continue
            ok, why = live_budget.can_start_case()
            if not ok: raise SystemExit(why)
            p = build_provider(_cfg(provider, model))
            try:
                caps, rep = detect(p, probes=True, stream_probe=True)
            except LLMError as e:
                print(f'{model}: {e.code}: {e.message}'); continue
            live_budget.add('live_smoke:probe', model, rep['probe_cost_usd'], rep['probe_usage'].get('input_tokens'),
                            rep['probe_usage'].get('output_tokens'), rep['duration_ms'], model)
            print(json.dumps({'model': model, 'agent_ready': caps.agent_ready(),
                              'capabilities': {k: (v.supported, v.source, v.detail) for k, v in caps if hasattr(v, 'supported')},
                              'context_window': caps.context_window, 'probe': rep}, indent=1, default=str))
        print('ledger:', json.dumps({k: live_budget.load().get(k) for k in ('total_usd', 'unknown_cost_entries')}), 'budget:', live_budget.budget())


if __name__ == '__main__':
    main(sys.argv[1:])
