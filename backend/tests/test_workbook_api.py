"""Workbook API without LibreOffice: analysis lifecycle, inspection, dependencies, issues, mappings, corrections,
ownership, stale-on-replace, and calculation blocked safely when the engine is unavailable."""
import time
from pathlib import Path

import pytest

from tests import wbfactory
from tests.conftest import create_project, upload

ALL = ('hardcode', 'truncated_range', 'disconnected', 'whole_percent', 'broken_ref')


def wait(c, pid, rid, t=60):
    t0 = time.time()
    while time.time() - t0 < t:
        r = c.get(f'/api/projects/{pid}/runs/{rid}').json()
        if r['status'] not in ('pending', 'running'): return r
        time.sleep(0.2)
    raise AssertionError('run did not finish')


def analysed(c, tmp_path, defects=ALL, name='model.xlsx'):
    p = tmp_path / name; key, meta = wbfactory.build(p, defects=defects)
    pid = create_project(c)['id']
    sid = upload(c, pid, name, p.read_bytes()).json()['document']['id']
    run = c.post(f'/api/projects/{pid}/workbooks/{sid}/analysis').json()
    assert wait(c, pid, run['id'])['status'] == 'succeeded'
    return pid, sid, key, meta


@pytest.fixture
def user(client):
    client.post('/api/auth/register', json={'email': 'w@example.com', 'password': 'password-123'})
    return client


def test_analysis_summary_inspection_dependencies_issues(user, tmp_path):
    c = user; pid, sid, key, meta = analysed(c, tmp_path)
    s = c.get(f'/api/projects/{pid}/workbooks/{sid}').json()
    assert s['status'] == 'analyzed' and s['capability'] == 'L1_structural' and s['summary']['totals']['sheets'] == 3
    assert s['summary']['coverage']['status'] == 'complete' and s['calculation']['engine_available'] is False
    assert [x['name'] for x in c.get(f'/api/projects/{pid}/workbooks/{sid}/sheets').json()] == ['Drivers', 'Calc', 'Summary']
    cells = c.get(f'/api/projects/{pid}/workbooks/{sid}/cells', params={'sheet': 'Calc', 'range': 'C3:E9'}).json()['cells']
    assert any(x['cell'] == 'D5' and x['f'].startswith('=') for x in cells)
    assert c.get(f'/api/projects/{pid}/workbooks/{sid}/cells', params={'sheet': 'Calc', 'range': 'A1:ZZ999'}).status_code == 422
    dep = c.get(f'/api/projects/{pid}/workbooks/{sid}/dependencies', params={'cell': meta['irr_cell'], 'direction': 'leaf_inputs'}).json()
    assert 'Drivers!C12' in {x['cell'] for x in dep['items']}                              # capex feeds IRR
    iss = c.get(f'/api/projects/{pid}/workbooks/{sid}/issues').json()
    cats = {(i['category'], f"{i['references'][0]['sheet']}!{i['references'][0]['cell']}") for i in iss['items']}
    for d, (cat, cell) in key.items(): assert (cat, cell) in cats, d
    run = c.get(f'/api/projects/{pid}/runs').json()[0]
    assert '/' not in str(run['input_snapshot']['source']['storage_ref']).replace('sources/', '')     # no filesystem paths exposed
    assert 'source_path' not in str(run)


def test_calculation_blocked_when_engine_unavailable(user, tmp_path):
    c = user; pid, sid, key, meta = analysed(c, tmp_path, defects=())
    r = c.post(f'/api/projects/{pid}/workbooks/{sid}/baseline')
    assert r.status_code == 503 and r.json()['error']['code'] == 'ENGINE_UNAVAILABLE'
    assert c.get(f'/api/projects/{pid}/workbooks/{sid}/issues').status_code == 200             # structural features still work


def test_mappings_validation(user, tmp_path):
    c = user; pid, sid, key, meta = analysed(c, tmp_path, defects=())
    base = f'/api/projects/{pid}/workbooks/{sid}/mappings'
    assert c.post(base, json={'kind': 'input', 'cell': 'Drivers!C6'}).status_code == 200
    assert c.post(base, json={'kind': 'input', 'cell': 'Calc!D5'}).json()['error']['code'] == 'INPUT_NOT_EDITABLE'
    assert c.post(base, json={'kind': 'output', 'cell': 'Drivers!C6'}).status_code == 422
    assert c.post(base, json={'kind': 'input', 'cell': 'Nope!A1'}).status_code == 422
    assert c.post(base, json={'kind': 'input', 'cell': 'garbage'}).status_code == 422
    m = c.post(base, json={'kind': 'output', 'cell': meta['irr_cell'], 'label': 'Equity IRR'}).json()
    assert meta['irr_cell'] in m['outputs'] and m['inputs']['Drivers!C6']['status'] == 'confirmed'


def test_corrections_require_approval_and_validate(user, tmp_path):
    c = user; pid, sid, key, meta = analysed(c, tmp_path, defects=('hardcode',))
    base = f'/api/projects/{pid}/workbooks/{sid}/corrections'
    cell = key['hardcode'][1]
    good = {'cell': cell, 'kind': 'formula', 'proposed': '=Drivers!$C$4*Drivers!$C$5*Drivers!$C$6*(1+Drivers!$C$7)^(I3-1)',
            'expected_original': 123.45, 'reason': 'restore series formula'}
    for bad, code in [({**good, 'expected_original': 999}, 409),
                      ({**good, 'proposed': '=WEBSERVICE("http://x")'}, 422),
                      ({**good, 'proposed': "='[other.xlsx]S'!A1"}, 422),
                      ({**good, 'proposed': '=cmd|\'/c calc\'!A1'}, 422),
                      ({**good, 'proposed': '=Missing!A1'}, 422),
                      ({**good, 'cell': 'Calc!ZZ99'}, 422)]:
        assert c.post(base, json=bad).status_code == code, bad
    item = c.post(base, json=good).json()
    cid = item['patch']['id']
    assert item['patch']['status'] == 'proposed' and item['patch']['applied'] is False and item['precondition'] == 123.45
    d = f'{base}/{cid}/decision'
    assert c.post(d, json={'decision': 'revert'}).status_code == 409                       # cannot revert what is not approved
    assert c.post(d, json={'decision': 'approve'}).json()['patch']['applied'] is True
    assert c.post(d, json={'decision': 'approve'}).status_code == 409
    r = c.post(d, json={'decision': 'revert'}).json()['patch']
    assert r['status'] == 'reverted' and r['applied'] is False and r['reverted_at']
    events = [x for x in c.get(f'/api/projects/{pid}/runs').json() if x['type'] == 'correction_event']
    assert [e['input_snapshot']['action'] for e in events][::-1] == ['proposed', 'approve', 'revert']


def test_cross_user_isolation_for_workbook_routes(two_users, tmp_path):
    a, b = two_users
    pid, sid, key, meta = analysed(a, tmp_path, defects=('hardcode',))
    item = a.post(f'/api/projects/{pid}/workbooks/{sid}/corrections', json={
        'cell': key['hardcode'][1], 'kind': 'value', 'proposed': 1.0, 'expected_original': 123.45, 'reason': 'x test'}).json()
    pb = create_project(b)['id']
    base_a = f'/api/projects/{pid}/workbooks/{sid}'
    for m, url, body in [('get', base_a, None), ('get', f'{base_a}/issues', None), ('get', f'{base_a}/cells?sheet=Calc', None),
                         ('get', f'{base_a}/dependencies?cell=Calc!D5', None), ('post', f'{base_a}/analysis', None),
                         ('post', f'{base_a}/baseline', None), ('post', f'{base_a}/mappings', {'kind': 'input', 'cell': 'Drivers!C6'}),
                         ('post', f'{base_a}/scenarios', {'inputs': {}, 'outputs': ['Summary!B3']}),
                         ('post', f'{base_a}/corrections/{item["patch"]["id"]}/decision', {'decision': 'approve'}),
                         ('get', f'/api/projects/{pb}/workbooks/{sid}', None)]:
        r = getattr(b, m)(url, **({'json': body} if body is not None else {}))
        assert r.status_code == 404, (url, r.status_code)
    assert a.get(f'{base_a}').json()['corrections'][0]['patch']['status'] == 'proposed'     # B's approval attempt had no effect


def test_source_replacement_marks_analysis_stale(user, tmp_path):
    c = user; pid, sid, key, meta = analysed(c, tmp_path, defects=())
    p2 = tmp_path / 'v2.xlsx'; wbfactory.build(p2, defects=('hardcode',))
    upload(c, pid, 'v2.xlsx', p2.read_bytes())
    s = c.get(f'/api/projects/{pid}/workbooks/{sid}').json()
    assert s['status'] == 'stale' and s['calculation']['active_version'] is False
    assert c.post(f'/api/projects/{pid}/workbooks/{sid}/mappings', json={'kind': 'input', 'cell': 'Drivers!C6'}).status_code == 409


def test_replacement_during_analysis_keeps_result_stale(user, tmp_path):
    c = user
    p = tmp_path / 'm.xlsx'; wbfactory.build(p)
    pid = create_project(c)['id']; sid = upload(c, pid, 'm.xlsx', p.read_bytes()).json()['document']['id']
    run = c.post(f'/api/projects/{pid}/workbooks/{sid}/analysis').json()
    upload(c, pid, 'm2.xlsx', p.read_bytes())                                               # replaced while analysis may be running
    assert wait(c, pid, run['id'])['status'] == 'succeeded'
    assert c.get(f'/api/projects/{pid}/workbooks/{sid}').json()['status'] == 'stale'
    assert c.get(f'/api/projects/{pid}/runs/{run["id"]}').json()['input_snapshot']['source']['source_id'] == sid


def test_non_workbook_source_rejected(user):
    c = user; pid = create_project(c)['id']
    from tests.conftest import PDF
    sid = upload(c, pid, 'r.pdf', PDF, 'tender_document').json()['document']['id']
    assert c.post(f'/api/projects/{pid}/workbooks/{sid}/analysis').json()['error']['code'] == 'UNSUPPORTED_FORMAT'


def test_external_reference_workbook_inspectable_but_not_calculable(user, tmp_path):
    from tests.conftest import make_xlsx
    c = user; pid = create_project(c)['id']
    sid = upload(c, pid, 'ext.xlsx', make_xlsx(formula="'[other.xlsx]Sheet1'!A1*2")).json()['document']['id']
    run = c.post(f'/api/projects/{pid}/workbooks/{sid}/analysis').json()
    assert wait(c, pid, run['id'])['status'] == 'succeeded'
    s = c.get(f'/api/projects/{pid}/workbooks/{sid}').json()
    assert 'baseline' in s['blocked_operations'] and s['calculation']['eligible'] is False
    assert any(i['category'] == 'model_health.external_reference' for i in c.get(f'/api/projects/{pid}/workbooks/{sid}/issues').json()['items'])
    from app.calc.libreoffice import set_state
    set_state(status='ok', available=True)                                                  # even with an engine, calc stays blocked
    try:
        assert c.post(f'/api/projects/{pid}/workbooks/{sid}/baseline').json()['error']['code'] == 'EXTERNAL_REFERENCE'
    finally:
        set_state(status='disabled', available=False)
