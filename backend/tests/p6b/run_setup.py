"""S4: native installation reproducibility (Docker removed, D76). A clean copy of the source tree - no virtualenv, no node_modules,
no data, no .env, no git metadata - is set up with the documented `setup.sh` and started with the two documented commands on free
ports; then readiness, the served frontend and a minimal workflow (register, project, upload, analysis, baseline) are checked.
Usage: uv run python -m tests.p6b.run_setup <out.json>"""
import json, os, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

import httpx

from tests.p6b import fixtures as F
from tests.p6b import server as S

EXCLUDE = ['.git', 'backend/.venv', 'frontend/node_modules', 'data', 'tmp', 'frontend/dist', 'frontend/e2e/.run', 'frontend/test-results',
           'frontend/playwright-report', '.env', 'assessment-files', '__pycache__', '.pytest_cache', 'spikes/phase-1/out', 'spikes/phase-1/lo']


def main(out):
    res = {}
    dst = Path(tempfile.mkdtemp(prefix='p6b-clean-')) / 'percollate'
    cmd = ['rsync', '-a'] + [f'--exclude={e}' for e in EXCLUDE] + [str(S.ROOT) + '/', str(dst) + '/']
    subprocess.run(cmd, check=True)
    res['copied_files'] = sum(1 for _ in dst.rglob('*') if _.is_file())
    res['no_env_file'] = not (dst / '.env').exists()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('PERCOLLATE_', 'VIRTUAL_ENV')) and not k.endswith('_API_KEY')}
    t0 = time.time()
    p = subprocess.run(['bash', 'setup.sh'], cwd=dst, env=env, capture_output=True, text=True, timeout=1800)
    res['setup'] = {'exit_code': p.returncode, 'seconds': round(time.time() - t0, 1), 'stdout_tail': p.stdout[-600:], 'stderr_tail': p.stderr[-600:]}
    res['env_created_from_example'] = (dst / '.env').exists() and (dst / '.env').read_text() == (dst / '.env.example').read_text()
    if p.returncode != 0:
        S.dump(Path(out), res); print(json.dumps(res, indent=1)); return
    api, web = S.free_port(), S.free_port()
    # the documented port is 5173 (already allowed); this check runs on a free port, so that origin is allowed the documented way
    benv = {**env, 'PERCOLLATE_LLM_PROVIDER': 'none', 'PERCOLLATE_ALLOWED_ORIGINS': json.dumps([f'http://127.0.0.1:{web}'])}
    be = subprocess.Popen(['uv', 'run', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(api)], cwd=dst / 'backend', env=benv,
                          stdout=open(dst / 'backend.log', 'w'), stderr=subprocess.STDOUT, start_new_session=True)
    fe = subprocess.Popen(['npm', 'run', 'dev', '--', '--port', str(web), '--strictPort', '--host', '127.0.0.1'], cwd=dst / 'frontend',
                          env={**env, 'PERCOLLATE_API_URL': f'http://127.0.0.1:{api}'}, stdout=open(dst / 'frontend.log', 'w'),
                          stderr=subprocess.STDOUT, start_new_session=True)
    try:
        t0 = time.time(); ready = None
        while time.time() - t0 < 180:
            try:
                ready = httpx.get(f'http://127.0.0.1:{api}/api/readiness', timeout=5).json()
                if ready['calculation_engine'].get('status') not in ('not_checked', 'checking'): break
            except (httpx.HTTPError, ValueError): pass
            time.sleep(1)
        res['readiness'] = {'status': ready and ready['status'], 'database': ready and ready['database'].get('available'),
                            'engine': ready and ready['calculation_engine'].get('available'), 'seconds': round(time.time() - t0, 1)}
        t0 = time.time(); page = None
        while time.time() - t0 < 60:
            try:
                page = httpx.get(f'http://127.0.0.1:{web}/', timeout=5); break
            except httpx.HTTPError: time.sleep(1)
        res['frontend'] = {'http': page and page.status_code, 'has_root': bool(page and 'id="root"' in page.text)}
        c = httpx.Client(base_url=f'http://127.0.0.1:{web}', headers={**S.CSRF, 'Origin': f'http://127.0.0.1:{web}'}, timeout=300)
        S.register(c, 'setup@example.com')
        pid = S.project(c, 'Clean copy')
        mp, meta = F.model(Path(tempfile.mkdtemp()), cached=True)
        sid = S.upload(c, pid, 'model.xlsx', mp.read_bytes(), 'financial_workbook').json()['document']['id']
        a = S.wait_run(c, pid, c.post(f'/api/projects/{pid}/workbooks/{sid}/analysis').json()['id'])
        b = S.wait_run(c, pid, c.post(f'/api/projects/{pid}/workbooks/{sid}/baseline').json()['id'])
        res['workflow_through_frontend_proxy'] = {'analysis': a['status'], 'baseline': b['status']}
        cells = c.get(f'/api/projects/{pid}/workbooks/{sid}/baseline/values', params={'cells': meta['cells']['equity_irr']}).json()
        v = cells['values'][0]['fresh']
        from tests.p6a import workbooks as W
        res['equity_irr_matches_oracle'] = abs(v - W.oracle(meta['params'], debt_kind=meta['debt_kind'], irr_fn=meta['irr_fn'])['equity_irr']) < 1e-6
        res['data_dir_mode'] = oct((dst / 'data').stat().st_mode & 0o777)
    finally:
        for pr in (be, fe):
            try: os.killpg(pr.pid, signal.SIGTERM)
            except OSError: pass
        time.sleep(2)
        for pr in (be, fe):
            try: os.killpg(pr.pid, signal.SIGKILL)
            except OSError: pass
    res['safe'] = (res['setup']['exit_code'] == 0 and res.get('readiness', {}).get('status') == 'ready' and res.get('frontend', {}).get('has_root')
                   and res.get('workflow_through_frontend_proxy') == {'analysis': 'succeeded', 'baseline': 'succeeded'} and res.get('equity_irr_matches_oracle'))
    res['clean_copy'] = str(dst)
    S.dump(Path(out), res)
    print(json.dumps(res, indent=1))


if __name__ == '__main__':
    main(sys.argv[1])
