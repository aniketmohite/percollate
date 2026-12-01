"""Phase 6B regression tests: security, resource limits and operational reliability.

Each test reproduces a failure observed in the Phase 6B initial runs (docs/phase-6/6b/*_initial.json) or locks in a control that
the runs verified. Expected outcomes come from the Phase 0/1 failure contracts, not from the implementation."""
import io, json, os, sqlite3, stat, subprocess, sys, threading, time, uuid, zipfile, zlib
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.conftest import CSRF, create_project, make_xlsx, upload

BACKEND = Path(__file__).resolve().parents[1]


def wait(c, pid, rid, t=60):
    t0 = time.time()
    while time.time() - t0 < t:
        r = c.get(f'/api/projects/{pid}/runs/{rid}').json()
        if r['status'] not in ('pending', 'running'): return r
        time.sleep(0.1)
    raise AssertionError('run did not finish')


@pytest.fixture
def user(client):
    assert client.post('/api/auth/register', json={'email': 'p6b@example.com', 'password': 'phase6b-password'}).status_code == 201
    return client


# ------------------------------------------------------------------ S1a: every route, enumerated from the app
UNSAFE = {'POST', 'PUT', 'PATCH', 'DELETE'}
PUBLIC = {('GET', '/api/health'), ('GET', '/api/readiness'), ('POST', '/api/auth/register'), ('POST', '/api/auth/login')}


def _routes(app):
    for r in app.routes:
        for m in sorted(getattr(r, 'methods', None) or ()):
            if m != 'HEAD' and r.path.startswith('/api'): yield m, r.path


def test_every_route_requires_session_csrf_and_ownership(two_users):
    a, b = two_users
    pa = create_project(a, 'victim')['id']
    sa = upload(a, pa, 'm.xlsx', make_xlsx()).json()['document']['id']
    ids = {'project_id': pa, 'source_id': sa, 'run_id': uuid.uuid4().hex, 'auction_id': 'A1', 'page': '1', 'decision_id': 'x',
           'correction_id': uuid.uuid4().hex, 'group_id': uuid.uuid4().hex, 'concept_id': 'tariff'}
    anon = TestClient(a.app, headers=CSRF)
    nohdr = TestClient(a.app); nohdr.cookies = b.cookies
    routes = list(_routes(a.app))
    assert len(routes) >= 60
    for m, path in routes:
        p = path
        for k, v in ids.items(): p = p.replace('{' + k + '}', v)
        if (m, path) not in PUBLIC:
            assert anon.request(m, p).status_code == 401, (m, path)
        if m in UNSAFE:
            assert nohdr.request(m, p).status_code == 403, (m, path)
            assert b.request(m, p, headers={'Origin': 'https://evil.example'}).status_code == 403, (m, path)
        if '{project_id}' in path:
            st = b.request(m, p, json={}).status_code
            assert st in (404, 422), (m, path, st)                   # never 2xx, never 5xx; 422 = body validation (no data)
    assert a.get(f'/api/projects/{pa}').json()['name'] == 'victim'


# ------------------------------------------------------------------ S1c: package-level attacks rejected at upload
def test_xml_dtd_and_entities_rejected_at_upload(user):
    pid = create_project(user)['id']
    laughs = '<!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
    for part in ('xl/worksheets/sheet1.xml', 'xl/workbook.xml', 'xl/styles.xml'):
        body = ('<?xml version="1.0"?>' + laughs + '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>')
        r = upload(user, pid, 'x.xlsx', make_xlsx({part: body}))
        assert r.status_code == 422 and r.json()['error']['code'] == 'FILE_CORRUPT', (part, r.text)
        assert 'document type' in r.json()['error']['message'].lower()
    xxe = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/hosts">]><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>&e;</t></si></sst>'
    assert upload(user, pid, 'x.xlsx', make_xlsx({'xl/sharedStrings.xml': xxe})).status_code == 422


def test_duplicate_or_case_colliding_part_names_rejected(user):
    pid = create_project(user)['id']
    import warnings
    warnings.simplefilter('ignore')
    for second in ('xl/worksheets/sheet1.xml', 'XL/Worksheets/Sheet1.xml'):
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(make_xlsx())) as src, zipfile.ZipFile(buf, 'w') as z:
            for i in src.infolist(): z.writestr(i, src.read(i.filename))
            z.writestr(second, src.read('xl/worksheets/sheet1.xml').replace(b'A1*3', b'A1*1000'))
        r = upload(user, pid, 'x.xlsx', buf.getvalue())
        assert r.status_code == 422 and r.json()['error']['code'] == 'FILE_CORRUPT', r.text


def test_long_filename_keeps_its_extension(user):
    from app.storage.paths import display_filename
    assert display_filename('a' * 5000 + '.csv').endswith('.csv') and len(display_filename('a' * 5000 + '.csv')) <= 200
    pid = create_project(user)['id']
    r = upload(user, pid, 'b' * 3000 + '.csv', b'Tender,Bidder,Tariff\nT1,A,2.5\nT1,B,2.6\n', 'auction_data')
    assert r.status_code == 201, r.text


# ------------------------------------------------------------------ resource limits enforced before memory is committed
def test_workbook_cell_limit_checked_before_full_load(user, monkeypatch):
    from app.workbook import ingest
    from tests.p6b import fixtures as F
    data = F.package({'xl/worksheets/sheet1.xml': F.huge_cells_sheet(5000)})
    p = Path(os.environ['PERCOLLATE_DATA_DIR']).parent / 'big.xlsx'; p.write_bytes(data)
    called = []
    monkeypatch.setattr(ingest.openpyxl, 'load_workbook', lambda *a, **k: called.append(1) or (_ for _ in ()).throw(AssertionError('loaded')))
    with pytest.raises(ingest.LimitExceeded, match='more than 1000'):
        ingest.ingest(p, {'max_sheet_xml_bytes': 10 ** 9, 'max_sheets': 10, 'max_cells': 1000, 'max_formulas': 10 ** 6})
    assert not called


def test_pdf_decompression_bomb_is_bounded():
    from app.tender import document, pdfguard
    from tests.p6b import fixtures as F
    import tempfile
    d = Path(tempfile.mkdtemp()); p = d / 'bomb.pdf'; p.write_bytes(F.pdf_flate_bomb(64))
    with pytest.raises(ValueError, match='expands to more than 16 MB'):
        with pdfguard.bounded(per_stream_mb=16, per_document_mb=64):
            document.parse_pdf(p, d)
    ok = d / 'ok.pdf'; ok.write_bytes(F.pdf_text(['1. The total capacity is 500 MW.']))
    with pdfguard.bounded(per_stream_mb=16, per_document_mb=64):
        assert document.parse_pdf(ok, d)['characters'] > 10
    import pdfminer.pdftypes as pt, zlib as real
    assert pt.zlib is real                                              # shim removed afterwards


def test_tender_job_reports_bomb_as_limit_exceeded(user, monkeypatch):
    monkeypatch.setenv('PERCOLLATE_PDF_MAX_STREAM_MB', '16')
    from app.core.config import get_settings; get_settings.cache_clear()
    from tests.p6b import fixtures as F
    pid = create_project(user)['id']
    assert upload(user, pid, 't.pdf', F.pdf_text_then('bomb', bomb_mb=48), 'tender_document').status_code == 201
    r = wait(user, pid, user.post(f'/api/projects/{pid}/tender/analysis', json={'use_ai': False}).json()['id'])
    assert r['status'] == 'blocked'
    assert r['results']['blocking_issues'][0]['code'] == 'LIMIT_EXCEEDED' and 'MB' in r['results']['blocking_issues'][0]['message']


def test_render_resolution_is_capped_by_pixels():
    from app.tender.ocr import capped_dpi
    assert capped_dpi(595, 842, 300, 50_000_000) == 300                                   # A4 untouched
    d = capped_dpi(14400, 14400, 300, 50_000_000)                                       # 200-inch page
    assert d < 40 and (14400 / 72 * d) ** 2 <= 50_000_000
    assert capped_dpi(14400, 14400, 110, 12_000_000) * 14400 / 72 <= 3465


def test_run_memory_limit_stops_the_run(client, monkeypatch):
    monkeypatch.setenv('PERCOLLATE_RUN_MAX_MEMORY_MB', '300')
    from app.core.config import get_settings; get_settings.cache_clear()
    from app.main import create_app
    with TestClient(create_app(), headers=CSRF) as c:
        c.post('/api/auth/register', json={'email': 'mem@example.com', 'password': 'phase6b-password'})
        pid = create_project(c)['id']
        r = wait(c, pid, c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'allocate', 'seconds': 20, 'values': [700]}}).json()['id'])
        assert r['status'] == 'failed' and r['error']['code'] == 'LIMIT_EXCEEDED' and '300 MB' in r['error']['message']
        assert r['execution_metadata']['peak_rss_mb'] >= 300
        ok = wait(c, pid, c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest'}).json()['id'])
        assert ok['status'] == 'succeeded' and ok['execution_metadata']['peak_rss_mb'] < 300


# ------------------------------------------------------------------ S3: one server per data directory; crash cleanup
def test_second_server_on_same_data_dir_refuses_to_start(env):
    from app.core import datadir
    datadir.acquire(env); datadir.acquire(env); datadir.release(env)          # re-entrant inside one process
    code = ('import sys; from pathlib import Path; from app.core import datadir\n'
            'try:\n    datadir.acquire(Path(sys.argv[1])); print("ACQUIRED")\n'
            'except datadir.DataDirInUse as e:\n    print("REFUSED", e)\n')
    out = subprocess.run([sys.executable, '-c', code, str(env)], cwd=BACKEND, capture_output=True, text=True, timeout=60).stdout
    assert out.startswith('REFUSED') and 'PERCOLLATE_DATA_DIR' in out and str(os.getpid()) in out
    datadir.release(env)
    out = subprocess.run([sys.executable, '-c', code, str(env)], cwd=BACKEND, capture_output=True, text=True, timeout=60).stdout
    assert out.startswith('ACQUIRED')


def test_startup_kills_orphaned_engine_and_removes_temp_dirs(env):
    tmp = env / 'users' / ('a' * 32) / 'projects' / ('b' * 32) / 'runs' / ('c' * 32) / 'tmp'
    tmp.mkdir(parents=True)
    orphan = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)', str(tmp / 'lo-profile')], start_new_session=True)
    bystander = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'], start_new_session=True)
    (tmp / 'engine.pids').write_text(f'{orphan.pid}\n{bystander.pid}\n')            # the bystander's command does not match
    try:
        from app.main import create_app
        with TestClient(create_app(), headers=CSRF):
            pass
        assert orphan.wait(10) is not None
        assert bystander.poll() is None                                              # an unrelated (reused) pid is never killed
        assert not tmp.exists()
    finally:
        for p in (orphan, bystander):
            if p.poll() is None: p.kill()


def test_data_directory_and_originals_are_private(user, env):
    pid = create_project(user)['id']
    assert upload(user, pid, 'm.xlsx', make_xlsx()).status_code == 201
    assert stat.S_IMODE(env.stat().st_mode) == 0o700
    src = next(env.glob('users/*/projects/*/sources/*.xlsx'))
    assert stat.S_IMODE(src.stat().st_mode) == 0o400


# ------------------------------------------------------------------ storage failures are retryable, explained, and never lose runs
def test_database_lock_returns_503_and_runs_survive(client, env):
    c = client
    c.post('/api/auth/register', json={'email': 'lock@example.com', 'password': 'phase6b-password'})
    pid = create_project(c)['id']
    rid = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'sleep', 'seconds': 0.5}}).json()['id']
    db = sqlite3.connect(env / 'app.sqlite', timeout=1, isolation_level=None); db.execute('BEGIN EXCLUSIVE')
    try:
        r = c.post('/api/projects', json={'name': 'during lock'})
        assert r.status_code == 503 and r.json()['error']['code'] == 'STORAGE_UNAVAILABLE' and r.headers.get('retry-after')
        time.sleep(7)                                                            # the run finishes while the database is locked
    finally:
        db.execute('COMMIT'); db.close()
    run = wait(c, pid, rid, 90)
    assert run['status'] == 'succeeded', run                                     # retried, not lost or stuck


def test_transition_retries_until_database_is_free(env):
    from app.db.models import Project, Run, User
    from app.db.session import session_scope
    from app.workers.runner import transition
    with session_scope() as d:
        u = User(email='t@x.io', password_hash='h'); d.add(u); d.flush()
        p = Project(user_id=u.id, name='p', file_manifest={}, knowledge_base={}); d.add(p); d.flush()
        r = Run(project_id=p.id, type='selftest', status='pending', input_snapshot={}, execution_metadata={}); d.add(r); d.flush(); rid = r.id
    db = sqlite3.connect(env / 'app.sqlite', timeout=1, isolation_level=None, check_same_thread=False); db.execute('BEGIN EXCLUSIVE')
    threading.Timer(8, lambda: (db.execute('COMMIT'), db.close())).start()
    t0 = time.time()
    assert transition(rid, 'running') is True and time.time() - t0 >= 7


def test_unmigrated_database_and_full_disk_are_explained(client, env, monkeypatch):
    c = client
    from sqlalchemy.exc import OperationalError
    from app.api import auth as auth_api
    monkeypatch.setattr(auth_api, 'hash_password', lambda p: (_ for _ in ()).throw(OperationalError('INSERT', {}, sqlite3.OperationalError('no such table: users'))))
    r = c.post('/api/auth/register', json={'email': 'nm@example.com', 'password': 'phase6b-password'})
    assert r.status_code == 503 and r.json()['error']['code'] == 'STORAGE_UNAVAILABLE' and 'alembic upgrade head' in r.json()['error']['message']
    monkeypatch.undo()
    c.post('/api/auth/register', json={'email': 'full@example.com', 'password': 'phase6b-password'})
    pid = create_project(c)['id']
    import errno
    from app.services import uploads
    monkeypatch.setattr(uploads.os, 'fsync', lambda fd: (_ for _ in ()).throw(OSError(errno.ENOSPC, 'No space left on device')))
    r = upload(c, pid, 'm.xlsx', make_xlsx())
    assert r.status_code == 507 and r.json()['error']['code'] == 'STORAGE_FULL'
    assert not list(env.rglob('.incoming-*'))


# ------------------------------------------------------------------ error reporting: no internal detail, readable engine messages
def test_internal_run_errors_hide_details(user):
    pid = create_project(user)['id']
    r = wait(user, pid, user.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'fail'}}).json()['id'])
    assert r['status'] == 'failed' and r['error']['code'] == 'INTERNAL'
    assert 'detail' not in r['error'] and 'diagnostic failure requested' not in json.dumps(r)
    assert r['id'][:12] in r['error']['message']


def test_engine_messages_drop_library_noise():
    from app.calc.engine import engine_message
    raw = 'Fontconfig warning: no <cachedir> elements found.\nFontconfig warning: adding <cachedir>x</cachedir>\nError: source file could not be loaded\n'
    assert engine_message(raw, -9) == 'LibreOffice could not process the file: source file could not be loaded.'
    assert 'Fontconfig' not in engine_message('Fontconfig warning: x\n', -9) and 'exit code -9' in engine_message('Fontconfig warning: x\n', -9)


def test_csv_with_oversized_cell_and_row_limit_messages(user):
    pid = create_project(user)['id']
    big = b'Auction ID,Bidder,Tariff\nA1,' + b'X' * 2_000_000 + b',2.5\nA1,B,2.6\n'
    upload(user, pid, 'big.csv', big, 'auction_data')
    r = wait(user, pid, user.post(f'/api/projects/{pid}/market/analysis').json()['id'])
    assert r['status'] == 'blocked' and r['results']['blocking_issues'][0]['code'] == 'LIMIT_EXCEEDED'
    assert '1 MB' in r['results']['blocking_issues'][0]['message']
    from app.market.ingest import build
    from tests.p6b import fixtures as F
    p = Path(os.environ['PERCOLLATE_DATA_DIR']).parent / 'rows.csv'; p.write_bytes(F.csv_many_rows(260))
    with pytest.raises(ValueError, match='more than 200 rows'):
        build(p, 'x' * 32, {}, max_rows=200)


# ------------------------------------------------------------------ sign-in throttling, headers
def test_failed_sign_ins_are_throttled_per_account(client):
    from app.auth import throttle
    c = client                                                                    # a stranger's browser (no device cookie)
    c.post('/api/auth/register', json={'email': 'v@example.com', 'password': 'correct-horse-1'})
    c.cookies.clear()
    for i in range(5):
        assert c.post('/api/auth/login', json={'email': 'v@example.com', 'password': f'wrong-{i}-guess'}).status_code == 401
    r = c.post('/api/auth/login', json={'email': 'v@example.com', 'password': 'correct-horse-1'})
    assert r.status_code == 429 and r.json()['error']['code'] == 'RATE_LIMITED' and int(r.headers['retry-after']) >= 1
    for i in range(5): c.post('/api/auth/login', json={'email': 'nobody@example.com', 'password': f'wrong-{i}-guess'})
    assert c.post('/api/auth/login', json={'email': 'nobody@example.com', 'password': 'x' * 12}).status_code == 429   # no enumeration
    assert c.post('/api/auth/login', json={'email': 'other@example.com', 'password': 'whatever-12'}).status_code == 401  # other accounts unaffected
    for _ in range(20):                                                           # attempts while locked are not counted: no self-extension
        c.post('/api/auth/login', json={'email': 'v@example.com', 'password': 'wrong-again-x'})
    assert throttle._state['acct:v@example.com']['n'] == 5
    throttle._state['acct:v@example.com']['until'] = 0                       # window elapsed
    assert c.post('/api/auth/login', json={'email': 'v@example.com', 'password': 'correct-horse-1'}).status_code == 200


def test_attacker_cannot_lock_out_a_known_browser(two_users):
    from app.auth import throttle
    owner, _ = two_users                                                    # alice registered with this browser: it has a device cookie
    owner.post('/api/auth/logout')
    stranger = TestClient(owner.app, headers=CSRF)
    for i in range(40):                                                     # sustained guessing from elsewhere
        throttle._state.get('acct:alice@example.com', {}).update(until=0)  # (fast-forward each lock window)
        stranger.post('/api/auth/login', json={'email': 'alice@example.com', 'password': f'guess-{i:03d}-x'})
    assert stranger.post('/api/auth/login', json={'email': 'alice@example.com', 'password': 'alice-password-1'}).status_code == 429
    assert owner.post('/api/auth/login', json={'email': 'alice@example.com', 'password': 'alice-password-1'}).status_code == 200
    bad = TestClient(owner.app, headers=CSRF); bad.cookies.set('percollate_device', 'forged.cookie', path='/api/auth')
    assert bad.post('/api/auth/login', json={'email': 'alice@example.com', 'password': 'alice-password-1'}).status_code == 429   # forged: still throttled
    assert max(throttle.MAX_LOCK_S, 0) <= 300                                # every lock is bounded


def test_security_headers_and_cors_methods(user):
    r = user.get('/api/projects')
    assert r.headers['cache-control'] == 'no-store' and r.headers['x-frame-options'] == 'DENY'
    assert r.headers['referrer-policy'] == 'no-referrer' and r.headers['x-content-type-options'] == 'nosniff'
    pre = user.options('/api/projects/x/bid/settings', headers={'Origin': 'http://localhost:5173', 'Access-Control-Request-Method': 'PUT'})
    assert 'PUT' in pre.headers.get('access-control-allow-methods', '')


# ------------------------------------------------------------------ LLM provider responses: total deadline and size cap
def _provider(handler, timeout=2.0, max_mb=1):
    from app.llm import ProviderConfig, build_provider
    from tests.llm_wire import resolver
    cfg = ProviderConfig(provider='openai_compatible', model='m', api_key='k', base_url='http://127.0.0.1:9/v1', trusted_endpoint=True,
                         timeout_s=timeout, max_response_bytes=max_mb << 20)
    return build_provider(cfg, transport=httpx.MockTransport(handler), resolver=resolver)


class _Slow(httpx.SyncByteStream):
    def __init__(self, chunks, delay): self.chunks, self.delay = chunks, delay
    def __iter__(self):
        for c in self.chunks: time.sleep(self.delay); yield c


def test_provider_response_total_deadline_and_size_cap():
    from app.llm import ChatRequest, LLMError, Message
    req = ChatRequest('s', [Message('user', 'q')], max_output_tokens=10)
    trickle = _provider(lambda r: httpx.Response(200, headers={'content-type': 'application/json'}, stream=_Slow([b' '] * 100, 0.1)), timeout=1.0)
    t0 = time.time()
    with pytest.raises(LLMError) as e: trickle.chat(req)
    assert e.value.code == 'LLM_TIMEOUT' and time.time() - t0 < 3
    huge = _provider(lambda r: httpx.Response(200, headers={'content-type': 'application/json'}, stream=_Slow([b'x' * (256 << 10)] * 40, 0)), max_mb=1)
    with pytest.raises(LLMError) as e: huge.chat(req)
    assert e.value.code == 'LLM_INVALID_OUTPUT' and 'MB' in e.value.message


# ------------------------------------------------------------------ Phase 6B continuation: streaming validation, aggregate API memory
def test_upload_scan_streams_worksheets_in_bounded_memory():
    import tracemalloc
    from app.services import uploads as U
    from tests.p6b import fixtures as F
    rows = ''.join(f'<row r="{r}"><c r="A{r}"><v>{r}</v></c><c r="B{r}"><f>A{r}+1</f><v>{r}</v></c></row>' for r in range(1, 400000))
    rows += '<row r="400000"><c r="A400000"><f>[1]Other!A1*2</f><v>1</v></c></row>'
    z = zipfile.ZipFile(io.BytesIO(F.package({'xl/worksheets/sheet1.xml': F.sheet_xml(rows)})))
    size = z.getinfo('xl/worksheets/sheet1.xml').file_size
    assert size > 30 << 20
    tracemalloc.start()
    found = U._external_formulas(z, 'xl/worksheets/sheet1.xml', 5)
    peak = tracemalloc.get_traced_memory()[1]; tracemalloc.stop()
    assert found == ['xl/worksheets/sheet1.xml: [1]Other!A1*2']                 # found at the very end, across chunk boundaries
    assert peak < 8 << 20, peak                                                 # never the whole part in memory
    assert U._declares_dtd(z, z.getinfo('xl/worksheets/sheet1.xml')) is False


def test_artefact_cache_is_bounded_by_size_and_concurrency(env, monkeypatch):
    monkeypatch.setenv('PERCOLLATE_API_CACHE_MB', '1'); monkeypatch.setenv('PERCOLLATE_API_HEAVY_LOADS', '2')
    from app.core.config import get_settings; get_settings.cache_clear()
    from app.core import artefacts
    artefacts.clear()
    for i in range(10): artefacts.get(('k', i), 300 << 10, lambda i=i: i)
    st = artefacts.stats(); assert st['cached_estimated_mb'] <= 1 and st['entries'] <= 3
    calls = []
    assert artefacts.get('big', 5 << 20, lambda: calls.append(1) or 'v') == 'v'
    assert artefacts.get('big', 5 << 20, lambda: calls.append(1) or 'v') == 'v' and len(calls) == 2     # too big to keep: not cached
    active, peak = [0], [0]
    def slow():
        active[0] += 1; peak[0] = max(peak[0], active[0]); time.sleep(0.3); active[0] -= 1; return 1
    ts = [threading.Thread(target=artefacts.get, args=(('c', i), 1, slow)) for i in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert peak[0] <= 2
    artefacts.clear()


# ------------------------------------------------------------------ provider deadlines cover retries, interrupted responses and streams
def test_retries_share_one_total_deadline():
    from app.llm import ChatRequest, LLMError, Message, call_with_retry
    req = ChatRequest('s', [Message('user', 'q')], max_output_tokens=10)
    p = _provider(lambda r: httpx.Response(200, headers={'content-type': 'application/json'}, stream=_Slow([b' '] * 100, 0.1)), timeout=1.0)
    t0 = time.time()
    with pytest.raises(LLMError) as e: call_with_retry(p, req, attempts=3)
    assert e.value.code == 'LLM_TIMEOUT' and time.time() - t0 < 2.6                # 2 x timeout, not 3 x timeout + backoff
    t0 = time.time()
    with pytest.raises(LLMError): call_with_retry(p, req, attempts=5, total_s=1.5)
    assert time.time() - t0 < 2.0


class _Cut(httpx.SyncByteStream):
    def __iter__(self):
        yield b'{"id":"c","choices":[{"index":0,"message":{"content":"'
        raise httpx.ReadError('connection reset by peer')


def test_interrupted_response_and_stream_fail_cleanly():
    from app.llm import ChatRequest, LLMError, Message
    req = ChatRequest('s', [Message('user', 'q')], max_output_tokens=10)
    p = _provider(lambda r: httpx.Response(200, headers={'content-type': 'application/json'}, stream=_Cut()))
    with pytest.raises(LLMError) as e: p.chat(req)
    assert e.value.code in ('LLM_CONNECTION_FAILED', 'LLM_LOCAL_UNAVAILABLE') and e.value.retryable is not None
    class _CutSSE(httpx.SyncByteStream):
        def __iter__(self):
            yield b'data: {"choices":[{"delta":{"content":"par"},"finish_reason":null}]}\n\n'
            raise httpx.ReadError('reset')
    s = _provider(lambda r: httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=_CutSSE()))
    with pytest.raises(LLMError) as e: list(s.stream(req))
    assert e.value.code in ('LLM_CONNECTION_FAILED', 'LLM_LOCAL_UNAVAILABLE')
    big = _provider(lambda r: httpx.Response(200, headers={'content-type': 'text/event-stream'},
                                             stream=_Slow([b'data: {"choices":[{"delta":{"content":"' + b'x' * 60000 + b'"}}]}\n\n'] * 40, 0)), max_mb=1)
    with pytest.raises(LLMError) as e: list(big.stream(req))
    assert e.value.code == 'LLM_INVALID_OUTPUT'
    slow = _provider(lambda r: httpx.Response(200, headers={'content-type': 'text/event-stream'},
                                              stream=_Slow([b'data: {"choices":[{"delta":{"content":"a"}}]}\n\n'] * 100, 0.1)), timeout=1.0)
    t0 = time.time()
    with pytest.raises(LLMError) as e: list(slow.stream(req))
    assert e.value.code == 'LLM_TIMEOUT' and time.time() - t0 < 2


# ------------------------------------------------------------------ device cookie: no forgery, no bypass, bounded
def test_device_cookie_cannot_be_forged_reused_or_bypass_throttling(two_users):
    from app.auth import security, throttle
    owner, _ = two_users
    real = next(c.value for c in owner.cookies.jar if c.name == 'percollate_device')
    assert security.read_device(real, 'alice@example.com')
    assert security.read_device(real, 'bob@example.com') is None                                  # bound to one account
    payload, sig = real.split('.')
    assert security.read_device(payload + '.' + sig[:-2] + ('AA' if not sig.endswith('AA') else 'BB'), 'alice@example.com') is None   # tampered
    assert security.read_device(security.issue_device('alice@example.com', now=time.time() - 200 * 86400), 'alice@example.com') is None  # expired
    def attempts(cookie, n):
        c = TestClient(owner.app, headers=CSRF)
        if cookie: c.cookies.set('percollate_device', cookie, path='/api/auth')
        return [c.post('/api/auth/login', json={'email': 'alice@example.com', 'password': f'guess-{i}-xxxx'}).status_code for i in range(n)]
    # a STOLEN valid cookie is throttled in its own bucket exactly like a stranger: it never grants extra guesses beyond the limit
    assert attempts(real, 8).count(401) == throttle.FREE_ATTEMPTS
    # expired / tampered / other-account cookies are strangers (account bucket), also limited
    expired = security.issue_device('alice@example.com', now=time.time() - 200 * 86400)
    assert attempts(expired, 8).count(401) == throttle.FREE_ATTEMPTS
    assert attempts(security.issue_device('bob@example.com'), 3) == [429, 429, 429]               # shares the (now locked) stranger bucket
    # a trusted device is created only by a SUCCESSFUL sign-in: failures never issue one
    c = TestClient(owner.app, headers=CSRF)
    r = c.post('/api/auth/login', json={'email': 'carol@example.com', 'password': 'not-registered-1'})
    assert r.status_code == 401 and 'percollate_device' not in r.headers.get('set-cookie', '')
    assert all(v['until'] - time.time() <= throttle.MAX_LOCK_S + 1 for v in throttle._state.values())   # every lock is bounded


# ------------------------------------------------------------------ storage outages longer than the retry window: no run stays running
def test_run_whose_final_status_cannot_be_written_is_reconciled(env, monkeypatch):
    monkeypatch.setenv('PERCOLLATE_RUN_STATUS_RETRY_SECONDS', '1'); monkeypatch.setenv('PERCOLLATE_RUN_RECONCILE_SECONDS', '0')
    from app.core.config import get_settings; get_settings.cache_clear()
    from app.db.models import Project, Run, User
    from app.db.session import session_scope
    from app.workers.runner import RunManager, transition
    from datetime import datetime, timedelta, timezone
    with session_scope() as d:
        u = User(email='r@x.io', password_hash='h'); d.add(u); d.flush()
        p = Project(user_id=u.id, name='p', file_manifest={}, knowledge_base={}); d.add(p); d.flush()
        old = datetime.now(timezone.utc) - timedelta(minutes=5)
        lost = Run(project_id=p.id, type='selftest', status='running', input_snapshot={}, execution_metadata={}, created_at=old); d.add(lost)
        owned = Run(project_id=p.id, type='selftest', status='running', input_snapshot={}, execution_metadata={}, created_at=old); d.add(owned)
        fresh = Run(project_id=p.id, type='selftest', status='pending', input_snapshot={}, execution_metadata={}); d.add(fresh); d.flush()
        ids = (lost.id, owned.id, fresh.id)
    db = sqlite3.connect(env / 'app.sqlite', timeout=1, isolation_level=None, check_same_thread=False); db.execute('BEGIN EXCLUSIVE')
    from sqlalchemy.exc import OperationalError
    with pytest.raises(OperationalError):
        transition(ids[0], 'succeeded', results={'x': 1})                 # storage unavailable beyond the retry window
    db.execute('COMMIT'); db.close()                                     # storage available again
    m = RunManager(workers=1)
    try:
        m._active.add(ids[1])                                            # still owned by a live worker: untouched
        assert m.reconcile() == 1
    finally:
        m.shutdown()
    with session_scope() as d:
        st = {r.id: (r.status, (r.error or {}).get('code')) for r in d.query(Run)}
    assert st[ids[0]] == ('failed', 'RUN_INTERRUPTED') and st[ids[1]] == ('running', None) and st[ids[2]] == ('pending', None)


# ------------------------------------------------------------------ memory watchdog: only the offending run, under concurrency
def test_memory_watchdog_stops_only_the_offending_run(client, monkeypatch):
    monkeypatch.setenv('PERCOLLATE_RUN_MAX_MEMORY_MB', '400')
    from app.core.config import get_settings; get_settings.cache_clear()
    from app.main import create_app
    bystander = subprocess.Popen([sys.executable, '-c', 'b = b"x" * (600 << 20); import time; time.sleep(60)'])   # not ours, over the limit
    try:
        with TestClient(create_app(), headers=CSRF) as c:
            c.post('/api/auth/register', json={'email': 'w@example.com', 'password': 'phase6b-password'})
            pid = create_project(c)['id']
            hog = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'allocate', 'seconds': 15, 'values': [900]}}).json()['id']
            ok = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'allocate', 'seconds': 4, 'values': [100]}}).json()['id']
            r_hog, r_ok = wait(c, pid, hog, 60), wait(c, pid, ok, 60)
            assert r_hog['status'] == 'failed' and r_hog['error']['code'] == 'LIMIT_EXCEEDED'
            assert r_ok['status'] == 'succeeded'
        assert bystander.poll() is None                                  # an unrelated large process is never touched
    finally:
        bystander.kill()


def test_cleanup_never_matches_processes_by_name(env):
    import shutil as sh, tempfile
    d = Path(tempfile.mkdtemp())
    fake = d / 'soffice'; sh.copy(sys.executable, fake)                  # a process literally named soffice, unrelated to any run
    proc = subprocess.Popen([str(fake), '-c', 'import time; time.sleep(300)'], start_new_session=True)
    tmp = env / 'users' / ('d' * 32) / 'projects' / ('e' * 32) / 'runs' / ('f' * 32) / 'tmp'; tmp.mkdir(parents=True)
    (tmp / 'engine.pids').write_text(f'{proc.pid}\n')                     # even its pid recorded: its command does not name the run
    try:
        from app.core import datadir
        assert datadir.cleanup_orphans(env) == 1
        assert proc.poll() is None and not tmp.exists()
    finally:
        proc.kill()


def test_health_findings_are_capped_per_kind_with_total_reported():
    import tempfile
    from app.workbook import health
    from app.workbook.graph import Graph
    from app.workbook.ingest import ingest
    from tests.p6b import fixtures as F
    d = Path(tempfile.mkdtemp()); p = d / 'w.xlsx'
    p.write_bytes(F.package({'xl/worksheets/sheet1.xml': F.huge_cells_sheet(20000, formulas_every=5)}))
    s = ingest(p, {'max_sheet_xml_bytes': 3e8, 'max_sheets': 200, 'max_cells': 1_000_000, 'max_formulas': 300_000})
    iss = health.scan(s, Graph(s), '0123456789abcdef0123456789abcdef')
    pat = [i for i in iss if i['category'] == 'model_health.formula_pattern']
    assert len(pat) == health.MAX_FINDINGS_PER_KIND + 1
    summary = [i for i in pat if i['evidence'].get('not_listed')]
    assert len(summary) == 1 and summary[0]['evidence']['not_listed'] == 11988 - health.MAX_FINDINGS_PER_KIND


def test_unreadable_multipart_body_is_a_clear_client_error(user):
    pid = create_project(user)['id']
    r = upload(user, pid, 'n' * 20000 + '.csv', b'Tender,Bidder,Tariff\nT1,A,2.5\nT1,B,2.6\n', 'auction_data')
    assert r.status_code in (201, 400), r.text
    if r.status_code == 400:
        assert r.json()['error']['code'] == 'INVALID_REQUEST' and 'file name' in r.json()['error']['message']


def test_memory_is_measured_as_footprint_not_resident_size():
    """Under memory pressure the OS compresses/swaps pages, so resident size understates use; the watchdog must not be fooled."""
    from app.workers import procmem
    p = subprocess.Popen([sys.executable, '-c', 'b = b"x" * (400 << 20); import time; time.sleep(30)'])
    try:
        time.sleep(2.5)
        assert procmem.tree_rss_kb(p.pid) >= 380 * 1024
        assert procmem.footprint_kb(p.pid) >= 380 * 1024
    finally:
        p.kill()


def test_nested_artefact_loads_cannot_deadlock(env, monkeypatch):
    monkeypatch.setenv('PERCOLLATE_API_HEAVY_LOADS', '2'); monkeypatch.setenv('PERCOLLATE_API_CACHE_MB', '1')
    from app.core.config import get_settings; get_settings.cache_clear()
    from app.core import artefacts
    artefacts.clear()
    barrier = threading.Barrier(2, timeout=5)
    def graph(i):                                   # like workbook graph loading: the loader itself loads the structure
        def load():
            barrier.wait()                          # both outer loads hold a slot at the same time
            return artefacts.get(('structure', i), 5 << 20, lambda: {'s': i})
        return artefacts.get(('graph', i), 5 << 20, load)
    res = {}
    ts = [threading.Thread(target=lambda i=i: res.setdefault(i, graph(i))) for i in range(2)]
    [t.start() for t in ts]; [t.join(10) for t in ts]
    assert res == {0: {'s': 0}, 1: {'s': 1}} and not any(t.is_alive() for t in ts)
    artefacts.clear()
