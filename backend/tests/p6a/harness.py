"""Phase 6A in-process harness: drives the REAL application (FastAPI routes, run manager, LibreOffice, tender/market pipelines)
against an isolated temporary data directory. Nothing here knows anything about a particular input file: it uploads, runs
the standard analyses and returns what the application reports, so results can be compared with independent oracles."""
import contextlib, os, tempfile, time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent
CSRF = {'X-Percollate-CSRF': '1'}


@contextlib.contextmanager
def app_env(llm: bool = False, engine: bool = True, data_dir: Path | None = None):
    """Isolated environment. llm=False forces provider 'none' and ignores .env (hermetic); llm=True uses the server .env."""
    saved = dict(os.environ)
    d = Path(data_dir or tempfile.mkdtemp(prefix='p6a-')) / 'data'
    os.environ.update({'PERCOLLATE_DATA_DIR': str(d), 'PERCOLLATE_SECRET_KEY': 'phase6a-harness-secret',
                       'PERCOLLATE_ENGINE_SELFCHECK_ON_STARTUP': 'true' if engine else 'false', 'PERCOLLATE_MAX_UPLOAD_MB': '25',
                       'PERCOLLATE_RUN_TIMEOUT_SECONDS': '300', 'PERCOLLATE_LONG_RUN_TIMEOUT_SECONDS': '900'})
    if not llm:
        for v in list(os.environ):
            if v.startswith('PERCOLLATE_LLM_'): os.environ.pop(v)
        os.environ['PERCOLLATE_LLM_PROVIDER'] = 'none'; os.environ['PERCOLLATE_IGNORE_DOTENV'] = '1'
    else:
        os.environ.pop('PERCOLLATE_IGNORE_DOTENV', None)
    from app.core.config import get_settings
    from app.db.session import get_engine, get_sessionmaker
    for f in (get_settings, get_engine, get_sessionmaker): f.cache_clear()
    from alembic import command
    from alembic.config import Config
    cfg = Config(str(BACKEND / 'alembic.ini')); cfg.set_main_option('script_location', str(BACKEND / 'migrations'))
    command.upgrade(cfg, 'head')
    from fastapi.testclient import TestClient
    from app.main import create_app
    app = create_app()
    try:
        with TestClient(app, headers=CSRF) as c:
            if engine:
                t0 = time.time()
                while time.time() - t0 < 120:
                    st = c.get('/api/readiness').json()['calculation_engine']
                    if st.get('available') or st.get('status') in ('failed', 'unavailable'): break
                    time.sleep(0.5)
            yield c
    finally:
        os.environ.clear(); os.environ.update(saved)
        for f in (get_settings, get_engine, get_sessionmaker): f.cache_clear()


def user(c, email='p6a@example.com', password='phase6a-password'):
    r = c.post('/api/auth/register', json={'email': email, 'password': password})
    if r.status_code != 201: r = c.post('/api/auth/login', json={'email': email, 'password': password})
    assert r.status_code in (200, 201), r.text
    return r.json()


def project(c, name):
    r = c.post('/api/projects', json={'name': name}); assert r.status_code == 201, r.text
    return r.json()['id']


def upload(c, pid, path: Path, category):
    r = c.post(f'/api/projects/{pid}/sources', data={'category': category},
               files={'file': (Path(path).name, Path(path).read_bytes(), 'application/octet-stream')})
    return r


def wait(c, pid, rid, t=300):
    t0 = time.time()
    while time.time() - t0 < t:
        r = c.get(f'/api/projects/{pid}/runs/{rid}').json()
        if r['status'] not in ('pending', 'running'): return r
        time.sleep(0.25)
    return {'status': 'harness_timeout', 'id': rid}


def _run(c, pid, resp, t=300):
    if resp.status_code != 202: return {'status': 'rejected', 'http': resp.status_code, 'error': _err(resp)}
    r = wait(c, pid, resp.json()['id'], t)
    return {k: r.get(k) for k in ('status', 'error', 'id')} | {'results_keys': sorted((r.get('results') or {}).keys())}


def _err(resp):
    try: e = resp.json().get('error') or resp.json()
    except Exception: return resp.text[:300]
    return {k: e.get(k) for k in ('code', 'message', 'details') if isinstance(e, dict) and k in e} or e


def workbook(c, pid, path: Path, baseline=True, semantic=True):
    """Upload + structural analysis + LibreOffice baseline + semantic discovery, exactly as the UI triggers them."""
    out = {'file': Path(path).name}
    r = upload(c, pid, path, 'financial_workbook'); out['upload_http'] = r.status_code
    if r.status_code != 201: out['upload_error'] = _err(r); return out
    body = r.json(); sid = body['document']['id']; out['source_id'] = sid
    out['upload_flags'] = {k: body.get(k) for k in ('warnings', 'calculation_eligible', 'flags') if k in body}
    base = f'/api/projects/{pid}/workbooks/{sid}'
    out['analysis'] = _run(c, pid, c.post(f'{base}/analysis'))
    s = c.get(base).json(); out['summary'] = s
    if baseline and out['analysis']['status'] == 'succeeded':
        out['baseline'] = _run(c, pid, c.post(f'{base}/baseline'), 300)
    if semantic and out['analysis']['status'] == 'succeeded':
        out['semantic_run'] = _run(c, pid, c.post(f'{base}/semantic', json={}), 300)
        sem = c.get(f'{base}/semantic')
        out['semantic'] = sem.json() if sem.status_code == 200 else {'http': sem.status_code, 'error': _err(sem)}
    out['issues'] = c.get(f'{base}/issues', params={'limit': 500}).json()
    out['entry'] = c.get(base).json()
    return out


def concepts_of(wb_result) -> dict:
    sem = wb_result.get('semantic') or {}
    return sem.get('concepts') or (sem.get('semantic') or {}).get('concepts') or {}


def fresh_values(c, pid, sid, cells):
    r = c.get(f'/api/projects/{pid}/workbooks/{sid}/baseline/values', params={'cells': ','.join(cells)})
    return {v['cell']: v for v in r.json()['values']} if r.status_code == 200 else {'_error': _err(r)}


def scenario(c, pid, sid, inputs: dict, outputs: list, t=300):
    r = c.post(f'/api/projects/{pid}/workbooks/{sid}/scenarios', json={'inputs': {k: {'value': v} for k, v in inputs.items()}, 'outputs': outputs})
    if r.status_code != 202: return {'status': 'rejected', 'http': r.status_code, 'error': _err(r)}
    run = wait(c, pid, r.json()['id'], t)
    return run


def tender(c, pid, path: Path, use_ai=False, t=600):
    out = {'file': Path(path).name}
    r = upload(c, pid, path, 'tender_document'); out['upload_http'] = r.status_code
    if r.status_code != 201: out['upload_error'] = _err(r); return out
    out['run'] = _run(c, pid, c.post(f'/api/projects/{pid}/tender/analysis', json={'use_ai': use_ai}), t)
    g = c.get(f'/api/projects/{pid}/tender'); out['tender'] = g.json() if g.status_code == 200 else {'http': g.status_code, 'error': _err(g)}
    return out


def market(c, pid, path: Path, t=300):
    out = {'file': Path(path).name}
    r = upload(c, pid, path, 'auction_data'); out['upload_http'] = r.status_code
    if r.status_code != 201: out['upload_error'] = _err(r); return out
    out['run'] = _run(c, pid, c.post(f'/api/projects/{pid}/market/analysis'), t)
    g = c.get(f'/api/projects/{pid}/market'); out['market'] = g.json() if g.status_code == 200 else {'http': g.status_code, 'error': _err(g)}
    return out


def readiness(c, pid):
    return c.get(f'/api/projects/{pid}/bid/readiness').json()
