"""LibreOffice-backed calculation tests. Expected values come from INDEPENDENT references (tests/reference_models.py for the
supplied workbook; spikes/phase-1 reference values for the independent W1 model), never from the engine under test.
Skipped if LibreOffice is not installed. The supplied workbook test is skipped if assessment-files/ is absent."""
import hashlib, json, subprocess, time
from pathlib import Path

import pytest

from app.calc import libreoffice as lo
from tests import reference_models as ref
from tests import wbfactory
from tests.conftest import create_project, upload
from tests.test_workbook_api import wait

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / 'assessment-files' / 'bid_model.xlsx'
P1 = ROOT / 'spikes' / 'phase-1' / 'fixtures'
pytestmark = pytest.mark.skipif(lo.find_soffice() is None, reason='LibreOffice not installed')


@pytest.fixture
def calc(client):
    st = lo.self_check(); assert st['available'], st
    lo.set_state(**st)
    client.post('/api/auth/register', json={'email': 'calc@example.com', 'password': 'password-123'})
    yield client
    lo.set_state(status='disabled', available=False)


def setup_wb(c, data, name, inputs=(), outputs=()):
    pid = create_project(c)['id']
    sid = upload(c, pid, name, data).json()['document']['id']
    base = f'/api/projects/{pid}/workbooks/{sid}'
    assert wait(c, pid, c.post(f'{base}/analysis').json()['id'])['status'] == 'succeeded'
    for cell in inputs: assert c.post(f'{base}/mappings', json={'kind': 'input', 'cell': cell}).status_code == 200
    for cell in outputs: assert c.post(f'{base}/mappings', json={'kind': 'output', 'cell': cell}).status_code == 200
    return pid, sid, base


def run(c, pid, url, body=None, timeout=120):
    r = c.post(url, json=body) if body is not None else c.post(url)
    assert r.status_code == 202, r.text
    return wait(c, pid, r.json()['id'], timeout)


def close(a, b, tol=1e-9):
    return abs(a - b) <= max(tol, 1e-7 * abs(b))


# ------------------------------------------------------------------ supplied workbook as a regression fixture
@pytest.mark.skipif(not SAMPLE.exists(), reason='assessment files not present (git-ignored)')
def test_sample_baseline_scenarios_goalseek_corrections(calc, env):
    c = calc
    IN = ['Inputs!C12', 'Inputs!C6', 'Inputs!C21', 'Inputs!C20', 'Scenarios!E5']
    OUT = ['Returns!C8', 'Returns!C9', 'Returns!C10']
    pid, sid, base = setup_wb(c, SAMPLE.read_bytes(), 'bid_model.xlsx', IN, OUT)
    b = run(c, pid, f'{base}/baseline')
    assert b['status'] == 'succeeded' and b['results']['verification'] == 'verified_against_cache', b['results']['counts']
    assert b['results']['counts']['recalculated_cache_mismatch'] == 0 and b['results']['counts']['fresh_errors'] == 0
    r0 = ref.sample()
    # batch: tariff, capacity, financing, capex — each scenario independent of the others
    batch = {'outputs': OUT, 'scenarios': [
        {'id': 'tariff_2.70', 'inputs': {'Inputs!C12': {'value': 2.70}}},
        {'id': 'base_again', 'inputs': {'Inputs!C12': {'value': 2.62}}},
        {'id': 'capacity_100', 'inputs': {'Inputs!C6': {'value': 100}}},
        {'id': 'interest_10.25', 'inputs': {'Inputs!C21': {'value': 10.25}}},
        {'id': 'debt_60', 'inputs': {'Inputs!C20': {'value': 0.60}}},
        {'id': 'capex_x1.10', 'inputs': {'Scenarios!E5': {'value': 1.10}}}]}
    res = run(c, pid, f'{base}/scenarios/batch', batch)
    assert res['status'] == 'succeeded'
    got = {s['id']: s['outputs']['Returns!C8'] for s in res['results']['scenarios']}
    exp = {'tariff_2.70': ref.sample(tariff=2.70)['eirr'], 'base_again': r0['eirr'], 'capacity_100': ref.sample(mw=100)['eirr'],
           'interest_10.25': ref.sample(rate=0.1025)['eirr'], 'debt_60': ref.sample(debt=0.60)['eirr'], 'capex_x1.10': ref.sample(capex_mult=1.10)['eirr']}
    for k in exp: assert close(got[k], exp[k]), (k, got[k], exp[k])
    base_row = next(s for s in res['results']['scenarios'] if s['id'] == 'base_again')
    assert close(base_row['outputs']['Returns!C9'], r0['pirr_wb']) and close(base_row['outputs']['Returns!C10'], r0['mindscr'])
    assert abs(base_row['deltas']['Returns!C8']) < 1e-12 and base_row['verification'] == 'recalculated_no_cache'
    # unit representation: 9.25 stored as whole-number percent; percent_points keeps it as entered
    one = run(c, pid, f'{base}/scenarios', {'inputs': {'Inputs!C21': {'value': 10.25, 'representation': 'percent_points'}}, 'outputs': OUT})
    assert close(one['results']['scenarios'][0]['outputs']['Returns!C8'], exp['interest_10.25'])
    # goal seek: tariff for 14% equity IRR (expectation from the independent model; ~2.6039)
    gs = run(c, pid, f'{base}/goal-seek', {'input': 'Inputs!C12', 'output': 'Returns!C8', 'target': 0.14, 'lower': 2.0, 'upper': 3.5, 'tolerance': 1e-7})
    t_exp = ref.solve(lambda t: ref.sample(tariff=t)['eirr'], 0.14)
    g = gs['results']
    assert g['outcome'] == 'converged' and abs(g['solution'] - t_exp) < 5e-5 and abs(g['residual']) <= 1e-7, g
    assert g['iterations'] <= 60 and g['monotonic_on_grid'] is True
    unreach = run(c, pid, f'{base}/goal-seek', {'input': 'Inputs!C12', 'output': 'Returns!C8', 'target': 0.99, 'lower': 2.0, 'upper': 3.5})
    assert unreach['results']['outcome'] == 'unreachable' and 'solution' not in unreach['results']
    # corrections: year-6 O&M + insurance wired into every O&M cell, as explicit approved patches (test fixture, not app logic)
    cells = c.get(f'{base}/cells', params={'sheet': 'CashFlow', 'range': 'D10:AB10'}).json()['cells']
    for x in cells:
        col = ''.join(ch for ch in x['cell'] if ch.isalpha())
        item = c.post(f'{base}/corrections', json={
            'cell': f"CashFlow!{x['cell']}", 'kind': 'formula', 'reason': 'insurance + year-6 O&M pattern',
            'proposed': f'=-Inputs!$C$6*Inputs!$C$26*(1+Inputs!$C$27)^({col}4-1)/100-Inputs!$C$18*Inputs!$C$28',
            'expected_original': x.get('f') or x.get('v')}).json()
        assert c.post(f"{base}/corrections/{item['patch']['id']}/decision", json={'decision': 'approve'}).status_code == 200
    cmp_ = run(c, pid, f'{base}/compare', {'outputs': OUT})
    imp = cmp_['results']['impact']['Returns!C8']
    assert close(imp['original'], r0['eirr']) and close(imp['corrected'], ref.sample(insurance=0.0025, om_y6_override=None)['eirr'])
    gs2 = run(c, pid, f'{base}/goal-seek', {'input': 'Inputs!C12', 'output': 'Returns!C8', 'target': 0.14, 'lower': 2.0, 'upper': 3.5,
                                             'tolerance': 1e-7, 'view': 'corrected'})
    t2 = ref.solve(lambda t: ref.sample(tariff=t, insurance=0.0025, om_y6_override=None)['eirr'], 0.14)
    assert abs(gs2['results']['solution'] - t2) < 5e-5 and len(gs2['results']['applied_corrections']) == 25, gs2['results']
    # original untouched
    stored = next(env.rglob(f"{sid.replace('-', '')}.xlsx"))
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == hashlib.sha256(SAMPLE.read_bytes()).hexdigest()


# ------------------------------------------------------------------ independent model (Phase 1 W1, references from reference.py)
def test_independent_model_scenarios_and_goal_seek(calc):
    exp = json.loads((P1 / 'expected.json').read_text())['W1_base.xlsx']
    c = calc
    pid, sid, base = setup_wb(c, (P1 / 'generated' / 'W1_base.xlsx').read_bytes(), 'w1.xlsx', ['Assumptions!F4'], ['Results!B10', 'Results!B11'])
    b = run(c, pid, f'{base}/baseline')
    assert b['results']['verification'] == 'recalculated_no_cache'                         # file has no saved values: never "verified"
    sc = exp['scenarios'][0]
    res = run(c, pid, f'{base}/scenarios', {'inputs': {'Assumptions!F4': {'value': 2.80}}, 'outputs': ['Results!B10', 'Results!B11']})
    o = res['results']['scenarios'][0]['outputs']
    assert close(o['Results!B10'], sc['expected']['Results!B10']) and close(o['Results!B11'], sc['expected']['Results!B11'])
    g = run(c, pid, f'{base}/goal-seek', {'input': 'Assumptions!F4', 'output': 'Results!B10', 'target': 0.14, 'lower': 2.0, 'upper': 4.0})['results']
    assert g['outcome'] == 'converged' and abs(g['solution'] - exp['goal_seek']['expected']) < 5e-5


# ------------------------------------------------------------------ cache conditions, errors, invalid input, isolation
def test_stale_cache_blocks_until_acknowledged_and_stays_unverified(calc):
    c = calc
    pid, sid, base = setup_wb(c, (P1 / 'generated' / 'W6_cache_stale.xlsx').read_bytes(), 'stale.xlsx', ['Inputs!C12'], ['Returns!C8'])
    b = run(c, pid, f'{base}/baseline')['results']
    assert b['verification'] == 'recalculated_cache_mismatch' and b['mismatch_count'] > 0
    v = c.get(f'{base}/baseline/values', params={'cells': 'Returns!C8'}).json()['values'][0]
    assert v['verification'] == 'recalculated_cache_mismatch' and close(v['fresh'], ref.sample(tariff=2.75)['eirr'])
    assert close(v['saved'], ref.sample(tariff=2.62)['eirr'])                               # both values preserved with provenance
    r = c.post(f'{base}/scenarios', json={'inputs': {'Inputs!C12': {'value': 2.8}}, 'outputs': ['Returns!C8']})
    assert r.status_code == 409 and r.json()['error']['code'] == 'CACHE_MISMATCH'
    ack = c.post(f'{base}/baseline/acknowledge').json()
    assert ack['display_verification'] == 'acknowledged_unverified' and ack['verification'] == 'recalculated_cache_mismatch'
    assert c.get(f'{base}/baseline/values', params={'cells': 'Returns!C8'}).json()['values'][0]['verification'] == 'acknowledged_unverified'
    run_ = run(c, pid, f'{base}/scenarios', {'inputs': {'Inputs!C12': {'value': 2.8}}, 'outputs': ['Returns!C8']})
    assert run_['input_snapshot']['params']['baseline_verification'] == 'acknowledged_unverified'


def test_fresh_errors_and_invalid_inputs(calc, tmp_path):
    c = calc
    p = tmp_path / 'e.xlsx'; key, meta = wbfactory.build(p, defects=('div0',))
    pid, sid, base = setup_wb(c, p.read_bytes(), 'e.xlsx', ['Drivers!C6'], [meta['irr_cell']])
    b = run(c, pid, f'{base}/baseline')['results']
    assert b['counts']['fresh_errors'] >= 1
    assert any(i['category'] == 'model_health.formula_errors' and i['evidence'].get('provenance') == 'fresh'
               and i['references'][0]['cell'] == 'B8' for i in b['issues'])
    for body, code in [({'inputs': {'Calc!D5': {'value': 1}}, 'outputs': [meta['irr_cell']]}, 409),         # not a confirmed input
                       ({'inputs': {'Drivers!C6': {'value': 'abc'}}, 'outputs': [meta['irr_cell']]}, 422),
                       ({'inputs': {'Drivers!C6': {'value': 90}}, 'outputs': ['Drivers!C6']}, 422),        # output not a formula
                       ({'inputs': {'Nope!A1': {'value': 1}}, 'outputs': [meta['irr_cell']]}, 422),
                       ({'inputs': {'Drivers!C6': {'value': 90, 'representation': 'percent_points'}}, 'outputs': [meta['irr_cell']]}, 422)]:
        r = c.post(f'{base}/scenarios', json=body); assert r.status_code == code, (body, r.text)


def test_concurrent_scenarios_and_timeout_cleanup(calc, tmp_path, env):
    c = calc
    p = tmp_path / 'm.xlsx'; key, meta = wbfactory.build(p)
    pid, sid, base = setup_wb(c, p.read_bytes(), 'm.xlsx', ['Drivers!C6'], [meta['npv_cell']])
    run(c, pid, f'{base}/baseline')
    ids = [c.post(f'{base}/scenarios', json={'inputs': {'Drivers!C6': {'value': v}}, 'outputs': [meta['npv_cell']]}).json()['id'] for v in (60, 80, 100)]
    vals = [wait(c, pid, i)['results']['scenarios'][0]['outputs'][meta['npv_cell']] for i in ids]
    assert vals[0] < vals[1] < vals[2]                                                    # each run used its own inputs
    seq = run(c, pid, f'{base}/scenarios', {'inputs': {'Drivers!C6': {'value': 60}}, 'outputs': [meta['npv_cell']]})
    assert close(seq['results']['scenarios'][0]['outputs'][meta['npv_cell']], vals[0])   # same as when run concurrently
    c.app.state.runs.timeout = 0.5                                                     # shorter than one LibreOffice batch
    r = c.post(f'{base}/goal-seek', json={'input': 'Drivers!C6', 'output': meta['npv_cell'], 'target': 0, 'lower': 10, 'upper': 500})
    t = wait(c, pid, r.json()['id'])
    assert t['status'] == 'failed' and t['error']['code'] == 'RUN_TIMEOUT'
    c.app.state.runs.timeout = 60
    assert not list((env / 'users').rglob('runs/*/tmp'))
    time.sleep(1.0)
    left = subprocess.run(['pgrep', '-f', 'lo-profile'], capture_output=True, text=True).stdout.strip()
    assert left == '', f'orphan LibreOffice processes: {left}'
