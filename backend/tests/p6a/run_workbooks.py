"""Run generated workbook variations through the real application and compare with the independent oracles.
Usage: uv run python -m tests.p6a.run_workbooks <dir with expected.json> <out.json> <label>"""
import json, sys, time
from pathlib import Path

from tests.p6a import harness as H
from tests.p6a import workbooks as W
from tests.p6a.evaluate import editable_inputs_safe, score

OUTS = ('project_irr', 'equity_irr', 'min_dscr', 'avg_dscr', 'npv')


def rel(a, b):
    if a is None or b is None or isinstance(a, str): return None
    return abs(a - b) / max(1e-9, abs(b))


def main(d, out, label):
    d = Path(d); meta = json.loads((d / 'expected.json').read_text())
    res = {'label': label, 'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'workbooks': {}}
    with H.app_env() as c:
        H.user(c)
        for name, m in meta.items():
            pid = H.project(c, name); t0 = time.time()
            r = H.workbook(c, pid, d / f'{name}.xlsx'); sid = r.get('source_id')
            row = {'seconds': None, 'analysis': r.get('analysis', {}).get('status'), 'baseline': (r.get('baseline') or {}).get('status'),
                   'semantic_status': (r.get('semantic_run') or {}).get('status')}
            con = H.concepts_of(r)
            exp = {k: (tuple(v) if isinstance(v, list) and v and v[0] == 'series' else v) for k, v in m['expected'].items()}
            row['semantic'] = score(exp, con)
            row['editable_input_violations'] = editable_inputs_safe(r.get('entry') or {}, con)
            outs = [k for k in OUTS if m['cells'].get(k)]
            cells = [m['cells'][k] for k in outs]
            fv = H.fresh_values(c, pid, sid, cells) if sid else {}
            row['financial'] = {k: {'cell': m['cells'][k], 'oracle': m['oracle'][k], 'app': (fv.get(m['cells'][k]) or {}).get('fresh'),
                                    'rel_err': rel((fv.get(m['cells'][k]) or {}).get('fresh'), m['oracle'][k])} for k in outs}
            # scenario: tariff +10% through the API; if the tariff is not an editable mapping, confirm it explicitly as a user would
            tcell = m['cells']['tariff']; inputs = (r.get('entry') or {}).get('mappings', {}).get('inputs', {})
            row['tariff_mapping_before_scenario'] = 'editable' if tcell in inputs else 'not_editable'
            if tcell not in inputs:
                mr = c.post(f'/api/projects/{pid}/workbooks/{sid}/mappings', json={'cell': tcell, 'kind': 'input', 'label': 'tariff (user)', 'concept': 'tariff'})
                row['explicit_user_mapping'] = mr.status_code
            new_t = round(m['params']['tariff'] * 1.1, 4)
            sc_outs = [m['cells'][k] for k in ('equity_irr', 'project_irr') if m['cells'].get(k)]
            run = H.scenario(c, pid, sid, {tcell: new_t * m['scales']['tariff']}, sc_outs)
            orc = W.oracle(m['params'], tariff=new_t, debt_kind=m['debt_kind'], irr_fn=m['irr_fn'])
            got = {}
            if run.get('status') == 'succeeded':
                sc = (run.get('results') or {}).get('scenarios') or []
                vals = (sc[0].get('outputs') if sc else None) or {}
                got = {k: ((vals.get(m['cells'][k]) or {}).get('value') if isinstance(vals.get(m['cells'][k]), dict) else vals.get(m['cells'][k])) for k in ('equity_irr', 'project_irr') if m['cells'].get(k)}
            row['scenario_tariff_plus_10pct'] = {'status': run.get('status'), 'error': run.get('error'), 'tariff': new_t,
                                                 **{k: {'oracle': orc[k], 'app': got.get(k), 'rel_err': rel(got.get(k), orc[k])} for k in ('equity_irr', 'project_irr') if m['cells'].get(k)}}
            row['issues'] = [{k: i.get(k) for k in ('severity', 'issue_class', 'category', 'description')} for i in r['issues']['items']]
            row['seconds'] = round(time.time() - t0, 1)
            res['workbooks'][name] = row
    Path(out).write_text(json.dumps(res, indent=1, default=str))
    for n, w in res['workbooks'].items():
        s = w['semantic']; f = max((v['rel_err'] or 0) for v in w['financial'].values()) if all(v['rel_err'] is not None for v in w['financial'].values()) else 'MISSING'
        sc = w['scenario_tariff_plus_10pct']; sc.setdefault('equity_irr', sc.get('project_irr') or {'rel_err': None})
        print(f"{n:38s} sem: auto={s['auto_resolved']} wrong={s['tally']['wrong_confident']} missed={s['tally']['missed']} "
              f"recall={s['recall']:.2f} | fin max rel err={f} | scen {sc['status']} eq_err={sc['equity_irr']['rel_err']} | viol={len(w['editable_input_violations'])} | issues={len(w['issues'])}")


if __name__ == '__main__':
    main(*sys.argv[1:4])
