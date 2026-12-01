"""Shared spend ledger for live LLM verification (pytest live suites and the live Playwright spec write the same file).

Budget: PERCOLLATE_LIVE_BUDGET_USD (default 5.00). Before each live case the harness checks that the ledger total plus the
per-question cap (PERCOLLATE_AGENT_MAX_COST_USD during live runs, default 0.50) stays within budget; otherwise it STOPS and
asks for approval instead of spending more. Ledger: <repo>/tmp/live_spend.json (git-ignored). Reset with --reset.
Usage: uv run python -m tests.live_budget [--reset]
"""
import json, os, sys, threading, time
from pathlib import Path

LEDGER = Path(__file__).resolve().parents[2] / 'tmp' / 'live_spend.json'
_LOCK = threading.Lock()


def budget() -> float:
    return float(os.environ.get('PERCOLLATE_LIVE_BUDGET_USD', '5'))


def per_case_cap() -> float:
    return float(os.environ.get('PERCOLLATE_LIVE_CASE_CAP_USD', '0.50'))


def load() -> dict:
    try:
        return json.loads(LEDGER.read_text())
    except (OSError, ValueError):
        return {'entries': [], 'total_usd': 0.0, 'unknown_cost_entries': 0}


def add(source: str, case: str, cost: float | None, input_tokens=None, output_tokens=None, latency_ms=None, model=None) -> dict:
    with _LOCK:
        d = load()
        d['entries'].append({'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'source': source, 'case': case, 'model': model,
                             'cost_usd': cost, 'input_tokens': input_tokens, 'output_tokens': output_tokens, 'latency_ms': latency_ms})
        if cost is None: d['unknown_cost_entries'] = d.get('unknown_cost_entries', 0) + 1
        else: d['total_usd'] = round(d.get('total_usd', 0.0) + cost, 6)
        d['budget_usd'] = budget()
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        LEDGER.write_text(json.dumps(d, indent=2))
        return d


def resolve_unknown(case: str, upper_bound_usd: float, note: str) -> dict:
    """Replace an unknown-cost entry with a conservative UPPER BOUND (never a guess below the real cost)."""
    with _LOCK:
        d = load()
        for e in d['entries']:
            if e['case'] == case and e['cost_usd'] is None:
                e.update(cost_usd=upper_bound_usd, cost_basis='upper bound', note=note)
                d['unknown_cost_entries'] = max(0, d.get('unknown_cost_entries', 0) - 1)
                d['total_usd'] = round(d.get('total_usd', 0.0) + upper_bound_usd, 6)
                break
        LEDGER.write_text(json.dumps(d, indent=2))
        return d


def remaining() -> float:
    return budget() - load().get('total_usd', 0.0)


def can_start_case() -> tuple[bool, str]:
    d = load()
    if d.get('unknown_cost_entries'):
        return False, 'a previous live call had unknown cost - configure pricing before continuing'
    if d.get('total_usd', 0.0) + per_case_cap() > budget():
        return False, (f'live budget would be exceeded: spent ${d.get("total_usd", 0):.4f} of ${budget():.2f}, next case may cost up to '
                       f'${per_case_cap():.2f}. Stopping for approval (raise PERCOLLATE_LIVE_BUDGET_USD to continue).')
    return True, ''


if __name__ == '__main__':
    if '--reset' in sys.argv:
        LEDGER.parent.mkdir(parents=True, exist_ok=True); LEDGER.write_text(json.dumps({'entries': [], 'total_usd': 0.0, 'unknown_cost_entries': 0}))
    d = load()
    print(json.dumps({'total_usd': d.get('total_usd'), 'budget_usd': budget(), 'entries': len(d.get('entries', [])),
                      'unknown_cost_entries': d.get('unknown_cost_entries', 0)}, indent=2))
