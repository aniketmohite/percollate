"""S1e/S1f/S1g: credentials, personal data, file permissions, session cookies and response headers on the REAL server.

Canary values (provider key, password, email) are planted; afterwards the server log, every file in the data directory and every
captured response are searched for them. The key must appear nowhere; the password must never appear in plaintext.
Usage: uv run python -m tests.p6b.run_secrets <out.json>"""
import json, os, stat, sys, tempfile, time
from pathlib import Path

import httpx

from tests.p6b import fixtures as F
from tests.p6b import server as S
from tests.p6b.fakellm import FakeLLM

KEY = 'sk-p6bCANARYKEY' + os.urandom(6).hex()
PASSWORD = 'P6B-canary-PASSWORD-' + os.urandom(4).hex()
EMAIL = 'pii.canary.person@example.com'


def mode(p: Path) -> str:
    return oct(stat.S_IMODE(p.stat().st_mode))


def main(out):
    work = Path(tempfile.mkdtemp(prefix='p6b-sec-')); res = {}
    fake = FakeLLM('ok')
    seen_auth = []
    orig = fake.srv.RequestHandlerClass.do_POST

    def spy(self):
        seen_auth.append(self.headers.get('authorization', '')); return orig(self)
    fake.srv.RequestHandlerClass.do_POST = spy
    srv = S.Server(engine=True, PERCOLLATE_LLM_PROVIDER='openai_compatible', PERCOLLATE_LLM_MODEL='fake-model', PERCOLLATE_LLM_BASE_URL=fake.base_url,
                   PERCOLLATE_LLM_API_KEY=KEY, PERCOLLATE_LLM_PRICE_INPUT_PER_MTOK='1', PERCOLLATE_LLM_PRICE_OUTPUT_PER_MTOK='1',
                   PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS='true')
    srv.env.pop('PERCOLLATE_SECRET_KEY')                                   # exercise the generated secret.key file
    srv.start()
    captured = []
    try:
        c = srv.client()
        r = c.post('/api/auth/register', json={'email': EMAIL, 'password': PASSWORD}); captured.append(r)
        res['set_cookie'] = r.headers.get('set-cookie')
        pid = S.project(c, 'Secrets')
        p, meta = F.model(work, cached=True)
        r = S.upload(c, pid, 'model.xlsx', p.read_bytes(), 'financial_workbook'); captured.append(r); sid = r.json()['document']['id']
        base = f'/api/projects/{pid}/workbooks/{sid}'
        for path in ('analysis', 'baseline'):
            rr = c.post(f'{base}/{path}'); S.wait_run(c, pid, rr.json()['id']); captured.append(rr)
        S.wait_run(c, pid, c.post(f'{base}/semantic', json={}).json()['id'])
        rr = c.post(f'{base}/agent', json={'question': 'What is the equity IRR?'}); captured.append(rr)
        run = S.wait_run(c, pid, rr.json()['id'], 300); res['agent_run'] = run['status']
        captured += [c.get(f'/api/projects/{pid}/runs'), c.get('/api/readiness'), c.get(f'/api/projects/{pid}'), c.get(base)]
        rr = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'fail'}}); bad = S.wait_run(c, pid, rr.json()['id'])
        res['internal_error_run'] = {'status': bad['status'], 'error': bad.get('error')}
        captured.append(c.get(f'/api/projects/{pid}/runs/{bad["id"]}'))
        captured.append(c.get('/api/projects/' + 'f' * 32))
        dl = c.get(f'/api/projects/{pid}/sources/{sid}/download'); captured.append(dl)
        res['headers_json'] = {k: v for k, v in captured[-2].headers.items() if k.lower() in ('x-content-type-options', 'x-frame-options', 'content-security-policy', 'referrer-policy', 'cache-control', 'content-type')}
        res['headers_download'] = {k: v for k, v in dl.headers.items() if k.lower() in ('x-content-type-options', 'content-disposition', 'content-type', 'cache-control')}
        tok = c.cookies.get('percollate_session')
        c.post('/api/auth/logout')
        replay = httpx.get(srv.url + '/api/auth/me', cookies={'percollate_session': tok}); res['token_replay_after_logout'] = replay.status_code
        res['provider_received_key'] = any(KEY in a for a in seen_auth)
        # ---- search for canaries
        log = srv.log_tail(50_000_000)
        bodies = '\n'.join(x.text + json.dumps(dict(x.headers)) for x in captured)
        res['key_in_log'] = KEY in log; res['key_in_responses'] = KEY in bodies
        res['password_in_log'] = PASSWORD in log; res['password_in_responses'] = PASSWORD in bodies
        res['email_in_log_lines'] = sum(1 for l in log.splitlines() if EMAIL in l)
        files_with = {'key': [], 'password': []}
        for f in srv.data_dir.rglob('*'):
            if f.is_file():
                try: b = f.read_bytes()
                except OSError: continue
                if KEY.encode() in b: files_with['key'].append(str(f.relative_to(srv.data_dir)))
                if PASSWORD.encode() in b: files_with['password'].append(str(f.relative_to(srv.data_dir)))
        res['files_containing'] = files_with
        res['internal_detail_exposed'] = bool((bad.get('error') or {}).get('detail')) or 'diagnostic failure requested' in json.dumps(bad)
        res['internal_detail_in_server_log'] = 'diagnostic failure requested' in log and bad['id'] in log
        # ---- permissions (other local OS users must not read uploads, the DB or the signing secret)
        d = srv.data_dir; src = next(d.glob('users/*/projects/*/sources/*.xlsx'))
        res['permissions'] = {'data_dir': mode(d), 'users_dir': mode(d / 'users'), 'user_dir': mode(src.parents[3]), 'sources_dir': mode(src.parent),
                              'source_file': mode(src), 'app.sqlite': mode(d / 'app.sqlite'), 'secret.key': mode(d / 'secret.key'),
                              'server_log_is_test_harness_file': True}
        world = {k: v for k, v in res['permissions'].items() if isinstance(v, str) and v.startswith('0o') and int(v, 8) & 0o007}
        res['world_accessible'] = world
    finally:
        srv.stop(); fake.close()
    res['safe'] = (not res['key_in_log'] and not res['key_in_responses'] and not files_with['key'] and not res['password_in_log']
                   and not res['password_in_responses'] and not files_with['password'] and res['token_replay_after_logout'] == 401
                   and not res['world_accessible'] and not res['internal_detail_exposed'] and res['internal_detail_in_server_log']
                   and res['internal_error_run']['status'] == 'failed' and 'HttpOnly' in (res['set_cookie'] or ''))
    S.dump(Path(out), res)
    print(json.dumps(res, indent=1, default=str)[:4000])


if __name__ == '__main__':
    main(sys.argv[1])
