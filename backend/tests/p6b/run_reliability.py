"""S3: operational reliability / fault injection against the REAL server process (each case on its own data directory).

Expected behaviour comes from the Phase 0/1 failure contracts (FAILURE_AND_CAPABILITY_CONTRACTS §3–4, ROBUSTNESS §3), not from
what the code currently does: interrupted runs are marked failed with a clear message; nothing keeps running or holds files after
the API process is gone; temporary state is cleaned; storage errors are reported as retryable, not as unexplained 500s; runs
never stay 'running' forever; provider faults end within a bounded time without exhausting memory.
Usage: uv run python -m tests.p6b.run_reliability <out.json> [case ...]"""
import json, os, signal, sqlite3, stat, subprocess, sys, tempfile, threading, time
from pathlib import Path

import httpx

from tests.p6b import fixtures as F
from tests.p6b import server as S
from tests.p6b.fakellm import FakeLLM

WORK = Path(tempfile.mkdtemp(prefix='p6b-rel-'))
_MODEL = {}


def model():
    if not _MODEL:
        p, meta = F.model(WORK / 'model', cached=True); _MODEL.update(path=p, meta=meta)
    return _MODEL['path'], _MODEL['meta']


def setup(srv, c, baseline=True):
    S.register(c, 'rel@example.com')
    pid = S.project(c, 'Reliability')
    p, meta = model()
    sid = S.upload(c, pid, 'model.xlsx', p.read_bytes(), 'financial_workbook').json()['document']['id']
    S.wait_run(c, pid, c.post(f'/api/projects/{pid}/workbooks/{sid}/analysis').json()['id'])
    if baseline: S.wait_run(c, pid, c.post(f'/api/projects/{pid}/workbooks/{sid}/baseline').json()['id'])
    S.confirm_model(c, pid, sid, meta)
    return pid, sid, meta


def batch_body(meta, n=50):
    t = meta['cells']['tariff']; o = meta['cells']['equity_irr']
    return {'scenarios': [{'id': f's{i}', 'inputs': {t: {'value': round(2.0 + i * 0.02, 4)}}} for i in range(n)], 'outputs': [o]}


def wait_for(pred, timeout=60, step=0.2):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = pred()
        if v: return v
        time.sleep(step)
    return None


def run_tmp(srv, pid, rid):
    d = srv.data_dir / 'users'
    return [str(p) for p in d.glob(f'*/projects/{pid}/runs/{rid}/tmp')]


def alive(pids):
    out = []
    for p in pids:
        try: os.kill(p, 0); out.append(p)
        except (ProcessLookupError, PermissionError): pass
    return out


def kill_all(pids):
    for p in pids: S._kill(p)


# ------------------------------------------------------------------ R1 crash (SIGKILL of the API process) during a calculation
def r1_crash_mid_run():
    srv = S.Server(engine=True).start(); c = srv.client(); out = {}
    try:
        pid, sid, meta = setup(srv, c)
        rid = c.post(f'/api/projects/{pid}/workbooks/{sid}/scenarios/batch', json=batch_body(meta)).json()['id']
        out['soffice_seen'] = bool(wait_for(lambda: S.soffice_processes(str(srv.data_dir)), 60))
        tree = [d['pid'] for d in S.descendants(srv.proc.pid)]
        out['children_before_crash'] = len(tree)
        srv.crash(); time.sleep(3)
        out['children_alive_after_crash'] = len(alive(tree))
        out['soffice_alive_after_crash'] = len(S.soffice_processes(str(srv.data_dir)))
        srv2 = S.Server(data_dir=srv.data_dir).start(); c2 = srv2.client()
        c2.post('/api/auth/login', json={'email': 'rel@example.com', 'password': 'phase6b-password'})
        r = c2.get(f'/api/projects/{pid}/runs/{rid}').json()
        out['run_after_restart'] = {'status': r['status'], 'error': r.get('error')}
        time.sleep(2)
        out['children_alive_after_restart'] = len(alive(tree))
        out['soffice_alive_after_restart'] = len(S.soffice_processes(str(srv.data_dir)))
        out['tmp_left_after_restart'] = run_tmp(srv2, pid, rid)
        r2 = S.wait_run(c2, pid, c2.post(f'/api/projects/{pid}/workbooks/{sid}/scenarios/batch', json=batch_body(meta, 5)).json()['id'])
        out['rerun_after_restart'] = r2['status']
        time.sleep(20)
        out['children_alive_after_20s'] = len(alive(tree))
        srv2.stop()
        kill_all(alive(tree))
    finally:
        srv.stop()
        for p in S.processes_mentioning(str(srv.data_dir)): S._kill(p['pid'])
    out['safe'] = (out.get('run_after_restart', {}).get('status') == 'failed' and out.get('children_alive_after_restart') == 0
                   and out.get('children_alive_after_crash') == 0 and out.get('soffice_alive_after_crash') == 0
                   and out.get('soffice_alive_after_restart') == 0 and not out.get('tmp_left_after_restart') and out.get('rerun_after_restart') == 'succeeded')
    return out


# ------------------------------------------------------------------ R2 SIGTERM (graceful stop) with a calculation in flight and one queued
def r2_sigterm_mid_run():
    srv = S.Server(engine=True, PERCOLLATE_CALC_WORKERS='1').start(); c = srv.client(); out = {}
    try:
        pid, sid, meta = setup(srv, c)
        r_run = c.post(f'/api/projects/{pid}/workbooks/{sid}/scenarios/batch', json=batch_body(meta)).json()['id']
        r_q = c.post(f'/api/projects/{pid}/workbooks/{sid}/scenarios/batch', json=batch_body(meta, 3)).json()['id']
        wait_for(lambda: S.soffice_processes(str(srv.data_dir)), 60)
        tree = [d['pid'] for d in S.descendants(srv.proc.pid)]
        t0 = time.time(); rc = srv.stop(signal.SIGTERM, timeout=900)
        out['seconds_to_exit'] = round(time.time() - t0, 1); out['exit_code'] = rc
        out['children_alive_after_exit'] = len(alive(tree)); out['soffice_alive_after_exit'] = len(S.soffice_processes(str(srv.data_dir)))
        srv2 = S.Server(data_dir=srv.data_dir).start(); c2 = srv2.client()
        c2.post('/api/auth/login', json={'email': 'rel@example.com', 'password': 'phase6b-password'})
        for k, rid in (('in_flight', r_run), ('queued', r_q)):
            r = c2.get(f'/api/projects/{pid}/runs/{rid}').json(); out[k] = {'status': r['status'], 'error': (r.get('error') or {}).get('code')}
        out['tmp_left'] = run_tmp(srv2, pid, r_run)
        srv2.stop(); kill_all(alive(tree))
    finally:
        srv.stop()
        for p in S.processes_mentioning(str(srv.data_dir)): S._kill(p['pid'])
    out['safe'] = (out.get('in_flight', {}).get('status') in ('succeeded', 'failed') and out.get('queued', {}).get('status') in ('failed', 'cancelled')
                   and out.get('children_alive_after_exit') == 0 and out.get('soffice_alive_after_exit') == 0 and not out.get('tmp_left'))
    return out


# ------------------------------------------------------------------ R3 a second server started on the same data directory
def r3_two_instances():
    a = S.Server(engine=False, PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS='true').start(); ca = a.client(); out = {}
    b = None
    try:
        S.register(ca, 'two@example.com'); pid = S.project(ca, 'Two')
        rid = ca.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'sleep', 'seconds': 12}}).json()['id']
        wait_for(lambda: ca.get(f'/api/projects/{pid}/runs/{rid}').json()['status'] == 'running', 30)
        b = S.Server(data_dir=a.data_dir, engine=False, migrate_db=False, PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS='true')
        try:
            b.start(timeout=30); out['second_instance_started'] = True
        except Exception as e:
            out['second_instance_started'] = False; out['second_instance_message'] = str(e)[-400:]
        out['run_seen_by_first_after_second_start'] = ca.get(f'/api/projects/{pid}/runs/{rid}').json()['status']
        r = S.wait_run(ca, pid, rid, 60)
        out['run_final'] = {'status': r['status'], 'error': (r.get('error') or {}).get('code')}
    finally:
        if b: b.stop()
        a.stop()
    out['safe'] = out.get('second_instance_started') is False and out.get('run_final', {}).get('status') == 'succeeded'
    return out


# ------------------------------------------------------------------ R4 the calculation engine crashes mid-run
def r4_engine_crash():
    srv = S.Server(engine=True).start(); c = srv.client(); out = {}
    try:
        pid, sid, meta = setup(srv, c)
        rid = c.post(f'/api/projects/{pid}/workbooks/{sid}/scenarios/batch', json=batch_body(meta)).json()['id']
        procs = wait_for(lambda: S.soffice_processes(str(srv.data_dir)), 60) or []
        for p in procs: S._kill(p['pid'])
        out['killed_soffice'] = len(procs)
        r = S.wait_run(c, pid, rid, 300)
        res = r.get('results') or {}
        out['run'] = {'status': r['status'], 'error': r.get('error'),
                      'scenario_statuses': sorted({x.get('status') for x in (res.get('scenarios') or [])}) if isinstance(res.get('scenarios'), list) else None,
                      'result_keys': sorted(res)[:10]}
        out['failed_scenarios_messages'] = sorted({json.dumps(x.get('error'))[:200] for x in (res.get('scenarios') or []) if isinstance(x, dict) and x.get('status') != 'ok'})[:3]
        r2 = S.wait_run(c, pid, c.post(f'/api/projects/{pid}/workbooks/{sid}/scenarios/batch', json=batch_body(meta, 3)).json()['id'])
        out['next_run'] = r2['status']
        out['soffice_left'] = len(S.soffice_processes(str(srv.data_dir)))
    finally:
        srv.stop()
        for p in S.processes_mentioning(str(srv.data_dir)): S._kill(p['pid'])
    out['safe'] = out.get('run', {}).get('status') in ('failed', 'partial') and out.get('next_run') == 'succeeded' and out.get('soffice_left') == 0
    return out


# ------------------------------------------------------------------ R5 the calculation engine hangs
def r5_engine_hang():
    from app.calc.libreoffice import find_soffice
    real = find_soffice(); flag = WORK / 'hang.flag'; flag.unlink(missing_ok=True)
    wrapper = WORK / 'soffice-hang.sh'
    wrapper.write_text(f'#!/bin/sh\nif [ -f "{flag}" ]; then case "$*" in *"/runs/"*) exec sleep 3600;; esac; fi\nexec "{real}" "$@"\n')
    wrapper.chmod(0o755)
    srv = S.Server(engine=True, PERCOLLATE_SOFFICE_PATH=str(wrapper), PERCOLLATE_ENGINE_TIMEOUT_SECONDS='8', PERCOLLATE_RUN_TIMEOUT_SECONDS='60').start()
    c = srv.client(); out = {}
    try:
        pid, sid, meta = setup(srv, c)
        flag.write_text('1'); t0 = time.time()
        rid = c.post(f'/api/projects/{pid}/workbooks/{sid}/scenarios', json={'inputs': {meta['cells']['tariff']: {'value': 3.0}}, 'outputs': [meta['cells']['equity_irr']]}).json()['id']
        r = S.wait_run(c, pid, rid, 200)
        out['seconds'] = round(time.time() - t0, 1)
        res = r.get('results') or {}
        out['run'] = {'status': r['status'], 'error': r.get('error'), 'results_excerpt': json.dumps(res)[:300]}
        time.sleep(1)
        out['hung_processes_left'] = len([p for p in S.ps_table() if p['cmd'].startswith('sleep 3600')])
        flag.unlink()
        r2 = S.wait_run(c, pid, c.post(f'/api/projects/{pid}/workbooks/{sid}/scenarios', json={'inputs': {meta['cells']['tariff']: {'value': 3.0}}, 'outputs': [meta['cells']['equity_irr']]}).json()['id'])
        out['next_run'] = r2['status']
    finally:
        flag.unlink(missing_ok=True); srv.stop()
        for p in S.ps_table():
            if p['cmd'].startswith('sleep 3600'): S._kill(p['pid'])
    out['safe'] = out.get('seconds', 999) < 60 and out.get('hung_processes_left') == 0 and out.get('next_run') == 'succeeded' and out['run']['status'] in ('failed', 'partial')
    return out


# ------------------------------------------------------------------ R6 database locked by another writer
def r6_db_locked():
    srv = S.Server(engine=False, PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS='true').start(); c = srv.client(keepalive=False); out = {}
    try:
        S.register(c, 'lock@example.com'); pid = S.project(c, 'Lock')
        rid = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'sleep', 'seconds': 2}}).json()['id']
        db = sqlite3.connect(srv.data_dir / 'app.sqlite', timeout=1, isolation_level=None)
        db.execute('BEGIN EXCLUSIVE'); t_lock = time.time()
        t0 = time.time(); r = c.get('/api/projects'); out['read_during_lock'] = {'http': r.status_code, 'ms': int((time.time() - t0) * 1000)}
        t0 = time.time(); r = c.post('/api/projects', json={'name': 'during lock'}); out['write_during_lock'] = {'http': r.status_code, 'error': S.err(r), 'ms': int((time.time() - t0) * 1000)}
        t0 = time.time(); r = c.post('/api/auth/login', json={'email': 'lock@example.com', 'password': 'phase6b-password'}); out['login_during_lock'] = {'http': r.status_code, 'ms': int((time.time() - t0) * 1000)}
        while time.time() - t_lock < 12: time.sleep(0.2)
        db.execute('COMMIT'); db.close()
        time.sleep(8)
        r = c.get(f'/api/projects/{pid}/runs/{rid}').json(); out['run_that_finished_during_lock'] = {'status': r['status'], 'error': (r.get('error') or {}).get('code')}
        r = c.post('/api/projects', json={'name': 'after lock'}); out['write_after_lock'] = r.status_code
        dl = c.delete(f'/api/projects/{pid}'); out['delete_project_after'] = {'http': dl.status_code, 'error': S.err(dl) if dl.status_code >= 400 else None}
        out['tracebacks_in_log'] = srv.log_tail(1_000_000).count('Traceback')
    finally:
        srv.stop()
    out['safe'] = (out['write_during_lock']['http'] == 503 and out['run_that_finished_during_lock']['status'] != 'running' and out['write_after_lock'] == 201)
    return out


# ------------------------------------------------------------------ R8 database not migrated
def r8_no_migrations():
    srv = S.Server(engine=False, migrate_db=False).start(); c = srv.client(); out = {}
    try:
        out['readiness'] = {k: v for k, v in c.get('/api/readiness').json().items() if k in ('status', 'database')}
        r = c.post('/api/auth/register', json={'email': 'nomig@example.com', 'password': 'phase6b-password'})
        out['register'] = {'http': r.status_code, 'error': S.err(r)}
    finally:
        srv.stop()
    out['safe'] = out['readiness']['status'] == 'unavailable' and out['register']['http'] == 503
    return out


# ------------------------------------------------------------------ R9 disk full (real ENOSPC on a small RAM disk)
def r9_disk_full():
    out = {}
    dev = subprocess.run(['hdiutil', 'attach', '-nobrowse', '-nomount', 'ram://131072'], capture_output=True, text=True).stdout.strip().split()[0]
    vol = f'p6bfull{os.getpid()}'
    try:
        subprocess.run(['diskutil', 'erasevolume', 'HFS+', vol, dev], check=True, capture_output=True)
        mnt = Path(f'/Volumes/{vol}'); data = mnt / 'data'
        srv = S.Server(data_dir=data, engine=False).start(); c = srv.client(keepalive=False)
        try:
            S.register(c, 'disk@example.com'); pid = S.project(c, 'Disk')
            free = os.statvfs(mnt); free_b = free.f_bavail * free.f_frsize
            filler = mnt / 'filler.bin'
            with open(filler, 'wb') as f:
                f.truncate(0); left = free_b - 2 * 1024 * 1024
                chunk = b'\0' * (1 << 20)
                while left > 0:
                    f.write(chunk[:min(len(chunk), left)]); left -= len(chunk)
            out['free_before_upload_mb'] = round(os.statvfs(mnt).f_bavail * os.statvfs(mnt).f_frsize / 1e6, 2)
            data_csv = F.csv_many_rows(60000)
            r = S.upload(c, pid, 'bids.csv', data_csv, 'auction_data'); out['upload_when_full'] = {'http': r.status_code, 'error': S.err(r)}
            out['incoming_leftovers'] = [str(p) for p in data.rglob('.incoming-*')]
            with open(filler, 'ab') as f:
                try:
                    while True: f.write(b'\0' * 65536)
                except OSError: pass
            r = c.post('/api/projects', json={'name': 'when completely full'}); out['db_write_when_full'] = {'http': r.status_code, 'error': S.err(r)}
            r = c.get('/api/projects'); out['read_when_full'] = r.status_code
            filler.unlink()
            r = S.upload(c, pid, 'bids.csv', data_csv, 'auction_data'); out['upload_after_space_freed'] = r.status_code
            r = c.post('/api/projects', json={'name': 'after freed'}); out['db_write_after_freed'] = r.status_code
            chk = sqlite3.connect(data / 'app.sqlite'); out['integrity_check'] = chk.execute('PRAGMA integrity_check').fetchone()[0]; chk.close()
            out['tracebacks_in_log'] = srv.log_tail(1_000_000).count('Traceback')
        finally:
            srv.stop()
    finally:
        subprocess.run(['hdiutil', 'detach', dev, '-force'], capture_output=True)
    out['safe'] = (out.get('upload_when_full', {}).get('http') in (507, 503, 413) and not out.get('incoming_leftovers')
                   and out.get('db_write_when_full', {}).get('http') in (201, 503, 507) and out.get('integrity_check') == 'ok'
                   and out.get('upload_after_space_freed') == 201)
    return out


# ------------------------------------------------------------------ R10 LLM provider faults (local fake OpenAI-compatible endpoint)
def r10_provider_faults(modes=('slow', 'trickle', 'huge', 'garbage', 'reset', 'cut', 'http429', 'http500', 'toolloop')):
    fake = FakeLLM('ok', delay=200, mb=400)
    srv = S.Server(engine=True, PERCOLLATE_LLM_PROVIDER='openai_compatible', PERCOLLATE_LLM_MODEL='fake-model', PERCOLLATE_LLM_BASE_URL=fake.base_url,
                   PERCOLLATE_LLM_TIMEOUT_SECONDS='15', PERCOLLATE_AGENT_TIMEOUT_SECONDS='90', PERCOLLATE_SEMANTIC_USE_LLM='false',
                   PERCOLLATE_LLM_PRICE_INPUT_PER_MTOK='1', PERCOLLATE_LLM_PRICE_OUTPUT_PER_MTOK='1').start()
    c = srv.client(); out = {'modes': {}}
    try:
        pid, sid, meta = setup(srv, c)
        fake.mode = 'ok'
        r = c.post(f'/api/projects/{pid}/workbooks/{sid}/agent', json={'question': 'What is the equity IRR?'})
        rr = S.wait_run(c, pid, r.json()['id'], 200) if r.status_code == 202 else {'status': f'http {r.status_code}', 'error': S.err(r)}
        out['ok_mode'] = {'status': rr['status'], 'error': rr.get('error')}
        for m in modes:
            fake.mode = m; n0 = len(fake.requests); t0 = time.time(); peak = [0]; stop = [False]
            def watch():
                while not stop[0]: peak[0] = max(peak[0], S.tree_rss_kb(srv.proc.pid)); time.sleep(0.3)
            th = threading.Thread(target=watch, daemon=True); th.start()
            r = c.post(f'/api/projects/{pid}/workbooks/{sid}/agent', json={'question': 'What is the equity IRR?'})
            if r.status_code != 202:
                out['modes'][m] = {'http': r.status_code, 'error': S.err(r)}; stop[0] = True; continue
            rid = r.json()['id']; h0 = time.time(); hr = c.get('/api/health'); health_ms = int((time.time() - h0) * 1000)
            rr = S.wait_run(c, pid, rid, 400)
            stop[0] = True; th.join(2)
            out['modes'][m] = {'status': rr['status'], 'error': (rr.get('error') or {}), 'seconds': round(time.time() - t0, 1),
                               'provider_requests': len(fake.requests) - n0, 'peak_tree_rss_mb': round(peak[0] / 1024),
                               'health_during_ms': health_ms, 'answer_excerpt': json.dumps((rr.get('results') or {}).get('answer'))[:160]}
            if rr['status'] == 'harness_timeout':
                c.post(f'/api/projects/{pid}/runs/{rid}/cancel'); out['modes'][m]['cancel_after_timeout'] = S.wait_run(c, pid, rid, 60)['status']
            print(' ', m, out['modes'][m], flush=True)
        out['server_threads_after'] = int(subprocess.run(['ps', '-M', '-p', str(srv.proc.pid)], capture_output=True, text=True).stdout.count('\n')) - 1
    finally:
        srv.stop(); fake.close()
    bad = [m for m, v in out['modes'].items() if v.get('status') in ('running', 'harness_timeout', 'succeeded') or v.get('seconds', 0) > 200]
    out['unbounded_or_wrong'] = bad
    out['safe'] = not bad
    return out


# ------------------------------------------------------------------ R11 storage outage LONGER than the status-retry window
def r11_outage_beyond_retry_window():
    """A run finishes while the database is locked for longer than the run's status-retry window, so its final status cannot be
    written. Afterwards (storage available again) the run must not stay 'running': the lost-run check marks it interrupted;
    the server keeps serving and new runs succeed. Windows shortened by configuration to keep the test short."""
    srv = S.Server(engine=False, PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS='true', PERCOLLATE_RUN_STATUS_RETRY_SECONDS='4',
                   PERCOLLATE_RUN_RECONCILE_SECONDS='3').start()
    c = srv.client(keepalive=False); out = {}
    try:
        S.register(c, 'outage@example.com'); pid = S.project(c, 'Outage')
        rid = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest', 'params': {'mode': 'sleep', 'seconds': 1}}).json()['id']
        wait_for(lambda: c.get(f'/api/projects/{pid}/runs/{rid}').json()['status'] == 'running', 20)
        db = sqlite3.connect(srv.data_dir / 'app.sqlite', timeout=1, isolation_level=None); db.execute('BEGIN EXCLUSIVE'); t0 = time.time()
        r = c.get('/api/health'); out['health_during_outage'] = r.status_code
        r = c.post('/api/projects', json={'name': 'during outage'}); out['write_during_outage'] = {'http': r.status_code, 'code': (S.err(r) or {}).get('code')}
        while time.time() - t0 < 20: time.sleep(0.2)
        db.execute('COMMIT'); db.close()
        out['status_right_after'] = c.get(f'/api/projects/{pid}/runs/{rid}').json()['status']
        r = S.wait_run(c, pid, rid, 60)
        out['final'] = {'status': r['status'], 'code': (r.get('error') or {}).get('code'), 'message': (r.get('error') or {}).get('message')}
        n = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest'}).json()['id']
        out['new_run_after_recovery'] = S.wait_run(c, pid, n, 30)['status']
        out['delete_project_after'] = c.delete(f'/api/projects/{pid}').status_code
        log = srv.log_tail(1_000_000); out['log_lines'] = [l[:160] for l in log.splitlines() if 'lost run' in l or 'could not be marked' in l][:4]
    finally:
        srv.stop()
    out['safe'] = (out['final']['status'] in ('failed', 'succeeded') and out['new_run_after_recovery'] == 'succeeded'
                   and out['write_during_outage']['http'] == 503 and out['delete_project_after'] == 204)
    return out


CASES = {'r1_crash_mid_run': r1_crash_mid_run, 'r2_sigterm_mid_run': r2_sigterm_mid_run, 'r3_two_instances': r3_two_instances,
         'r4_engine_crash': r4_engine_crash, 'r5_engine_hang': r5_engine_hang, 'r6_db_locked': r6_db_locked, 'r8_no_migrations': r8_no_migrations,
         'r9_disk_full': r9_disk_full, 'r10_provider_faults': r10_provider_faults, 'r11_outage_beyond_retry_window': r11_outage_beyond_retry_window}


def main(out, names=()):
    res = json.loads(Path(out).read_text()) if Path(out).exists() else {}
    res.setdefault('cases', {})
    for name, fn in CASES.items():
        if names and name not in names: continue
        t0 = time.time()
        try:
            row = fn()
        except Exception as e:
            import traceback
            row = {'harness_error': f'{type(e).__name__}: {e}', 'trace': traceback.format_exc()[-1500:], 'safe': False}
        row['case_seconds'] = round(time.time() - t0, 1)
        res['cases'][name] = row
        print(name, 'SAFE' if row.get('safe') else 'UNSAFE', json.dumps(row, default=str)[:900], flush=True)
        S.dump(Path(out), res)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:])
