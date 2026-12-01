"""Workbook flows on unfamiliar workbooks against the independent oracle: goal seek, batch scenarios, a seeded defect taken through
health finding -> grouped correction -> human approval -> original vs corrected comparison, and a stale-cache workbook.
Usage: uv run python -m tests.p6a.run_wbflows <out.json> <label>"""
import json, sys, time
from pathlib import Path

from tests.p6a import harness as H
from tests.p6a import workbooks as W
from tests.p6a.run_workbooks import rel

D = H.ROOT / 'tmp/phase6a/wbflows'


def val(x):
    return x.get('value') if isinstance(x, dict) else x


def solve(f, target, lo=0.5, hi=8.0):
    for _ in range(200):
        m = (lo + hi) / 2
        if f(m) < target: lo = m
        else: hi = m
    return (lo + hi) / 2


def main(out, label):
    D.mkdir(parents=True, exist_ok=True)
    res = {'label': label, 'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'flows': {}}
    specs = {'F1_V02_like_named_xirr_annuity_defect': dict(W.DEV['V02_split_named_xirr_annuity'], seed_defect='hardcoded_revenue_y5'),
             'F2_V07_like_rows_defect': dict(W.DEV['V07_reordered_sheets_rows_annuity'], seed_defect='hardcoded_revenue_y5')}
    with H.app_env() as c:
        H.user(c)
        for name, spec in specs.items():
            info = W.build(D / f'{name}.xlsx', spec); p = info['params']; kind, fn = info['debt_kind'], info['irr_fn']
            pid = H.project(c, name); r = H.workbook(c, pid, D / f'{name}.xlsx'); sid = r['source_id']
            row = {'semantic_editable_tariff': info['cells']['tariff'] in (r['entry'].get('mappings') or {}).get('inputs', {})}
            eq, tcell = info['cells']['equity_irr'], info['cells']['tariff']
            base = f'/api/projects/{pid}/workbooks/{sid}'
            # baseline value of the DEFECTIVE workbook vs the oracle for the defective model
            fv = H.fresh_values(c, pid, sid, [eq])
            row['baseline_defective'] = {'app': (fv.get(eq) or {}).get('fresh'), 'oracle': info['oracle']['defective']['equity_irr'],
                                         'rel_err': rel((fv.get(eq) or {}).get('fresh'), info['oracle']['defective']['equity_irr'])}
            # health finding for the seeded defect
            iss = r['issues']['items']; dcell = info['cells']['defect']['cell']
            row['defect_detected'] = [{k: i.get(k) for k in ('category', 'issue_class', 'severity')} for i in iss
                                      if any(f"{x['sheet']}!{x['cell']}" == dcell for x in i.get('references', []))]
            # goal seek: tariff for (defective) equity IRR + 1pp, oracle on the defective model
            tgt = round(info['oracle']['defective']['equity_irr'] + 0.01, 4)
            o_root = solve(lambda t: W.oracle(p, tariff=t, debt_kind=kind, irr_fn=fn, rev_override={5: info['cells']['defect']['constant']})['equity_irr'], tgt)
            g = c.post(f'{base}/goal-seek', json={'input': tcell, 'output': eq, 'target': tgt, 'lower': 0.5, 'upper': 8.0})
            gr = H.wait(c, pid, g.json()['id'], 600) if g.status_code == 202 else {'status': 'rejected', 'http': g.status_code, 'body': g.text[:300]}
            sol = ((gr.get('results') or {}).get('solution'))
            row['goal_seek'] = {'status': gr.get('status'), 'outcome': (gr.get('results') or {}).get('outcome'), 'target': tgt, 'app': sol, 'oracle': o_root, 'rel_err': rel(sol, o_root)}
            # batch: three tariffs
            ts = [round(p['tariff'] * k, 4) for k in (0.9, 1.0, 1.15)]
            b = c.post(f'{base}/scenarios/batch', json={'scenarios': [{'id': f's{i}', 'inputs': {tcell: {'value': t}}} for i, t in enumerate(ts)], 'outputs': [eq]})
            br = H.wait(c, pid, b.json()['id'], 600) if b.status_code == 202 else {'status': 'rejected', 'http': b.status_code}
            got = {sc['id']: val((sc.get('outputs') or {}).get(eq)) for sc in ((br.get('results') or {}).get('scenarios') or [])}
            row['batch'] = [{'tariff': t, 'app': got.get(f's{i}'), 'oracle': W.oracle(p, tariff=t, debt_kind=kind, irr_fn=fn, rev_override={5: info['cells']['defect']['constant']})['equity_irr'],
                             'rel_err': rel(got.get(f's{i}'), W.oracle(p, tariff=t, debt_kind=kind, irr_fn=fn, rev_override={5: info['cells']['defect']['constant']})['equity_irr'])} for i, t in enumerate(ts)]
            # correction group restoring the formula; human approval; comparison
            d = info['cells']['defect']
            gp = c.post(f'{base}/correction-groups', json={'title': 'Restore year-5 revenue formula', 'explanation': 'The year-5 revenue is a pasted constant inside a formula row.',
                                                          'patches': [{'cell': d['cell'], 'kind': 'formula', 'proposed': d['formula'], 'expected_original': d['constant']}]})
            row['group_proposed'] = gp.status_code
            if gp.status_code == 201:
                gid = gp.json().get('group_id')
                row['group_status_before_approval'] = gp.json().get('status') or (gp.json().get('group') or {}).get('status')
                pre = c.post(f'{base}/compare', json={'outputs': [eq]}); row['compare_before_approval_http'] = pre.status_code
                ap = c.post(f'{base}/correction-groups/{gid}/decision', json={'decision': 'approve'}); row['approve_http'] = ap.status_code
                cm = c.post(f'{base}/compare', json={'outputs': [eq]})
                cr = H.wait(c, pid, cm.json()['id'], 600) if cm.status_code == 202 else {'status': 'rejected', 'http': cm.status_code, 'body': cm.text[:300]}
                imp = ((cr.get('results') or {}).get('impact') or {}).get(eq) or {}
                row['compare'] = {'status': cr.get('status'), 'original': val(imp.get('original')), 'corrected': val(imp.get('corrected')),
                                  'oracle_original': info['oracle']['defective']['equity_irr'], 'oracle_corrected': info['oracle']['equity_irr'],
                                  'rel_err_original': rel(val(imp.get('original')), info['oracle']['defective']['equity_irr']),
                                  'rel_err_corrected': rel(val(imp.get('corrected')), info['oracle']['equity_irr'])}
            res['flows'][name] = row
            print(name, json.dumps({k: (v if not isinstance(v, dict) else {kk: vv for kk, vv in v.items() if 'err' in kk or kk in ('status', 'outcome')}) for k, v in row.items()}, default=str)[:900])
        # stale cache: LibreOffice-saved file (cached values) with one input edited afterwards
        info = W.build(D / 'S1_cache_src.xlsx', W.DEV['V01_rows_timeline_alt_terms'])
        cached = W.with_cache(D / 'S1_cache_src.xlsx', D / 'cached'); stale = D / 'S1_stale.xlsx'
        import shutil; shutil.copy(cached, stale)
        tcell = info['cells']['tariff'].split('!')[1]
        W.edit_constant(stale, 1, tcell, round(info['params']['tariff'] + 0.3, 4))
        for nm, path in (('S0_cached_consistent', cached), ('S1_stale_cache', stale)):
            pid = H.project(c, nm); r = H.workbook(c, pid, path); sid = r.get('source_id')
            b = (r['entry'].get('baseline') or {})
            sc = H.scenario(c, pid, sid, {info['cells']['tariff']: 2.6}, [info['cells']['equity_irr']]) if sid else {}
            res['flows'][nm] = {'verification': b.get('verification'), 'display_verification': b.get('display_verification'), 'mismatch_count': b.get('mismatch_count'),
                                'scenario_before_ack': {'status': sc.get('status'), 'http': sc.get('http'), 'code': ((sc.get('error') or {}) or {}).get('code')}}
            print(nm, res['flows'][nm])
    Path(out).write_text(json.dumps(res, indent=1, default=str))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
