"""Phase 5 against the supplied assessment files (git-ignored; skipped when absent), checked against INDEPENDENT references:
values, pages and conflicts recorded by hand in Phase 0 (docs/phase-0/TENDER_ANALYSIS.md, AUCTION_DATA_ANALYSIS.md,
CROSS_SOURCE_ANALYSIS.md) and the Phase 0 spike (spikes/phase-0/replay_frontier.py), never the production output itself.
"""
import json, time
from pathlib import Path

import pytest

from app.calc import libreoffice as lo
from tests.conftest import create_project, upload
from tests.test_workbook_api import wait

ROOT = Path(__file__).resolve().parents[2] / 'assessment-files'
pytestmark = pytest.mark.skipif(not (ROOT / 'tender.pdf').exists(), reason='assessment files not present')
needs_lo = pytest.mark.skipif(lo.find_soffice() is None, reason='LibreOffice not installed')

# ---------------------------------------------------------------- Phase 0 oracle (hand-read from the PDF in Phase 0)
TENDER_ORACLE = {   # requirement id -> (value, PDF page(s) where Phase 0 found it)
    'tender_capacity_mw': (700, {9}), 'min_bid_mw': (50, {9}), 'max_bid_mw': (700, {9}), 'capacity_step_mw': (10, {9}),
    'emd_per_mw': (800000, {4, 21}), 'pbg_per_mw': (2000000, {23}), 'success_charge_per_mw': (100000, {25}), 'net_worth_per_mw': (8000000, {45}),
    'min_cuf_pct': (25, {13}), 'ppa_term_years': (25, {6, 27}), 'scsd_months': (24, {17}), 'tariff_decimals': (2, {49}),
    'tariff_precision_mode': ('truncate', {49}), 'price_band_pct': (2, {52}), 'effective_capacity_factor': (0.8, {50}),
    'eliminate_highest_before_auction': (True, {50}), 'tie_break': (['time_stamp', 'financial_bid', 'lots'], {52, 53}),
    'partial_mandatory_acceptance_pct': (50, {53, 54}), 'partial_refuse_below_pct': (50, {53}), 'trading_margin_inr_kwh': (0.07, {61}),
    'era_decrement_inr': (0.01, {51}), 'bid_validity_months': (12, {39}), 'financial_closure_months': (6, {29}), 'min_award_mw': (50, {53}),
}
ABSENT_ORACLE = {'tariff_ceiling'}             # Phase 0 §6 #1: no tariff ceiling stated
CONFLICT_ORACLE = {   # Phase 0 §6 issues a generic deterministic pass is expected to surface (by kind), not by page/location hardcoding
    'min_award_inclusivity': 'requirement:min_award_mw',        # #6 "greater than 50 MW" vs "not less than 50 MW"
    'band_rounding': 'price_band_rounding',                     # #4 truncate vs round not stated
    'cuf_band_basis': 'cuf_band_basis',                         # #8 relative vs absolute
    'missing_ppa': 'referenced_document:PPA',                   # #9
    'deferred_nit': 'deferred:nit',                             # #10
    'duplicate_annex_g': 'duplicate_label:G',                   # #15
}
FRONTIER_SPIKE = {2.45: (12, 12), 2.50: (12, 12), 2.52: (11, 11), 2.54: (7, 7), 2.56: (5, 3), 2.58: (1, 0), 2.60: (0, 0)}   # Phase 0 §3 (ties lost)


@pytest.fixture
def proj(client, monkeypatch):
    monkeypatch.setenv('PERCOLLATE_LONG_RUN_TIMEOUT_SECONDS', '600')
    c = client
    c.post('/api/auth/register', json={'email': 'p5@example.com', 'password': 'password-123'})
    pid = create_project(c, 'Phase 5')['id']
    ids = {}
    for name, cat in (('tender.pdf', 'tender_document'), ('auction_history.xlsx', 'auction_data'), ('bid_model.xlsx', 'financial_workbook')):
        r = upload(c, pid, name, (ROOT / name).read_bytes(), cat); assert r.status_code == 201, r.text
        ids[cat] = r.json()['document']['id']
    return c, pid, ids


def _tender(c, pid, use_ai=False):
    r = c.post(f'/api/projects/{pid}/tender/analysis', json={'use_ai': use_ai}); assert r.status_code == 202, r.text
    run = wait(c, pid, r.json()['id'], 300); assert run['status'] == 'succeeded', run
    return c.get(f'/api/projects/{pid}/tender').json()


def _market(c, pid):
    r = c.post(f'/api/projects/{pid}/market/analysis'); assert r.status_code == 202, r.text
    assert wait(c, pid, r.json()['id'], 120)['status'] == 'succeeded'
    return c.get(f'/api/projects/{pid}/market').json()


def test_tender_extraction_against_phase0_reference(proj):
    c, pid, ids = proj
    t = _tender(c, pid)
    reqs = {r['id']: r for r in t['requirements']}
    tp = fp = fn = wrong = 0
    report = []
    for rid, (val, pages) in TENDER_ORACLE.items():
        r = reqs.get(rid)
        if not r or r['kind'] == 'missing': fn += 1; report.append((rid, 'MISSED')); continue
        v = r['value']['value']
        ok = (abs(float(v) - float(val)) < 1e-9) if isinstance(val, (int, float)) and not isinstance(val, bool) else v == val
        on_page = bool({x['page'] for x in r['references']} & pages)
        if ok and on_page: tp += 1
        else: wrong += 1; report.append((rid, v, sorted({x['page'] for x in r['references']})))
        assert r['validation'] == 'quote_verified', rid                          # every quotation exists on its page
    for rid in ABSENT_ORACLE:
        assert reqs[rid]['kind'] == 'missing' and reqs[rid]['value']['value'] is None   # never invented
    precision = tp / (tp + wrong) if tp + wrong else 0; recall = tp / len(TENDER_ORACLE)
    print('tender precision', precision, 'recall', recall, report)
    assert precision >= 0.95 and recall >= 0.9, report
    # conflicts / ambiguities surfaced (Phase 0 §6), never silently resolved
    found = {i['id'] for i in t['interpretations']} | {s['id'] for s in t['structural']}
    missing = {k: v for k, v in CONFLICT_ORACLE.items() if v not in found}
    assert not missing, missing
    assert t['rules']['unresolved'] and not t['rules']['simulation_ready']        # needs the user's confirmations first
    # incorrect confident interpretations: none of the confirmed-by-default values contradict the oracle
    confident_wrong = [rid for rid, (val, _) in TENDER_ORACLE.items() if rid in reqs and reqs[rid]['kind'] == 'explicit' and reqs[rid]['confidence'] == 'high'
                       and reqs[rid]['value']['value'] != val and not (isinstance(val, (int, float)) and abs(float(reqs[rid]['value']['value']) - val) < 1e-9)]
    assert confident_wrong == []
    # printed page numbering: physical page - 1 (Phase 0)
    assert t['summary']['printed_offset'] == -1
    pg = c.get(f'/api/projects/{pid}/tender/pages/21').json()
    assert pg['printed'] == '20' and any('8,00,000' in l['text'] for l in pg['lines'])


def test_market_quality_against_phase0_reference(proj):
    c, pid, ids = proj
    m = _market(c, pid)
    assert m['comparables']['n'] == 0 and 'technology is unknown' in m['comparables']['notes'][0]   # no silent category mixing
    _tender(c, pid)
    m = c.get(f'/api/projects/{pid}/market').json()
    q = {}
    for x in m['quality']: q.setdefault(x['check'], x)
    assert m['counts'] == {'auctions': 40, 'bids': 316}
    assert q['duplicate_rows']['count'] == 1                                              # Q1
    paise = [p for p in m['proposals'] if p['type'] == 'unit_conversion']
    assert [p['auction_id'] for p in paise] == ['MOCK-2023-008']                          # Q2
    md = [x for x in m['quality'] if x['check'] == 'mixed_date_formats']
    assert sorted(x['counts'].get('dd.mm.yyyy', 0) + x['counts'].get('dd-Mon-yy', 0) for x in md) == [5, 8]   # Q3
    assert q['missing_ceiling_tariff']['count'] == 19                                    # Q4
    assert q['bid_above_ceiling']['count'] == 11 and len(q['bid_above_ceiling']['auctions']) == 4   # Q5
    assert q['non_standard_capacity_unit']['count'] == 5                                 # Q6
    assert any(p['type'] == 'name_normalisation' for p in m['proposals'])                # Q7
    assert q['undersubscribed']['count'] == 13                                           # Q8
    assert m['synthetic_declared'] is True
    sel = m['comparables']
    assert sel['n'] == 12 and sel['blocking_decisions'] == ['paise_to_inr:MOCK-2023-008']   # 13th Solar(ISTS) waits for the paise decision
    assert not sel['cni_examples_present'] and any('C&I' in n for n in sel['notes'])
    # the agent has no route to accept it; the user does:
    r = c.post(f'/api/projects/{pid}/market/decisions', json={'proposal_id': 'paise_to_inr:MOCK-2023-008', 'decision': 'accept'})
    assert r.status_code == 202 and wait(c, pid, r.json()['id'], 120)['status'] == 'succeeded'
    m = c.get(f'/api/projects/{pid}/market').json()
    assert m['comparables']['n'] == 13 and not m['comparables']['blocking_decisions']
    st = m['statistics']['clearing']
    assert abs(st['mean'] - 2.555) < 0.001 and abs(st['sd'] - 0.023) < 0.001          # Phase 0 §4


def _confirm_rules(c, pid, t):
    choices = {'price_band_rounding': 'truncate', 'partial_award_granularity': 'capacity_step', 'requirement:min_award_mw': 'inclusive',
               'cuf_band_basis': 'relative'}
    for i in t['interpretations']:
        opt = choices.get(i['id']) or i['options'][0]['option_id']
        r = c.post(f'/api/projects/{pid}/tender/decisions', json={'id': i['id'], 'option_id': opt}); assert r.status_code == 200, r.text
    return c.get(f'/api/projects/{pid}/tender').json()


@needs_lo
def test_full_bid_simulation_matches_phase0_frontier(proj, calc_engine):
    c, pid, ids = proj
    t = _tender(c, pid); _market(c, pid)
    base = f'/api/projects/{pid}/workbooks/{ids["financial_workbook"]}'
    assert wait(c, pid, c.post(f'{base}/analysis').json()['id'])['status'] == 'succeeded'
    assert wait(c, pid, c.post(f'{base}/baseline').json()['id'], 120)['status'] == 'succeeded'
    assert wait(c, pid, c.post(f'{base}/semantic', json={}).json()['id'])['status'] == 'succeeded'
    rd = c.get(f'/api/projects/{pid}/bid/readiness').json()
    codes = {b['code'] for b in rd['blockers']}
    assert 'INTERPRETATION_REQUIRED' in codes and 'DATA_DECISION_REQUIRED' in codes        # blocked until the USER decides
    r = c.post(f'/api/projects/{pid}/bid/simulations'); assert r.status_code == 409 and r.json()['error']['details']['recommendation']['outcome'] == 'BLOCKED'
    _confirm_rules(c, pid, t)
    r = c.post(f'/api/projects/{pid}/market/decisions', json={'proposal_id': 'paise_to_inr:MOCK-2023-008', 'decision': 'accept'})
    assert wait(c, pid, r.json()['id'], 120)['status'] == 'succeeded'
    c.put(f'/api/projects/{pid}/bid/settings', json={'capacity_mw': 200, 'target_equity_irr': 0.14, 'tie_policy': 'lose', 'grid': {'from': 2.45, 'to': 2.65, 'step': 0.01}})
    rd = c.get(f'/api/projects/{pid}/bid/readiness').json()
    assert rd['ready'], rd['blockers']
    r = c.post(f'/api/projects/{pid}/bid/simulations'); assert r.status_code == 202, r.text
    run = wait(c, pid, r.json()['id'], 600); assert run['status'] == 'succeeded', run
    res = run['results']
    pts = {round(p['tariff'], 2): p for p in res['frontier']}
    for tariff, (k_any, k_full) in FRONTIER_SPIKE.items():
        p = pts[tariff]
        # the full engine also applies H1 elimination (which the spike omitted); Phase 0's numbers must still hold for this stack set
        assert (p['k_low'], p['full_low']) == (k_any, k_full), (tariff, p['k_low'], p['full_low'])
        assert p['n'] == 13 and p['equity_irr'] is not None
    # equity IRR as-is at 2.50 / 2.60 (Phase 0 §3: 12.65% / 13.95%) from actual LibreOffice recalculation
    assert abs(pts[2.50]['equity_irr'] - 0.1265) < 0.0006 and abs(pts[2.60]['equity_irr'] - 0.1395) < 0.0006
    rec = res['recommendation']
    assert rec['outcome'] == 'NO_BID'                                     # 14% walk-away is above every competitive tariff (Phase 0 §3)
    assert rec['walk_away_tariff'] is not None and rec['what_would_need_to_change']
    assert res['engine']['name'] == 'LibreOffice' and res['engine']['failed'] == 0
    assert res['disclosure']['source_synthetic'] and res['disclosure']['n_comparable'] == 13 and not res['disclosure']['cni_examples_present']
    assert pts[2.56]['partial_awards'] and all(pa['equity_irr'] is not None for pa in pts[2.56]['partial_awards'])   # partial capacities recalculated
    levers = {l['concept'] for l in res['lever_summary']}
    assert levers and all(l['tariff'] == rec['evidence']['competitive_ceiling']['tariff'] for l in res['lever_summary'])
    assert rec['evidence']['sensitivity']['equity_irr_change_per_0_01_tariff'] > 0 and rec['evidence']['remaining_risks']
    json.dumps(res)
    # an agent what-if never replaces the user's latest recommendation or saved target
    import uuid
    from app.agent import tools as T
    uid = c.get('/api/auth/me').json()['id']
    proj = c.get(f'/api/projects/{pid}').json()
    pins = {x['category']: x['document']['sha256'] for x in proj['sources'] if x['active'] and x['category'] in ('tender_document', 'auction_data')}
    wbs = next(x for x in proj['sources'] if x['active'] and x['category'] == 'financial_workbook')
    ctx = T.ToolContext(user_id=uid, project_id=pid, source_id=wbs['document']['id'], sha256=wbs['document']['sha256'], runs=c.app.state.runs,
                        deadline=time.time() + 500, agent_run_id=str(uuid.uuid4()), pins=pins)
    st, _, wi = T.execute(ctx, 'run_bid_simulation', {'target_equity_irr': 0.12})
    assert st == 'ok' and wi['what_if'] == {'target_equity_irr': {'saved': 0.14, 'used': 0.12}}
    assert wi['recommendation']['explanation'].startswith('WHAT-IF')
    lt = c.get(f'/api/projects/{pid}/bid/simulations/latest').json()
    assert lt['run_id'] == run['id'] and c.get(f'/api/projects/{pid}/bid/settings').json()['settings']['target_equity_irr'] == 0.14
    st, _, bad = T.execute(ctx, 'run_bid_simulation', {'capacity_mw': 45})          # below the minimum / not a multiple: blocked by code
    assert st == 'ok' and bad['status'] == 'blocked' and any(b['code'] == 'ELIGIBILITY_FAILED' for b in bad['blockers'])
    # cancellation: the run stops and its temporary files are removed
    r = c.post(f'/api/projects/{pid}/bid/simulations'); rid = r.json()['id']
    time.sleep(3)
    cr = c.post(f'/api/projects/{pid}/runs/{rid}/cancel'); assert cr.status_code == 200, cr.text
    done = wait(c, pid, rid, 60); assert done['status'] == 'cancelled'
    from app.core.config import get_settings
    time.sleep(2)
    assert not any(get_settings().data_dir.rglob(f'*{rid}*/tmp'))


@pytest.fixture
def calc_engine():
    st = lo.self_check(); assert st['available'], st
    lo.set_state(**st); yield; lo.set_state(status='disabled', available=False)
