"""Phase 4 calculation-side tests: adaptive goal seek, grouped corrections, semantic API lifecycle. Expected values are
analytic (closed-form roots) or independently specified; LibreOffice-backed tests skip when it is absent."""
import math, time
from pathlib import Path

import openpyxl
import pytest

from app.calc import libreoffice as lo
from tests import semantic_fixtures as F, wbfactory
from tests.conftest import create_project, upload
from tests.test_workbook_api import wait

needs_lo = pytest.mark.skipif(lo.find_soffice() is None, reason='LibreOffice not installed')


@pytest.fixture
def calc(client):
    st = lo.self_check(); assert st['available'], st
    lo.set_state(**st)
    client.post('/api/auth/register', json={'email': 'p4@example.com', 'password': 'password-123'})
    yield client
    lo.set_state(status='disabled', available=False)


def run(c, pid, url, body=None, t=120):
    r = c.post(url, json=body) if body is not None else c.post(url)
    assert r.status_code == 202, r.text
    return wait(c, pid, r.json()['id'], t)


def tiny(path, formula):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'M'
    ws['B2'], ws['C2'] = 'Input x', 1.0
    ws['B3'], ws['C3'] = 'Output', formula
    wb.save(path)


def prepared(c, path, inputs=('M!C2',), outputs=('M!C3',), baseline=True):
    pid = create_project(c)['id']
    sid = upload(c, pid, Path(path).name, Path(path).read_bytes()).json()['document']['id']
    base = f'/api/projects/{pid}/workbooks/{sid}'
    assert run(c, pid, f'{base}/analysis')['status'] == 'succeeded'
    for x in inputs: assert c.post(f'{base}/mappings', json={'kind': 'input', 'cell': x}).status_code == 200
    for x in outputs: assert c.post(f'{base}/mappings', json={'kind': 'output', 'cell': x}).status_code == 200
    if baseline: assert run(c, pid, f'{base}/baseline')['status'] == 'succeeded'
    return pid, sid, base


# ------------------------------------------------------------------ goal seek robustness
@needs_lo
def test_goal_seek_adaptive_finds_narrow_double_root(calc, tmp_path):
    c = calc; p = tmp_path / 'dip.xlsx'; tiny(p, '=50*(C2-3.3)^2-0.2')                 # dip between grid points
    pid, sid, base = prepared(c, p)
    g = run(c, pid, f'{base}/goal-seek', {'input': 'M!C2', 'output': 'M!C3', 'target': 0, 'lower': 0, 'upper': 6, 'max_iterations': 80})['results']
    roots = [3.3 - math.sqrt(0.004), 3.3 + math.sqrt(0.004)]
    assert g['outcome'] == 'multiple_solutions', g
    assert [round(s['input'], 5) for s in g['solutions']] == [round(r, 5) for r in roots]
    assert abs(g['lowest_solution'] - roots[0]) < 1e-5 and 'not a proven global minimum' in g['note']
    assert g['exploration_notes'] and g['search_domain'] == [0, 6] and 'can be missed' in g['limitations']


@needs_lo
def test_goal_seek_discontinuity_invalid_values_unreachable(calc, tmp_path):
    c = calc
    p = tmp_path / 'step.xlsx'; tiny(p, '=IF(C2<2.5,-1,1)')
    pid, sid, base = prepared(c, p)
    g = run(c, pid, f'{base}/goal-seek', {'input': 'M!C2', 'output': 'M!C3', 'target': 0, 'lower': 0, 'upper': 5})['results']
    assert g['outcome'] == 'not_converged' and g['discontinuities'] and 'solution' not in g          # no invented answer
    q = tmp_path / 'sqrt.xlsx'; tiny(q, '=SQRT(C2-2)-1')
    pid, sid, base = prepared(c, q)
    g = run(c, pid, f'{base}/goal-seek', {'input': 'M!C2', 'output': 'M!C3', 'target': 0, 'lower': 0, 'upper': 5})['results']
    assert g['outcome'] == 'converged' and abs(g['solution'] - 3) < 1e-5 and g['invalid_points']    # #NUM! region reported
    u = run(c, pid, f'{base}/goal-seek', {'input': 'M!C2', 'output': 'M!C3', 'target': 10, 'lower': 0, 'upper': 5})['results']
    assert u['outcome'] == 'unreachable' and u['achieved_range'][1] == pytest.approx(math.sqrt(3) - 1, abs=1e-9)


# ------------------------------------------------------------------ grouped corrections
@needs_lo
def test_correction_group_lifecycle(calc, tmp_path):
    c = calc; p = tmp_path / 'g.xlsx'
    key, meta = wbfactory.build(p, defects=('hardcode', 'truncated_range'))
    hc_cell, irr_cell = key['hardcode'][1], key['truncated_range'][1]
    pid, sid, base = prepared(c, p, inputs=('Drivers!C6',), outputs=(irr_cell, meta['npv_cell']))
    cells = {x['cell']: x for x in c.get(f'{base}/cells', params={'sheet': 'Calc', 'range': 'D5:O5'}).json()['cells']}
    good = {'title': 'Restore revenue series and full IRR range', 'explanation': 'Two structural fixes found by the health scanner',
            'patches': [{'cell': hc_cell, 'kind': 'formula', 'expected_original': 123.45,
                         'proposed': cells['H5']['f'].replace('H3', 'I3')},
                        {'cell': irr_cell, 'kind': 'formula', 'expected_original': '=IRR(Calc!C8:N8)', 'proposed': '=IRR(Calc!C8:O8)'}]}
    # all-or-nothing validation
    bad = {**good, 'patches': good['patches'] + [{'cell': 'Calc!D5', 'kind': 'formula', 'expected_original': 'WRONG', 'proposed': '=1'}]}
    r = c.post(f'{base}/correction-groups', json=bad)
    assert r.status_code == 422 and len(r.json()['error']['details']['errors']) == 1
    dup = {**good, 'patches': good['patches'] + [good['patches'][0]]}
    assert 'conflicting' in str(c.post(f'{base}/correction-groups', json=dup).json())
    unsafe = {**good, 'patches': [{'cell': irr_cell, 'kind': 'formula', 'expected_original': '=IRR(Calc!C8:N8)', 'proposed': '=WEBSERVICE("http://x")'}]}
    assert c.post(f'{base}/correction-groups', json=unsafe).status_code == 422
    assert c.get(f'{base}').json().get('correction_groups') in (None, [])                         # nothing stored by failed proposals
    g = c.post(f'{base}/correction-groups', json=good).json()
    assert g['status'] == 'proposed' and len(g['patches']) == 2 and all(not it['patch']['applied'] for it in g['patches'])
    # preview without approval
    pv = run(c, pid, f'{base}/correction-groups/{g["group_id"]}/preview', {'outputs': [irr_cell]})
    assert pv['results']['preview_of_unapproved_group'] == g['group_id'] and pv['results']['impact'][irr_cell]['delta'] != 0
    assert c.post(f'{base}/compare', json={'outputs': [irr_cell]}).status_code == 409                # still nothing approved
    # conflicting single correction approved first -> group approval refused
    single = c.post(f'{base}/corrections', json={'cell': irr_cell, 'kind': 'formula', 'proposed': '=IRR(Calc!C8:O8)',
                                                  'expected_original': '=IRR(Calc!C8:N8)', 'reason': 'single fix'}).json()
    c.post(f"{base}/corrections/{single['patch']['id']}/decision", json={'decision': 'approve'})
    assert c.post(f'{base}/correction-groups/{g["group_id"]}/decision', json={'decision': 'approve'}).status_code == 409
    c.post(f"{base}/corrections/{single['patch']['id']}/decision", json={'decision': 'revert'})
    ok = c.post(f'{base}/correction-groups/{g["group_id"]}/decision', json={'decision': 'approve'}).json()
    assert ok['status'] == 'approved' and all(it['patch']['applied'] for it in ok['patches'])
    cmp_ = run(c, pid, f'{base}/compare', {'outputs': [irr_cell, meta['npv_cell']]})['results']
    assert cmp_['applied_corrections'] == [g['group_id']] and cmp_['impact'][meta['npv_cell']]['delta'] != 0     # both patches applied together
    rv = c.post(f'{base}/correction-groups/{g["group_id"]}/decision', json={'decision': 'revoke'}).json()
    assert rv['status'] == 'revoked' and not any(it['patch']['applied'] for it in rv['patches'])
    assert c.post(f'{base}/compare', json={'outputs': [irr_cell]}).status_code == 409
    events = [x['input_snapshot']['action'] for x in c.get(f'/api/projects/{pid}/runs').json() if x['type'] == 'correction_event']
    assert {'group_proposed', 'group_approved', 'group_revoked'} <= set(events)


def test_engine_patch_application_is_atomic():
    from app.workbook import patching
    from tests.conftest import make_xlsx
    src = make_xlsx()
    with pytest.raises(patching.PatchError):
        patching.apply(src, formulas={'Any!A2': '=A1*4', 'Any!Z99': '=1'})                 # second patch invalid -> nothing produced


# ------------------------------------------------------------------ semantic API lifecycle
def test_semantic_api_cache_decisions_stale_and_isolation(two_users, tmp_path):
    a, b = two_users
    p = tmp_path / 's.xlsx'; F.build(p, generic_irr=True)
    pid = create_project(a)['id']; sid = upload(a, pid, 's.xlsx', p.read_bytes()).json()['document']['id']
    base = f'/api/projects/{pid}/workbooks/{sid}'
    assert run(a, pid, f'{base}/analysis')['status'] == 'succeeded'
    r = run(a, pid, f'{base}/semantic', {})
    assert r['status'] == 'succeeded' and r['results']['ai_review']['applied'] is False                # no credentials in tests
    sem = a.get(f'{base}/semantic').json()
    assert sem['concepts']['equity_irr']['status'] == 'needs_confirmation'
    assert sem['concepts']['tariff']['status'] == 'auto_resolved' and 'Inputs!C5' in sem['mappings']['inputs']
    assert a.post(f'{base}/semantic', json={}).json()['cached'] is True                               # unchanged version: not rerun
    # user decisions: confirm equity IRR (Summary!C5), reject an output mis-pick, constant refused for an output concept
    assert a.post(f'{base}/semantic/concepts/equity_irr', json={'action': 'confirm', 'cell': 'Inputs!C5'}).status_code == 422
    d = a.post(f'{base}/semantic/concepts/equity_irr', json={'action': 'confirm', 'cell': 'Summary!C5'}).json()
    assert d['concept']['status'] == 'confirmed' and 'Summary!C5' in d['mappings']['outputs']
    a.post(f'{base}/semantic/concepts/project_irr', json={'action': 'confirm', 'cell': 'Summary!C4'})
    r2 = run(a, pid, f'{base}/semantic', {'force': True})                                              # rerun keeps user decisions
    assert r2['results']['concepts']['equity_irr']['status'] == 'confirmed'
    assert r2['results']['concepts']['equity_irr']['selected']['cell'] == 'Summary!C5'
    assert b.get(f'{base}/semantic').status_code == 404
    assert b.post(f'{base}/semantic/concepts/tariff', json={'action': 'reject'}).status_code == 404
    upload(a, pid, 's2.xlsx', p.read_bytes())                                                          # new version invalidates
    assert a.get(f'{base}').json()['status'] == 'stale'
