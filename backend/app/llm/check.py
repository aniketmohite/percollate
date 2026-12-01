"""Administrator check of the server LLM configuration (replaces any UI connection test). Never prints the key.

  cd backend && uv run python -m app.llm.check            # configuration + model availability + capability probes
  cd backend && uv run python -m app.llm.check --no-probe # configuration + model availability only (no model calls)

Probes send a few short synthetic prompts (no workbook data) and may incur a small charge on paid providers.
"""
import json, sys

from app.llm import LLMError, build_provider
from app.llm.capabilities import detect
from app.llm.settings_store import server_config, server_summary


def main(argv) -> int:
    summ = server_summary()
    print(json.dumps({'configuration': summ}, indent=1))
    if not summ['configured']:
        return 2
    cfg = server_config()
    try:
        p = build_provider(cfg)
    except LLMError as e:
        print(f'{e.code}: {e.message}'); return 2
    try:
        try:
            ids = [m['id'] for m in p.list_models()]
            print(json.dumps({'models_listed': len(ids), 'configured_model_listed': cfg.model in ids or cfg.model.removeprefix('models/') in ids}))
        except LLMError as e:
            if e.code in ('LLM_AUTH_FAILED', 'LLM_MISSING_CREDENTIALS', 'LLM_CONNECTION_FAILED', 'LLM_LOCAL_UNAVAILABLE', 'LLM_ENDPOINT_BLOCKED'):
                print(f'{e.code}: {e.message}'); return 2
            print(f'model listing not available ({e.code})')
        if '--no-probe' in argv: return 0
        caps, rep = detect(p, probes=True, stream_probe=True)
        ready, why = caps.agent_ready()
        print(json.dumps({'agent_ready': ready, 'detail': why,
                          'capabilities': {k: {'supported': v.supported, 'source': v.source, 'detail': v.detail}
                                           for k, v in caps if hasattr(v, 'supported')},
                          'context_window': caps.context_window, 'probe_usage': rep['probe_usage'], 'probe_cost_usd': rep['probe_cost_usd'],
                          'pricing_source': rep['pricing_source']}, indent=1))
        return 0 if ready else 1
    except LLMError as e:
        print(f'{e.code}: {e.message}'); return 2
    finally:
        p.close()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
