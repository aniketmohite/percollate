"""Phase 6B real-LLM verification (server configuration from .env; every call recorded in tmp/live_spend.json under 'phase6b:*').

Why: Phase 6B changed how every provider response is read (streamed with a total deadline and a size cap, content-encoding
handled once) and upgraded FastAPI/Starlette. This checks the change against the REAL provider:
  smoke        one question (Phase 6A case, independent oracle)
  nl           the Phase 6A natural-language set (20 questions) - compatibility after the upgrade
  concurrency  4 questions submitted at once (2 agent workers): all must finish, none fabricated, no provider errors
Usage: uv run python -m tests.p6b.run_live6b <smoke|nl|concurrency> <out.json>"""
import json, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests import live_budget as LB

_orig_add = LB.add
LB.add = lambda source, *a, **k: _orig_add('phase6b:' + source.split(':')[-1], *a, **k)

from tests.p6a import harness as H          # noqa: E402
from tests.p6a import run_live as RL         # noqa: E402


def concurrency(out):
    import os
    os.environ['PERCOLLATE_AGENT_MAX_COST_USD'] = RL.CAP
    res = {'mode': 'concurrency', 'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'budget_before': LB.remaining(), 'cases': {}}
    with H.app_env(llm=True) as c:
        H.user(c)
        v = RL.oracle_vals(); pid = RL.nl_project(c)
        cases = RL.nl_cases(v)[:4]
        ok, why = LB.can_start_case()
        if not ok: res['stopped'] = why; Path(out).write_text(json.dumps(res, indent=1)); return
        t0 = time.time()
        ids = [(cid, q, chk, c.post(f'/api/projects/{pid}/agent', json={'question': q, 'use_history': False}).json()['id']) for cid, q, chk in cases]
        with ThreadPoolExecutor(4) as ex:
            runs = list(ex.map(lambda x: H.wait(c, pid, x[3], 900), ids))
        res['wall_seconds'] = round(time.time() - t0, 1)
        for (cid, q, chk, _), run in zip(ids, runs):
            exn = (run.get('results') or {}).get('execution') or {}
            RL.record(res, 'conc_' + cid, q, run, exn, run.get('status') == 'succeeded' and chk(exn.get('answer') or '', exn))
    res['budget_after'] = LB.remaining()
    Path(out).write_text(json.dumps(res, indent=1, default=str))
    print('passed', sum(1 for x in res['cases'].values() if x['passed']), '/', len(res['cases']), 'wall', res['wall_seconds'])


if __name__ == '__main__':
    mode, out = sys.argv[1], sys.argv[2]
    if mode == 'concurrency': concurrency(out)
    else: RL.main(mode, out, f'phase6b-{mode}')
