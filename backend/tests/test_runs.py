import time
from datetime import datetime

import pytest

from app.db.models import Project, Run, User
from app.db.session import session_scope
from app.workers.runner import recover_interrupted
from tests.conftest import create_project


def wait(c, pid, rid, timeout=60):
    t = time.time()
    while time.time() - t < timeout:
        r = c.get(f'/api/projects/{pid}/runs/{rid}').json()
        if r['status'] not in ('pending', 'running'): return r
        time.sleep(0.2)
    raise AssertionError('run did not finish')


@pytest.fixture
def ctx(client):
    client.post('/api/auth/register', json={'email': 'r@example.com', 'password': 'password-123'})
    return client, create_project(client)['id']


def test_success_failure_blocked(ctx, env):
    c, pid = ctx
    ok = wait(c, pid, c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'values': [2, 3.5]}}).json()['id'])
    assert ok['status'] == 'succeeded' and ok['results']['sum'] == 5.5 and ok['error'] is None
    bad = wait(c, pid, c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'fail'}}).json()['id'])
    assert bad['status'] == 'failed' and bad['error']['code'] == 'INTERNAL' and bad['results'] is None
    assert 'Traceback' not in str(bad)
    blk = wait(c, pid, c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'block'}}).json()['id'])
    assert blk['status'] == 'blocked' and blk['results']['blocking_issues']
    assert not list(env.rglob('scratch.txt')) and not list((env / 'users').rglob('runs/*/tmp'))     # temp dirs cleaned


def test_unregistered_job_types_rejected(ctx):
    c, pid = ctx
    for body in ({'type': 'shell', 'params': {}}, {'type': 'selftest', 'params': {'cmd': 'rm -rf /'}}):
        r = c.post(f'/api/projects/{pid}/runs', json=body); assert r.status_code == 422


def test_timeout(ctx, env, monkeypatch):
    c, pid = ctx
    c.app.state.runs.timeout = 1.0
    r = wait(c, pid, c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'sleep', 'seconds': 30}}).json()['id'])
    assert r['status'] == 'failed' and r['error']['code'] == 'RUN_TIMEOUT' and r['execution_metadata']['duration_ms'] < 10_000
    assert not list((env / 'users').rglob('runs/*/tmp'))


def test_worker_limit_and_simultaneous_submissions(ctx):
    c, pid = ctx
    ids = [c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'sleep', 'seconds': 1.0, 'tag': str(i)}}).json()['id'] for i in range(5)]
    runs = [wait(c, pid, i) for i in ids]
    assert all(r['status'] == 'succeeded' for r in runs)
    spans = [(datetime.fromisoformat(r['execution_metadata']['started_at']), datetime.fromisoformat(r['execution_metadata']['finished_at'])) for r in runs]
    max_overlap = max(sum(1 for s, e in spans if s <= t < e) for t, _ in spans)
    assert max_overlap <= 2                                      # default PERCOLLATE_CALC_WORKERS=2
    assert sorted(r['results']['echo_tag'] for r in runs) == ['0', '1', '2', '3', '4']   # each result stays with its run


def test_run_ownership(two_users):
    a, b = two_users
    pa = create_project(a)
    rid = a.post(f"/api/projects/{pa['id']}/runs", json={'type': 'selftest'}).json()['id']
    wait(a, pa['id'], rid)
    assert b.get(f"/api/projects/{pa['id']}/runs/{rid}").status_code == 404


def test_restart_recovery(env):
    with session_scope() as db:
        u = User(email='z@x.io', password_hash='h'); db.add(u); db.flush()
        p = Project(user_id=u.id, name='p', file_manifest={}, knowledge_base={}); db.add(p); db.flush()
        for st in ('pending', 'running', 'succeeded'):
            db.add(Run(project_id=p.id, type='selftest', status=st, input_snapshot={}, execution_metadata={}))
    assert recover_interrupted() == 2
    with session_scope() as db:
        st = sorted((r.status, (r.error or {}).get('code')) for r in db.query(Run))
    assert st == [('failed', 'RUN_INTERRUPTED'), ('failed', 'RUN_INTERRUPTED'), ('succeeded', None)]


def test_input_snapshot_is_independent(ctx):
    c, pid = ctx
    r1 = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'values': [1]}}).json()
    r2 = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'values': [9]}}).json()
    assert r1['id'] != r2['id'] and r1['input_snapshot']['params']['values'] == [1] and r2['input_snapshot']['params']['values'] == [9]
    assert wait(c, pid, r1['id'])['results']['sum'] == 1 and wait(c, pid, r2['id'])['results']['sum'] == 9


def test_diagnostic_job_disabled_by_default(env, monkeypatch):
    monkeypatch.delenv('PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS')
    from tests.conftest import _clear_caches
    _clear_caches()
    from fastapi.testclient import TestClient
    from app.main import create_app
    from tests.conftest import CSRF
    with TestClient(create_app(), headers=CSRF) as c:
        c.post('/api/auth/register', json={'email': 'd@example.com', 'password': 'password-123'})
        pid = create_project(c)['id']
        r = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest'})
        assert r.status_code == 422 and 'disabled' in r.json()['error']['message']


def test_summary_listing_omits_inputs_and_results(ctx):
    """The bid journey follows its automatic analyses with ?summary=true: status, type and source only (no snapshots, no results)."""
    c, pid = ctx
    rid = wait(c, pid, c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'values': [1, 2]}}).json()['id'])['id']
    full = c.get(f'/api/projects/{pid}/runs').json()
    assert full[0]['results']['sum'] == 3 and full[0]['input_snapshot']     # the default listing is unchanged
    rows = c.get(f'/api/projects/{pid}/runs?summary=true').json()
    assert [r['id'] for r in rows] == [rid]
    assert set(rows[0]) == {'id', 'type', 'status', 'source_id', 'error', 'created_at', 'updated_at'}
    assert rows[0]['status'] == 'succeeded' and rows[0]['type'] == 'selftest' and rows[0]['source_id'] is None
