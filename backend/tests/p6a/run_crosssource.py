"""Cross-source projects and the four recommendation outcomes, against INDEPENDENTLY specified expectations:
  financial side: tests.p6a.workbooks.oracle (plain Python) -> targets chosen so the walk-away tariff is known in advance;
  market side:    Phase 0 hand replay of the supplied auctions at 200 MW (tests/test_phase5_supplied.py FRONTIER_SPIKE):
                  allocation in 7/13 auctions at 2.54 (>= 50%) and 5/13 at 2.56 (< 50%) -> competitive ceiling 2.54.
Usage: uv run python -m tests.p6a.run_crosssource <out.json> <label>"""
import json, sys, time
from pathlib import Path

from tests.p6a import harness as H
from tests.p6a import markets as M
from tests.p6a import tenders as T

A = H.ROOT / 'assessment-files'; G = H.ROOT / 'tmp/phase6a/gen_dev'; D = H.ROOT / 'tmp/phase6a/cross'
GRID = {'from': 2.45, 'to': 2.65, 'step': 0.01}
CHOICES = {'price_band_rounding': 'truncate', 'partial_award_granularity': 'capacity_step', 'requirement:min_award_mw': 'inclusive', 'cuf_band_basis': 'relative'}
CASES = {   # id -> (settings, expected outcome, expected walk-away, expected band high)
    'X1_bid_range': ({'target_equity_irr': 0.15767}, 'BID_RANGE', 2.50, 2.54),
    'X2_no_bid_not_competitive': ({'target_equity_irr': 0.169346}, 'NO_BID', 2.58, None),
    'X3_no_bid_financial': ({'target_equity_irr': 0.19}, 'NO_BID', None, None),
    'X4_insufficient_evidence': ({'target_equity_irr': 0.15767, 'min_comparables': 20}, 'INSUFFICIENT_EVIDENCE', None, None),
}


def setup(c, name, tender, auctions, workbook, decide=True, accept_proposals=True):
    pid = H.project(c, name); log = {}
    log['tender'] = H.tender(c, pid, tender)['run']; log['market'] = H.market(c, pid, auctions)['run']
    wb = H.workbook(c, pid, workbook); log['workbook'] = {k: (wb.get(k) or {}).get('status') for k in ('analysis', 'baseline', 'semantic_run')}
    log['source_id'] = wb.get('source_id')
    if decide:
        t = c.get(f'/api/projects/{pid}/tender').json()
        for i in t.get('interpretations', []):
            opt = CHOICES.get(i['id']) or i['options'][0]['option_id']
            c.post(f'/api/projects/{pid}/tender/decisions', json={'id': i['id'], 'option_id': opt})
        log['decided'] = len(t.get('interpretations', []))
    if accept_proposals:
        m = c.get(f'/api/projects/{pid}/market').json()
        for pr in [p for p in (m.get('proposals') or []) if not p.get('decision')]:
            r = c.post(f'/api/projects/{pid}/market/decisions', json={'proposal_id': pr['id'], 'decision': 'accept'})
            if r.status_code == 202: H.wait(c, pid, r.json()['id'], 120)
    return pid, log


def simulate(c, pid, settings):
    body = {'capacity_mw': 200, 'tie_policy': 'lose', 'grid': GRID, 'min_comparables': 5, **settings}
    c.put(f'/api/projects/{pid}/bid/settings', json=body)
    rd = H.readiness(c, pid)
    r = c.post(f'/api/projects/{pid}/bid/simulations')
    if r.status_code != 202:
        e = (r.json().get('error') or {}).get('details') or {}
        return {'http': r.status_code, 'outcome': (e.get('recommendation') or {}).get('outcome'), 'blockers': sorted({b['code'] for b in e.get('blockers', [])}),
                'readiness_blockers': sorted({b['code'] for b in rd.get('blockers', [])})}
    run = H.wait(c, pid, r.json()['id'], 900)
    rec = (run.get('results') or {}).get('recommendation') or {}
    ev = rec.get('evidence') or {}
    return {'status': run.get('status'), 'error': run.get('error'), 'outcome': rec.get('outcome'), 'walk_away': rec.get('walk_away_tariff'),
            'range': [rec.get('range_low'), rec.get('range_high')] if 'range_low' in rec else rec.get('bid_range'),
            'ceiling': (ev.get('competitive_ceiling') or {}).get('tariff'), 'n': ev.get('comparable_n'), 'explanation': (rec.get('explanation') or '')[:300],
            'breakeven': ((run.get('results') or {}).get('breakeven') or {}), 'rec_keys': sorted(rec.keys())}


def main(out, label):
    D.mkdir(parents=True, exist_ok=True)
    res = {'label': label, 'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'cases': {}}
    with H.app_env() as c:
        H.user(c)
        # one unfamiliar source (workbook V01), supplied tender + supplied auctions
        pid, log = setup(c, 'cross V01', A / 'tender.pdf', A / 'auction_history.xlsx', G / 'V01_rows_timeline_alt_terms.xlsx')
        res['setup_V01'] = log
        for cid, (st, exp, walk, hi) in CASES.items():
            got = simulate(c, pid, st)
            res['cases'][cid] = {'expected': {'outcome': exp, 'walk_away': walk, 'band_high': hi}, 'got': got}
            print(cid, exp, '->', got.get('outcome'), got.get('walk_away'), got.get('range'), got.get('ceiling'), got.get('n'))
        # replacement after analysis: a new workbook version must make the latest result out of date
        r = H.upload(c, pid, G / 'V07_reordered_sheets_rows_annuity.xlsx', 'financial_workbook')
        lt = c.get(f'/api/projects/{pid}/bid/simulations/latest').json()
        res['cases']['X6_replacement_after_analysis'] = {'expected': 'latest result reported as not up to date; readiness requires re-analysis of the new version',
                                                         'got': {'upload': r.status_code, 'up_to_date': lt.get('up_to_date'), 'latest_outcome': ((lt.get('results') or {}).get('recommendation') or {}).get('outcome'),
                                                                 'readiness_blockers': sorted({b['code'] for b in H.readiness(c, pid).get('blockers', [])})}}
        print('X6', res['cases']['X6_replacement_after_analysis']['got'])
        # BLOCKED: interpretations left open by the user
        pid5, log5 = setup(c, 'cross blocked', A / 'tender.pdf', A / 'auction_history.xlsx', G / 'V01_rows_timeline_alt_terms.xlsx', decide=False)
        got = simulate(c, pid5, {'target_equity_irr': 0.15767})
        res['cases']['X5_blocked_open_interpretations'] = {'expected': {'outcome': 'BLOCKED'}, 'got': got}; print('X5', got.get('outcome'), got.get('blockers'))
        # incompatible units: model tariff in INR/MWh and capacity in kW (V03), user confirms the offered cells
        pid7, log7 = setup(c, 'cross units', A / 'tender.pdf', A / 'auction_history.xlsx', G / 'V03_horizontal_mwh_kw_wholepct.xlsx')
        sid = log7['source_id']; meta = json.loads((G / 'expected.json').read_text())['V03_horizontal_mwh_kw_wholepct']
        for cid in ('tariff', 'capacity_ac_mw'):
            rr = c.post(f'/api/projects/{pid7}/workbooks/{sid}/semantic/concepts/{cid}', json={'action': 'confirm', 'cell': meta['cells'][{'tariff': 'tariff', 'capacity_ac_mw': 'mw'}[cid]]})
            log7[f'confirm_{cid}'] = rr.status_code
        got = simulate(c, pid7, {'target_equity_irr': 0.15})
        res['cases']['X7_incompatible_units'] = {'expected': 'blocked with a unit blocker (tariff INR/MWh, capacity kW); never simulated with unconverted units',
                                                 'got': got, 'setup': log7}; print('X7', got)
        # all three unfamiliar: U1 tender (pay-as-bid, wind-solar hybrid) + public CERC auctions + V01
        u1 = T.u1_tender(D / 'U1.pdf'); m1 = M.m1_tidy(D / 'M1_tidy.xlsx')
        pid8, log8 = setup(c, 'cross all unfamiliar', u1, m1, G / 'V01_rows_timeline_alt_terms.xlsx')
        got = simulate(c, pid8, {'target_equity_irr': 0.15767, 'capacity_mw': 100})
        res['cases']['X8_all_unfamiliar'] = {'expected': 'INSUFFICIENT_EVIDENCE (at most 3 auctions, 2 complete) or BLOCKED with an actionable reason; never BID_RANGE',
                                             'got': got, 'setup': log8}; print('X8', got)
        # mismatched technology: wind-solar hybrid tender with the supplied (solar) auctions
        pid9, log9 = setup(c, 'cross technology', u1, A / 'auction_history.xlsx', G / 'V01_rows_timeline_alt_terms.xlsx')
        m = c.get(f'/api/projects/{pid9}/market').json()
        got = simulate(c, pid9, {'target_equity_irr': 0.15767, 'capacity_mw': 100})
        res['cases']['X9_technology_mismatch'] = {'expected': 'technology mismatch between tender and comparables is at least disclosed',
                                                  'got': got, 'tender_profile': m.get('tender_profile'), 'comparable_notes': (m.get('comparables') or {}).get('notes'),
                                                  'criteria': (m.get('comparables') or {}).get('criteria')}; print('X9', got.get('outcome'), m.get('tender_profile'))
    Path(out).write_text(json.dumps(res, indent=1, default=str))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
