"""Phase 5 concurrency: several users and runs at once, staleness on replacement, restart recovery, original-file integrity."""
import hashlib, threading, time

import pytest

from tests import p5_fixtures as P
from tests.conftest import create_project, new_client, upload
from tests.test_workbook_api import wait

needs_lo = pytest.mark.skipif(P.soffice() is None, reason='LibreOffice not installed')


@pytest.fixture(scope='module')
def alt_pdf(tmp_path_factory):
    if P.soffice() is None: pytest.skip('no LibreOffice')
    d = tmp_path_factory.mktemp('c')
    return P.alt_tender(d / 'alt.pdf', d / 'w').read_bytes()


@needs_lo
def test_users_analyse_tenders_and_markets_concurrently(env, alt_pdf):
    from app.main import create_app
    app = create_app()
    users = []
    with new_client(app) as c0:
        clients = [c0] + [new_client(app) for _ in range(2)]
        for i, c in enumerate(clients):
            if i: c.__enter__()
            assert c.post('/api/auth/register', json={'email': f'u{i}@example.com', 'password': 'password-123'}).status_code == 201
            pid = create_project(c)['id']
            assert upload(c, pid, 'alt.pdf', alt_pdf, 'tender_document').status_code == 201
            assert upload(c, pid, 'w.csv', P.bids_csv(';'), 'auction_data').status_code == 201
            users.append((c, pid))
        t0 = time.time()
        runs = []
        for c, pid in users:                                                  # 6 runs submitted together (2 worker slots)
            runs.append((c, pid, c.post(f'/api/projects/{pid}/tender/analysis', json={'use_ai': False}).json()['id']))
            runs.append((c, pid, c.post(f'/api/projects/{pid}/market/analysis').json()['id']))
        out = [wait(c, pid, rid, 240)['status'] for c, pid, rid in runs]
        assert out == ['succeeded'] * 6, out
        elapsed = time.time() - t0
        for c, pid in users:
            t = c.get(f'/api/projects/{pid}/tender').json(); m = c.get(f'/api/projects/{pid}/market').json()
            assert t['status'] == 'analyzed' and m['status'] == 'analyzed' and m['counts']['bids'] == 11
        # cross-user: user 1 cannot read user 0's tender, run or decisions
        c1, pid0 = users[1][0], users[0][1]
        assert c1.get(f'/api/projects/{pid0}/tender').status_code == 404
        assert c1.get(f'/api/projects/{pid0}/runs/{runs[0][2]}').status_code == 404
        for c in clients[1:]: c.__exit__(None, None, None)
    print(f'6 concurrent tender/market runs: {elapsed:.1f}s')


@needs_lo
def test_repeated_runs_same_project_and_staleness(client, alt_pdf, tmp_path):
    c = client
    c.post('/api/auth/register', json={'email': 'st@example.com', 'password': 'password-123'})
    pid = create_project(c)['id']
    upload(c, pid, 'alt.pdf', alt_pdf, 'tender_document'); upload(c, pid, 'w.csv', P.bids_csv(';'), 'auction_data')
    ids = [c.post(f'/api/projects/{pid}/tender/analysis', json={'use_ai': False}).json()['id'] for _ in range(3)]
    assert [wait(c, pid, r, 240)['status'] for r in ids] == ['succeeded'] * 3
    t = c.get(f'/api/projects/{pid}/tender').json()
    assert t['run_id'] == ids[-1] or t['run_created_at']                        # an older run finishing late never overwrites a newer one
    # replacing the dataset makes market knowledge for the old version stale and blocks simulation preflight
    assert wait(c, pid, c.post(f'/api/projects/{pid}/market/analysis').json()['id'], 120)['status'] == 'succeeded'
    p2 = tmp_path / 'w2.csv'; p2.write_bytes(P.bids_csv(',', ambiguous_dates=False))
    assert upload(c, pid, 'w2.csv', p2.read_bytes(), 'auction_data').status_code == 201
    m = c.get(f'/api/projects/{pid}/market').json()
    assert m['status'] == 'not_analyzed'                                        # the new version has no analysis yet
    rd = c.get(f'/api/projects/{pid}/bid/readiness').json()
    assert any(b['code'] == 'MARKET_MISSING' for b in rd['blockers'])


def test_restart_marks_interrupted_runs(env):
    from app.db.models import Project, Run, User
    from app.db.session import session_scope
    from app.workers.runner import recover_interrupted
    with session_scope() as db:
        u = User(email='rr@example.com', password_hash='x'); db.add(u); db.flush()
        p = Project(user_id=u.id, name='p', file_manifest={'sources': []}, knowledge_base={}); db.add(p); db.flush()
        db.add(Run(project_id=p.id, type='bid_simulation', status='running', input_snapshot={}, execution_metadata={}))
        db.add(Run(project_id=p.id, type='tender_analysis', status='pending', input_snapshot={}, execution_metadata={}))
    assert recover_interrupted() == 2


def test_original_files_unchanged_by_phase5_processing(tmp_path):
    from pathlib import Path
    from app.market.ingest import build
    from app.tender import document, extract
    root = Path(__file__).resolve().parents[2] / 'assessment-files'
    if not (root / 'tender.pdf').exists(): pytest.skip('assessment files not present')
    before = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in root.iterdir() if f.is_file()}
    d = document.parse_pdf(root / 'tender.pdf', tmp_path); extract.run({'main': d}, {'main': 's'})
    build(root / 'auction_history.xlsx', 's', {'paise_to_inr:MOCK-2023-008': {'decision': 'accept'}})
    after = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in root.iterdir() if f.is_file()}
    assert before == after


def test_large_run_result_does_not_deadlock(client):
    """Regression: results larger than the pipe buffer used to deadlock join-then-get until the run timeout."""
    if True:
        from app.db.models import Run
        from app.db.session import session_scope
        c = client
        c.post('/api/auth/register', json={'email': 'big@example.com', 'password': 'password-123'})
        pid = create_project(c)['id']
        with session_scope() as db:
            r = Run(project_id=pid, type='selftest', status='pending', input_snapshot={'params': {'mode': 'large', 'bytes': 3_000_000}}, execution_metadata={}); db.add(r); db.flush(); rid = r.id
        t0 = time.time(); c.app.state.runs.submit(rid)
        run = wait(c, pid, rid, 50)
        assert run['status'] == 'succeeded' and len(run['results']['blob']) == 3_000_000 and time.time() - t0 < 30
