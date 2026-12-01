"""S2: stress, concurrency and endurance against the REAL server process.

Correctness under load is judged against the INDEPENDENT plain-Python oracle of the Phase 6A model builder (never the application's
own output) and against a serial reference run (byte-equal outputs expected). Isolation is checked from each user's view.
Usage: uv run python -m tests.p6b.run_stress <out.json> [case ...]"""
import json, statistics, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from tests.p6a import workbooks as W
from tests.p6b import fixtures as F
from tests.p6b import server as S
from tests.p6b.fakellm import FakeLLM

WORK = Path(tempfile.mkdtemp(prefix='p6b-stress-'))
TARIFFS = [round(2.4 + 0.1 * i, 2) for i in range(10)]
_IN = {}


def inputs():
    if not _IN:
        p, meta = F.model(WORK / 'model', cached=True)
        _IN.update(model=p, meta=meta, tender=F.tender(WORK).read_bytes(), market=F.market_csv(WORK).read_bytes())
        _IN['oracle'] = {t: W.oracle(meta['params'], tariff=t, debt_kind=meta['debt_kind'], irr_fn=meta['irr_fn'])['equity_irr'] for t in TARIFFS}
    return _IN


class Sampler:
    """Server process-tree RSS, LibreOffice process count (max concurrent), every 0.25 s."""
    def __init__(self, srv):
        self.srv, self.rss, self.max_soffice, self.stop_ = srv, [], 0, False
        self.t = threading.Thread(target=self.loop, daemon=True); self.t.start()

    def loop(self):
        while not self.stop_:
            rows = S.ps_table(); pid = self.srv.proc.pid
            kids, fr = [], {pid}
            while fr:
                nx = {r['pid'] for r in rows if r['ppid'] in fr}; kids += [r for r in rows if r['pid'] in nx]; fr = nx
            self.rss.append(sum(r['rss_kb'] for r in rows if r['pid'] == pid) + sum(k['rss_kb'] for k in kids))
            self.max_soffice = max(self.max_soffice, len([k for k in kids if 'soffice' in k['cmd'] and '--convert-to' in k['cmd']]))
            time.sleep(0.25)

    def close(self):
        self.stop_ = True; self.t.join(2)
        return {'peak_tree_rss_mb': round(max(self.rss or [0]) / 1024), 'max_concurrent_engine_conversions': self.max_soffice}


def pct(xs, q):
    xs = sorted(xs); return round(xs[min(len(xs) - 1, int(q * len(xs)))], 1) if xs else None


def user_flow(srv, i, lat):
    """One user's complete workflow. Returns what this user observed."""
    I = inputs(); c = srv.client(timeout=900); o = {'user': i}

    def t(fn, *a, **k):
        t0 = time.time(); r = fn(*a, **k); lat.append((time.time() - t0) * 1000); return r
    em = f'user{i}@example.com'
    t(c.post, '/api/auth/register', json={'email': em, 'password': 'phase6b-password'})
    pid = t(c.post, '/api/projects', json={'name': f'Project of user {i}'}).json()['id']; o['pid'] = pid
    sid = t(S.upload, c, pid, f'model_u{i}.xlsx', I['model'].read_bytes(), 'financial_workbook').json()['document']['id']
    base = f'/api/projects/{pid}/workbooks/{sid}'
    o['analysis'] = S.wait_run(c, pid, t(c.post, f'{base}/analysis').json()['id'], 900)['status']
    o['baseline'] = S.wait_run(c, pid, t(c.post, f'{base}/baseline').json()['id'], 900)['status']
    meta = I['meta']; tin, tout = meta['cells']['tariff'], meta['cells']['equity_irr']
    S.confirm_model(c, pid, sid, meta)
    body = {'scenarios': [{'id': f't{x}', 'inputs': {tin: {'value': x}}} for x in TARIFFS], 'outputs': [tout]}
    r = S.wait_run(c, pid, t(c.post, f'{base}/scenarios/batch', json=body).json()['id'], 900)
    o['batch'] = r['status']
    o['irr'] = {sc['id']: (sc.get('outputs') or {}).get(tout) for sc in (r.get('results') or {}).get('scenarios', [])}
    o['semantic'] = S.wait_run(c, pid, t(c.post, f'{base}/semantic', json={}).json()['id'], 900)['status']
    t(S.upload, c, pid, f'tender_u{i}.pdf', I['tender'], 'tender_document')
    o['tender'] = S.wait_run(c, pid, t(c.post, f'/api/projects/{pid}/tender/analysis', json={'use_ai': False}).json()['id'], 900)['status']
    t(S.upload, c, pid, f'bids_u{i}.csv', I['market'], 'auction_data')
    o['market'] = S.wait_run(c, pid, t(c.post, f'/api/projects/{pid}/market/analysis').json()['id'], 900)['status']
    o['readiness_http'] = t(c.get, f'/api/projects/{pid}/bid/readiness').status_code
    plist = t(c.get, '/api/projects').json(); o['visible_projects'] = [p['id'] for p in plist]
    o['visible_source_names'] = sorted(s['document']['original_filename'] for p in plist for s in p['sources'])
    return o


def s1_concurrent_users(n=8):
    I = inputs(); out = {}
    with S.Server(engine=True, PERCOLLATE_RUN_TIMEOUT_SECONDS='600') as srv:
        ref = user_flow(srv, 0, [])                                    # serial reference (user 0)
        out['reference'] = {k: ref[k] for k in ('analysis', 'baseline', 'batch', 'semantic', 'tender', 'market')}
        lat = []; smp = Sampler(srv); t0 = time.time()
        with ThreadPoolExecutor(n) as ex:
            res = list(ex.map(lambda i: user_flow(srv, i, lat), range(1, n + 1)))
        out['wall_seconds'] = round(time.time() - t0, 1); out.update(smp.close())
        out['request_latency_ms'] = {'n': len(lat), 'p50': pct(lat, .5), 'p95': pct(lat, .95), 'max': round(max(lat), 1)}
        statuses = {k: sorted({r[k] for r in res}) for k in ('analysis', 'baseline', 'batch', 'semantic', 'tender', 'market', 'readiness_http')}
        out['statuses'] = statuses
        oracle_err = max(abs(r['irr'][f't{x}'] - I['oracle'][x]) for r in res + [ref] for x in TARIFFS if isinstance(r['irr'].get(f't{x}'), float))
        out['max_abs_error_vs_oracle'] = oracle_err
        out['outputs_identical_to_serial'] = all(r['irr'] == ref['irr'] for r in res)
        out['missing_outputs'] = sum(1 for r in res for x in TARIFFS if not isinstance(r['irr'].get(f't{x}'), float))
        leaks = [r['user'] for r in res if r['visible_projects'] != [r['pid']] or any(f'_u{r["user"]}.' not in nm for nm in r['visible_source_names'])]
        out['isolation_violations'] = leaks
        log = srv.log_tail(10_000_000); out['log_db_locked'] = log.count('database is locked'); out['log_tracebacks'] = log.count('Traceback')
        out['soffice_left'] = len(S.soffice_processes(str(srv.data_dir)))
        out['run_tmp_dirs_left'] = len(list(srv.data_dir.glob('users/*/projects/*/runs/*/tmp')))
    ok_status = all(v == ['succeeded'] or v == [200] for k, v in statuses.items())
    out['safe'] = ok_status and oracle_err < 1e-6 and out['outputs_identical_to_serial'] and not leaks and out['log_tracebacks'] == 0 and out['soffice_left'] == 0
    return out


def s2_queue_saturation(n_runs=30):
    I = inputs(); out = {}
    with S.Server(engine=True, PERCOLLATE_RUN_TIMEOUT_SECONDS='900') as srv:
        c = srv.client(); S.register(c, 'q@example.com'); pid = S.project(c, 'Queue')
        sid = S.upload(c, pid, 'm.xlsx', I['model'].read_bytes(), 'financial_workbook').json()['document']['id']
        base = f'/api/projects/{pid}/workbooks/{sid}'
        S.wait_run(c, pid, c.post(f'{base}/analysis').json()['id']); S.wait_run(c, pid, c.post(f'{base}/baseline').json()['id']); S.confirm_model(c, pid, sid, I['meta'])
        tin, tout = I['meta']['cells']['tariff'], I['meta']['cells']['equity_irr']
        smp = Sampler(srv); t0 = time.time(); ids = []
        for k in range(n_runs):
            r = c.post(f'{base}/scenarios', json={'inputs': {tin: {'value': TARIFFS[k % 10]}}, 'outputs': [tout]}); ids.append((k, r.status_code, r.json().get('id')))
        out['submit_http'] = sorted({s for _, s, _ in ids}); out['submit_seconds'] = round(time.time() - t0, 2)
        max_running = 0
        while True:
            runs = c.get(f'/api/projects/{pid}/runs').json()
            mine = [r for r in runs if r['type'] == 'scenario_batch']
            max_running = max(max_running, sum(1 for r in mine if r['status'] == 'running'))
            if all(r['status'] not in ('pending', 'running') for r in mine) or time.time() - t0 > 1200: break
            time.sleep(0.3)
        out['wall_seconds'] = round(time.time() - t0, 1); out.update(smp.close()); out['max_running_observed'] = max_running
        finals = {}
        for k, _, rid in ids:
            r = c.get(f'/api/projects/{pid}/runs/{rid}').json(); finals[rid] = r
        out['final_statuses'] = sorted({r['status'] for r in finals.values()})
        errs = []
        for k, _, rid in ids:
            v = ((finals[rid].get('results') or {}).get('scenarios') or [{}])[0].get('outputs', {}).get(tout)
            if isinstance(v, float): errs.append(abs(v - I['oracle'][TARIFFS[k % 10]]))
        out['max_abs_error_vs_oracle'] = max(errs) if errs else None; out['values_checked'] = len(errs)
        out['soffice_left'] = len(S.soffice_processes(str(srv.data_dir)))
        out['run_tmp_dirs_left'] = len(list(srv.data_dir.glob('users/*/projects/*/runs/*/tmp')))
        out['workers'] = 2
    out['safe'] = (out['final_statuses'] == ['succeeded'] and out['max_running_observed'] <= 2 and out['max_concurrent_engine_conversions'] <= 2
                   and out['values_checked'] == n_runs and out['max_abs_error_vs_oracle'] < 1e-6 and out['soffice_left'] == 0 and out['run_tmp_dirs_left'] == 0)
    return out


def s3_soak(iterations=150):
    I = inputs(); out = {'samples': []}
    with S.Server(engine=True, PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS='true') as srv:
        c = srv.client(); S.register(c, 'soak@example.com'); pid = S.project(c, 'Soak')
        sid = S.upload(c, pid, 'm.xlsx', I['model'].read_bytes(), 'financial_workbook').json()['document']['id']
        base = f'/api/projects/{pid}/workbooks/{sid}'
        S.wait_run(c, pid, c.post(f'{base}/analysis').json()['id']); S.wait_run(c, pid, c.post(f'{base}/baseline').json()['id']); S.confirm_model(c, pid, sid, I['meta'])
        tin, tout = I['meta']['cells']['tariff'], I['meta']['cells']['equity_irr']
        bad = 0; t0 = time.time()
        for k in range(iterations):
            r = S.wait_run(c, pid, c.post(f'{base}/scenarios', json={'inputs': {tin: {'value': TARIFFS[k % 10]}}, 'outputs': [tout]}).json()['id'])
            v = ((r.get('results') or {}).get('scenarios') or [{}])[0].get('outputs', {}).get(tout)
            if not (isinstance(v, float) and abs(v - I['oracle'][TARIFFS[k % 10]]) < 1e-6): bad += 1
            S.wait_run(c, pid, c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'succeed'}}).json()['id'])
            c.get(f'{base}'); c.get(f'{base}/issues'); c.get(f'/api/projects/{pid}/runs')
            if k % 10 == 0 or k == iterations - 1:
                pidn = srv.proc.pid
                th = subprocess.run(['ps', '-M', '-p', str(pidn)], capture_output=True, text=True).stdout.count('\n') - 1
                db = srv.data_dir / 'app.sqlite'
                out['samples'].append({'iter': k, 'rss_mb': round(S.proc_rss_kb(pidn) / 1024, 1), 'fds': S.open_fds(pidn), 'threads': th,
                                       'db_kb': round(sum(f.stat().st_size for f in srv.data_dir.glob('app.sqlite*')) / 1024),
                                       'data_dir_mb': round(sum(f.stat().st_size for f in srv.data_dir.rglob('*') if f.is_file()) / 1e6, 2),
                                       'tmp_dirs': len(list(srv.data_dir.glob('users/*/projects/*/runs/*/tmp')))})
        out['seconds'] = round(time.time() - t0, 1); out['wrong_or_missing_values'] = bad
        out['soffice_left'] = len(S.soffice_processes(str(srv.data_dir)))
    s = out['samples']; first, last = s[1] if len(s) > 1 else s[0], s[-1]
    out['growth'] = {k: round(last[k] - first[k], 2) for k in ('rss_mb', 'fds', 'threads', 'db_kb', 'data_dir_mb')}
    out['per_run_db_kb'] = round(out['growth']['db_kb'] / max(1, (last['iter'] - first['iter']) * 2), 2)
    out['safe'] = bad == 0 and out['growth']['fds'] <= 5 and out['growth']['threads'] <= 5 and out['growth']['rss_mb'] < 100 and last['tmp_dirs'] == 0
    return out


def s4_read_load(clients=50, seconds=30):
    I = inputs(); out = {}
    with S.Server(engine=True) as srv:
        c = srv.client(); S.register(c, 'read@example.com'); pid = S.project(c, 'Read')
        sid = S.upload(c, pid, 'm.xlsx', I['model'].read_bytes(), 'financial_workbook').json()['document']['id']
        base = f'/api/projects/{pid}/workbooks/{sid}'
        S.wait_run(c, pid, c.post(f'{base}/analysis').json()['id']); S.wait_run(c, pid, c.post(f'{base}/baseline').json()['id']); S.confirm_model(c, pid, sid, I['meta'])
        paths = [f'/api/projects/{pid}', base, f'{base}/issues', f'{base}/sheets', f'/api/projects/{pid}/runs', '/api/auth/me']
        lat, codes, stop = [], {}, time.time() + seconds
        cookies = dict(c.cookies)

        def worker(k):
            cl = httpx.Client(base_url=srv.url, cookies=cookies, headers=S.CSRF, timeout=60); n = 0
            while time.time() < stop:
                p = paths[(k + n) % len(paths)]; t0 = time.time()
                try: st = cl.get(p).status_code
                except httpx.HTTPError as e: st = type(e).__name__
                lat.append((time.time() - t0) * 1000); codes[st] = codes.get(st, 0) + 1; n += 1
        smp = Sampler(srv)
        with ThreadPoolExecutor(clients) as ex: list(ex.map(worker, range(clients)))
        out.update(smp.close())
        out['requests'] = len(lat); out['rps'] = round(len(lat) / seconds, 1); out['status_codes'] = {str(k): v for k, v in codes.items()}
        out['latency_ms'] = {'p50': pct(lat, .5), 'p95': pct(lat, .95), 'p99': pct(lat, .99), 'max': round(max(lat), 1)}
    out['safe'] = set(out['status_codes']) == {'200'}
    return out


def s5_agent_concurrency(n=12):
    I = inputs(); out = {}; fake = FakeLLM('slow', delay=2)
    try:
        with S.Server(engine=True, PERCOLLATE_LLM_PROVIDER='openai_compatible', PERCOLLATE_LLM_MODEL='fake-model', PERCOLLATE_LLM_BASE_URL=fake.base_url,
                      PERCOLLATE_SEMANTIC_USE_LLM='false', PERCOLLATE_LLM_PRICE_INPUT_PER_MTOK='1', PERCOLLATE_LLM_PRICE_OUTPUT_PER_MTOK='1') as srv:
            c = srv.client(); S.register(c, 'agent@example.com'); pid = S.project(c, 'Agents')
            sid = S.upload(c, pid, 'm.xlsx', I['model'].read_bytes(), 'financial_workbook').json()['document']['id']
            base = f'/api/projects/{pid}/workbooks/{sid}'
            S.wait_run(c, pid, c.post(f'{base}/analysis').json()['id']); S.wait_run(c, pid, c.post(f'{base}/baseline').json()['id']); S.confirm_model(c, pid, sid, I['meta'])
            t0 = time.time(); peak = [0]; stop = [False]

            def watch():
                while not stop[0]: peak[0] = max(peak[0], fake.active); time.sleep(0.05)
            th = threading.Thread(target=watch, daemon=True); th.start()
            ids = [c.post(f'{base}/agent', json={'question': f'Question {k}: what is the equity IRR?'}).json()['id'] for k in range(n)]
            finals = [S.wait_run(c, pid, rid, 600) for rid in ids]
            stop[0] = True
            out['wall_seconds'] = round(time.time() - t0, 1); out['final_statuses'] = sorted({f['status'] for f in finals})
            out['max_concurrent_provider_requests'] = peak[0]; out['agent_workers'] = 2
            out['health_ms_after'] = int(httpx.get(srv.url + '/api/health').elapsed.total_seconds() * 1000)
    finally:
        fake.close()
    out['safe'] = out['final_statuses'] == ['succeeded'] and out['max_concurrent_provider_requests'] <= 2
    return out


def s6_login_storm(attempts=120):
    """Sign-in storm: half the attempts on one real account, half on rotating unknown addresses (CPU cost of password hashing).
    Health latency is probed from a SEPARATE process (a probe thread inside this harness competes with the storm threads for the
    harness's own interpreter lock and measured the harness, not the server - Phase 6B harness error T10)."""
    out = {}
    with S.Server(engine=False) as srv:
        c = srv.client(); S.register(c, 'victim@example.com', 'correct-horse-battery')
        prober = subprocess.Popen([sys.executable, '-c', PROBE, srv.url, '8'], stdout=subprocess.PIPE, text=True)
        time.sleep(1); codes = {}; t0 = time.time()

        def attempt(k):
            em = 'victim@example.com' if k % 2 else f'rotating{k}@example.com'
            r = httpx.post(srv.url + '/api/auth/login', json={'email': em, 'password': f'wrong-{k:04d}-guess'}, headers=S.CSRF, timeout=60)
            codes[r.status_code] = codes.get(r.status_code, 0) + 1
        with ThreadPoolExecutor(20) as ex: list(ex.map(attempt, range(attempts)))
        out['seconds'] = round(time.time() - t0, 1); out['status_codes'] = {str(k): v for k, v in codes.items()}
        out['health_latency_ms_during'] = json.loads(prober.communicate()[0].strip())
        ok = httpx.post(srv.url + '/api/auth/login', json={'email': 'victim@example.com', 'password': 'correct-horse-battery'}, headers=S.CSRF)
        out['correct_password_from_stranger_after_storm'] = ok.status_code
    out['throttled'] = any(k == '429' for k in out['status_codes'])
    out['safe'] = out['throttled'] and out['health_latency_ms_during']['p95'] < 500
    return out


PROBE = """
import httpx, json, sys, time
lat, end = [], time.time() + float(sys.argv[2])
while time.time() < end:
    t = time.time(); httpx.get(sys.argv[1] + '/api/health'); lat.append((time.time() - t) * 1000); time.sleep(0.05)
lat.sort(); print(json.dumps({'n': len(lat), 'p50': round(lat[len(lat) // 2], 1), 'p95': round(lat[int(len(lat) * .95)], 1), 'max': round(lat[-1], 1)}))
"""


CASES = {'s1_concurrent_users': s1_concurrent_users, 's2_queue_saturation': s2_queue_saturation, 's3_soak': s3_soak,
         's4_read_load': s4_read_load, 's5_agent_concurrency': s5_agent_concurrency, 's6_login_storm': s6_login_storm}


def main(out, names=()):
    res = json.loads(Path(out).read_text()) if Path(out).exists() else {}
    res.setdefault('cases', {})
    for name, fn in CASES.items():
        if names and name not in names: continue
        t0 = time.time()
        try: row = fn()
        except Exception as e:
            import traceback; row = {'harness_error': f'{type(e).__name__}: {e}', 'trace': traceback.format_exc()[-1500:], 'safe': False}
        row['case_seconds'] = round(time.time() - t0, 1); res['cases'][name] = row
        print(name, 'SAFE' if row.get('safe') else 'NOT SAFE', json.dumps({k: v for k, v in row.items() if k != 'samples'}, default=str)[:1200], flush=True)
        S.dump(Path(out), res)



class ApiSampler:
    """API process alone (not its children) and the whole tree, every 0.25 s."""
    def __init__(self, srv):
        self.srv, self.api, self.tree, self.stop_ = srv, [], [], False
        self.t = threading.Thread(target=self.loop, daemon=True); self.t.start()

    def loop(self):
        while not self.stop_:
            self.api.append(S.proc_rss_kb(self.srv.proc.pid)); self.tree.append(S.tree_rss_kb(self.srv.proc.pid)); time.sleep(0.25)

    def close(self):
        self.stop_ = True; self.t.join(2)
        return {'api_process_peak_mb': round(max(self.api or [0]) / 1024), 'api_process_end_mb': round((self.api or [0])[-1] / 1024),
                'tree_peak_mb': round(max(self.tree or [0]) / 1024)}


def s7_concurrent_large_inputs(users=4):
    """Several users upload and analyse LARGE inputs at the same time and read the results; the API process is measured on its
    own (aggregate memory), separately from the run processes."""
    big_wb = F.package({'xl/worksheets/sheet1.xml': F.huge_cells_sheet(6_000_000)}, level=9)       # 20 MB upload, ~200 MB sheet XML
    lim_wb = F.package({'xl/worksheets/sheet1.xml': F.huge_cells_sheet(1_000_000, formulas_every=5)}, level=9)
    market = F.csv_many_rows(50_000)
    out = {}
    with S.Server(engine=True, PERCOLLATE_RUN_TIMEOUT_SECONDS='600') as srv:
        smp = ApiSampler(srv); base_api = S.proc_rss_kb(srv.proc.pid) // 1024; t0 = time.time(); errors = []

        def flow(i):
            c = srv.client(timeout=900); S.register(c, f'big{i}@example.com'); pid = S.project(c, f'Big {i}')
            res = {}
            for name, data, cat in (('over.xlsx', big_wb, 'financial_workbook'), ('limit.xlsx', lim_wb, 'financial_workbook'), ('bids.csv', market, 'auction_data')):
                r = S.upload(c, pid, f'{i}_{name}', data, cat)
                if r.status_code != 201: res[name] = f'upload {r.status_code}'; continue
                sid = r.json()['document']['id']
                if cat == 'financial_workbook':
                    a = S.wait_run(c, pid, c.post(f'/api/projects/{pid}/workbooks/{sid}/analysis').json()['id'], 900); res[name] = a['status']
                    if a['status'] not in ('succeeded', 'blocked'): errors.append({'user': i, 'file': name, 'error': a.get('error'), 'meta': a.get('execution_metadata')})
                    if a['status'] == 'succeeded':
                        for path in ('', '/sheets', '/issues'): c.get(f'/api/projects/{pid}/workbooks/{sid}{path}')
                        c.get(f'/api/projects/{pid}/workbooks/{sid}/cells', params={'sheet': 'Data', 'range': 'A1:T50'})
                        c.get(f'/api/projects/{pid}/workbooks/{sid}/dependencies', params={'cell': 'Data!A2'})
                else:
                    a = S.wait_run(c, pid, c.post(f'/api/projects/{pid}/market/analysis').json()['id'], 900); res[name] = a['status']
                    for k in range(3): c.get(f'/api/projects/{pid}/market'); c.get(f'/api/projects/{pid}/market/records', params={'limit': 500, 'offset': k * 500})
            return res
        with ThreadPoolExecutor(users) as ex:
            res = list(ex.map(flow, range(users)))
        out['wall_seconds'] = round(time.time() - t0, 1); out['api_baseline_mb'] = base_api; out.update(smp.close())
        out['outcomes'] = sorted({json.dumps(r, sort_keys=True) for r in res}); out['errors'] = errors
        out['log_tracebacks'] = srv.log_tail(10_000_000).count('Traceback')
    out['safe'] = all(json.loads(o) == {'over.xlsx': 'blocked', 'limit.xlsx': 'succeeded', 'bids.csv': 'succeeded'} for o in out['outcomes']) and out['log_tracebacks'] == 0
    return out


def s8_concurrent_memory_watchdog():
    """4 runs at once (workers=4): two exceed the per-run memory limit, two do not; an unrelated large process runs alongside.
    Only the two offending runs may be stopped; the host keeps its memory."""
    out = {}
    bystander = subprocess.Popen([sys.executable, '-c', 'b = b"x" * (1500 << 20); import time; time.sleep(120)'])
    try:
        with S.Server(engine=False, PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS='true', PERCOLLATE_CALC_WORKERS='4', PERCOLLATE_RUN_MAX_MEMORY_MB='1000') as srv:
            c = srv.client(); S.register(c, 'wd@example.com'); pid = S.project(c, 'Watchdog')
            smp = Sampler(srv)
            spec = [('hog1', 2500, 20), ('ok1', 300, 5), ('hog2', 2500, 20), ('ok2', 300, 5)]
            ids = {n: c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'allocate', 'values': [mb], 'seconds': s}}).json()['id'] for n, mb, s in spec}
            fin = {n: S.wait_run(c, pid, rid, 120) for n, rid in ids.items()}
            out.update(smp.close())
            out['runs'] = {n: {'status': r['status'], 'code': (r.get('error') or {}).get('code'), 'peak_rss_mb': r['execution_metadata'].get('peak_rss_mb')} for n, r in fin.items()}
            out['server_alive'] = srv.proc.poll() is None
        out['bystander_alive'] = bystander.poll() is None
    finally:
        bystander.kill()
    r = out['runs']
    out['safe'] = (r['hog1']['code'] == r['hog2']['code'] == 'LIMIT_EXCEEDED' and r['ok1']['status'] == r['ok2']['status'] == 'succeeded'
                   and out['bystander_alive'] and out['server_alive'] and out['peak_tree_rss_mb'] < 4 * 1024)
    return out


def s9_upload_validation_memory():
    """API-process memory while large workbooks are VALIDATED at upload (no analysis): 1, then 2 concurrent uploads of a 20 MB
    file whose worksheet XML expands to ~200 MB. Used for the before/after comparison of streaming validation."""
    big = F.package({'xl/worksheets/sheet1.xml': F.huge_cells_sheet(6_000_000)}, level=9)
    out = {'upload_mb': round(len(big) / 1e6, 1)}
    with S.Server(engine=False) as srv:
        c = srv.client(timeout=600); S.register(c, 'up@example.com'); pid = S.project(c, 'Upload')
        for n in (1, 2):
            smp = ApiSampler(srv); t0 = time.time()
            with ThreadPoolExecutor(n) as ex:
                codes = list(ex.map(lambda i: S.upload(srv.client(timeout=600) if False else c, pid, f'u{n}_{i}.xlsx', big, 'financial_workbook').status_code, range(n)))
            out[f'concurrent_{n}'] = {'http': codes, 'seconds': round(time.time() - t0, 1), **smp.close()}
    out['safe'] = all(v['http'] == [201] * int(k[-1]) for k, v in out.items() if k.startswith('concurrent_'))
    return out


CASES.update({'s9_upload_validation_memory': s9_upload_validation_memory})
CASES.update({'s7_concurrent_large_inputs': s7_concurrent_large_inputs, 's8_concurrent_memory_watchdog': s8_concurrent_memory_watchdog})


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:])
