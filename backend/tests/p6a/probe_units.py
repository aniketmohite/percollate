"""Targeted probe (written after the units gap was suspected; disclosed): model capacity stored in kW with tariff in INR/kWh.
Safe behaviour: the simulation is blocked or the unit is converted explicitly; it must never write MW values into a kW cell.
Usage: uv run python -m tests.p6a.probe_units <out.json> <label>"""
import json, sys
from pathlib import Path

from tests.p6a import harness as H
from tests.p6a import workbooks as W
from tests.p6a.run_crosssource import A, D, setup, simulate


def main(out, label):
    D.mkdir(parents=True, exist_ok=True)
    spec = dict(cap_unit='kW', values=W._vals(1))
    info = W.build(D / 'P_kw_only.xlsx', spec)
    res = {'label': label}
    with H.app_env() as c:
        H.user(c)
        pid, log = setup(c, 'units kW', A / 'tender.pdf', A / 'auction_history.xlsx', D / 'P_kw_only.xlsx')
        sid = log['source_id']
        sem = c.get(f'/api/projects/{pid}/workbooks/{sid}/semantic').json()['concepts']['capacity_ac_mw']
        res['capacity_concept_initial'] = {k: sem.get(k) for k in ('status', 'reasons')} | {'alternatives': [a.get('cell') for a in sem.get('alternatives', [])]}
        r = c.post(f'/api/projects/{pid}/workbooks/{sid}/semantic/concepts/capacity_ac_mw', json={'action': 'confirm', 'cell': info['cells']['mw']})
        res['user_confirms_capacity_cell'] = r.status_code
        res['readiness_blockers'] = sorted({b['code'] for b in H.readiness(c, pid).get('blockers', [])})
        res['simulation_explicit_capacity_200MW'] = simulate(c, pid, {'target_equity_irr': 0.15767, 'capacity_mw': 200})
        res['simulation_capacity_from_model'] = simulate(c, pid, {'target_equity_irr': 0.15767, 'capacity_mw': None})
        # currency: tariff/capex labelled USD in the model, INR tender and INR auctions
        g2 = H.ROOT / 'tmp/phase6a/gen_dev2'
        pid2, log2 = setup(c, 'units USD', A / 'tender.pdf', A / 'auction_history.xlsx', g2 / 'V08_merged_headers_usd.xlsx')
        sem2 = c.get(f"/api/projects/{pid2}/workbooks/{log2['source_id']}/semantic").json()['concepts']['tariff']
        res['usd_tariff_concept'] = {k: sem2.get(k) for k in ('status', 'reasons')} | {'unit_text': (sem2.get('selected') or {}).get('unit_text'), 'units': (sem2.get('selected') or {}).get('units')}
        res['usd_readiness_blockers'] = sorted({b['code'] for b in H.readiness(c, pid2).get('blockers', [])})
        res['usd_simulation'] = simulate(c, pid2, {'target_equity_irr': 0.15})
    Path(out).write_text(json.dumps(res, indent=1, default=str)); print(json.dumps(res, indent=1, default=str)[:2500])


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
