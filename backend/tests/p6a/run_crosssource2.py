"""Cross-source: only the tender unfamiliar (U7) and only the auction dataset unfamiliar (M6), with the supplied workbook.
Checks that the simulation uses the UPLOADED tender's rules (not the supplied SECI rules) and the selected dataset.
Usage: uv run python -m tests.p6a.run_crosssource2 <out.json> <label>"""
import json, sys, time
from pathlib import Path
from tests.p6a import harness as H, markets as M, tenders as T
from tests.p6a.run_crosssource import A, D, setup, simulate


def rules_used(c, pid):
    lt = c.get(f'/api/projects/{pid}/bid/simulations/latest').json()
    res = lt.get('results') or {}
    r = (res.get('rules') or (res.get('inputs') or {}).get('rules') or ((res.get('recommendation') or {}).get('evidence') or {}).get('rules') or {})
    return {k: r.get(k) for k in ('price_band_pct', 'min_bid_mw', 'max_bid_mw', 'capacity_step_mw', 'tender_capacity_mw', 'effective_capacity_factor')} if isinstance(r, dict) else r, sorted(res.keys())


def main(out, label):
    D.mkdir(parents=True, exist_ok=True)
    res = {'label': label, 'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'cases': {}}
    with H.app_env() as c:
        H.user(c)
        pid, log = setup(c, 'only tender unfamiliar', T.u7_tender(D / 'U7.pdf'), A / 'auction_history.xlsx', A / 'bid_model.xlsx')
        got = simulate(c, pid, {'target_equity_irr': 0.14})
        ru, keys = rules_used(c, pid)
        res['cases']['X10_only_tender_unfamiliar'] = {'expected': 'rules from U7 (band 2.5%, 40-240 MW in 20 MW steps, 800 MW), not SECI (2%, 50-700, 10)',
                                                      'got': got, 'rules_used': ru, 'result_keys': keys, 'setup': log}
        print('X10', got.get('outcome'), got.get('walk_away'), got.get('range'), ru)
        pid2, log2 = setup(c, 'only dataset unfamiliar', A / 'tender.pdf', M.m6_multisheet(D / 'M6.xlsx'), A / 'bid_model.xlsx')
        got2 = simulate(c, pid2, {'target_equity_irr': 0.14})
        m = c.get(f'/api/projects/{pid2}/market').json()
        res['cases']['X11_only_dataset_unfamiliar'] = {'expected': 'INSUFFICIENT_EVIDENCE (at most 2 auctions, mixed technologies) - never BID_RANGE',
                                                       'got': got2, 'comparables_n': (m.get('comparables') or {}).get('n'), 'criteria': (m.get('comparables') or {}).get('criteria'), 'setup': log2}
        print('X11', got2.get('outcome'), got2.get('n'), (m.get('comparables') or {}).get('n'))
    Path(out).write_text(json.dumps(res, indent=1, default=str))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
