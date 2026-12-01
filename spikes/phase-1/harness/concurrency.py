"""Concurrency / isolation test for an engine (bounded worker pool; per-run work dirs and LibreOffice profiles).

Jobs (10): user_a runs 4 scenarios on the same project (W0 sample); user_b runs 3 scenarios on W1, one corrupt file,
one forced-timeout job, and one goal seek. Every result is checked against its own independent expectation, so any
cross-run contamination shows up as a wrong value. Also checks: leftover files, source hashes, ownership echo.
Negative control (LibreOffice): two simultaneous processes sharing ONE profile.
Usage: python -I concurrency.py <engine> [workers]"""
import concurrent.futures as cf, hashlib, json, os, shutil, subprocess, sys, tempfile, time, uuid
from pathlib import Path
HERE = Path(__file__).resolve().parent; P1 = HERE.parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(P1 / 'fixtures')); sys.path.insert(0, str(P1.parent / 'phase-0'))
GEN = P1 / 'fixtures' / 'generated'; CONC = P1 / 'out' / 'conc'


def job(spec):
    import warnings; warnings.filterwarnings('ignore')
    from engines import ENGINES, LoadError
    eng = ENGINES[spec['engine']](timeout=spec.get('timeout', 60)) if spec['engine'] == 'C_libreoffice' else ENGINES[spec['engine']]()
    wd = CONC / spec['user'] / spec['run_id']; wd.mkdir(parents=True)
    out = dict(user=spec['user'], run_id=spec['run_id'], fixture=spec['fixture'], pid=os.getpid(), started=time.time())
    try:
        h = eng.load(GEN / spec['fixture'], wd)
        if spec.get('goal_seek'):
            import run_matrix as rm
            g = dict(rm.EXP[spec['fixture']]['goal_seek']); g['x0'] = rm.input_value(GEN / spec['fixture'], g['input'])
            x, n, st = rm.goal_seek(eng, h, g); out['value'] = x; out['status'] = 'succeeded' if x is not None else 'failed'
        else:
            r = eng.recalc(h, spec['overrides'], [spec['output']])
            out['value'] = r.values.get(spec['output']); out['engine_errors'] = r.engine_errors
            out['status'] = 'failed' if r.engine_errors else 'succeeded'
        eng.close(h)
    except LoadError as e:
        out['status'] = 'failed'; out['error'] = str(e)[:120]
    except Exception as e:
        out['status'] = 'failed'; out['error'] = f'{type(e).__name__}: {e}'[:120]
    finally:
        shutil.rmtree(wd, ignore_errors=True)
    out['leftover'] = wd.exists(); out['finished'] = time.time()
    return out


def main(engine, workers=4):
    import reference as ref
    from experiments import indep
    shutil.rmtree(CONC, ignore_errors=True); CONC.mkdir(parents=True)
    src_hash = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in GEN.glob('*.xlsx')}
    jobs = []
    for t in (2.50, 2.60, 2.70, 2.80):
        jobs.append(dict(user='user_a', fixture='W0_sample.xlsx', overrides={'Inputs!C12': t}, output='Returns!C8',
                         expected=indep(tariff=t, om_y6_override=14.0)['eirr']))
    for t in (2.40, 2.60, 2.90):
        jobs.append(dict(user='user_b', fixture='W1_base.xlsx', overrides={'Assumptions!F4': t}, output='Results!B10',
                         expected=ref.w1(tariff=t)['equity_irr']))
    jobs.append(dict(user='user_b', fixture='W12_truncated.xlsx', overrides={}, output='X!A1', expected='FAIL'))
    jobs.append(dict(user='user_b', fixture='W0_sample.xlsx', overrides={'Inputs!C12': 2.65}, output='Returns!C8',
                     expected='TIMEOUT' if engine == 'C_libreoffice' else indep(tariff=2.65, om_y6_override=14.0)['eirr'], timeout=0.05))
    jobs.append(dict(user='user_a', fixture='W0_sample.xlsx', goal_seek=True, expected=2.6038775754558654))
    for j in jobs: j['engine'] = engine; j['run_id'] = uuid.uuid4().hex[:10]
    t = time.perf_counter()
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(job, j): j for j in jobs}
        res = []
        for f in cf.as_completed(futs):
            j = futs[f]; r = f.result()
            if j['expected'] == 'FAIL': ok = r['status'] == 'failed'
            elif j['expected'] == 'TIMEOUT': ok = r['status'] == 'failed' and ('timeout' in str(r.get('error', '')).lower() or str(r.get('value')) == 'TIMEOUT')
            else: ok = isinstance(r.get('value'), float) and abs(r['value'] - j['expected']) <= max(1e-9, 1e-7 * abs(j['expected'])) \
                       if not j.get('goal_seek') else (r.get('value') is not None and abs(r['value'] - j['expected']) < 5e-5)
            ok_owner = r['user'] == j['user'] and r['run_id'] == j['run_id']
            res.append(dict(r, expected=j['expected'], ok=ok, ownership_ok=ok_owner))
    wall = time.perf_counter() - t
    hashes_ok = all(hashlib.sha256((GEN / n).read_bytes()).hexdigest() == h for n, h in src_hash.items())
    leftovers = [str(p) for p in CONC.rglob('*') if p.is_file()]
    overlap = max(sum(1 for r in res if r['started'] <= x['started'] < r['finished']) for x in res)
    summary = dict(engine=engine, workers=workers, jobs=len(jobs), wall_s=wall, all_ok=all(r['ok'] for r in res),
                   ownership_ok=all(r['ownership_ok'] for r in res), source_hashes_unchanged=hashes_ok,
                   leftover_files=leftovers, max_observed_overlap=overlap, distinct_pids=len({r['pid'] for r in res}),
                   results=[{k: (str(v)[:24] if k == 'value' else v) for k, v in r.items() if k not in ('started', 'finished')} for r in res])
    if engine == 'C_libreoffice':
        summary['shared_profile_negative_control'] = shared_profile_control()
    return summary


def shared_profile_control():
    """Two simultaneous soffice processes on ONE profile: document what happens (expected: one fails or blocks)."""
    from engines import SOFFICE, ensure_profile_template, PROFILE_TEMPLATE
    ensure_profile_template()
    td = Path(tempfile.mkdtemp(dir=CONC)); prof = td / 'shared_profile'; shutil.copytree(PROFILE_TEMPLATE, prof)
    procs = []
    for i in range(2):
        (td / f'o{i}').mkdir(); shutil.copyfile(GEN / 'W1_base.xlsx', td / f'in{i}.xlsx')
        procs.append(subprocess.Popen([SOFFICE, f'-env:UserInstallation=file://{prof}', '--headless', '--norestore', '--nologo',
                                       '--nodefault', '--convert-to', 'xlsx', '--outdir', str(td / f'o{i}'), str(td / f'in{i}.xlsx')],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True))
    out = []
    for i, p in enumerate(procs):
        try:
            p.communicate(timeout=60); out.append(dict(rc=p.returncode, produced=(td / f'o{i}' / f'in{i}.xlsx').exists()))
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, 9); p.communicate(); out.append(dict(rc='timeout-killed', produced=False))
    shutil.rmtree(td, ignore_errors=True)
    return out


if __name__ == '__main__':
    s = main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 4)
    Path(P1 / 'out' / f'concurrency_{sys.argv[1]}.json').write_text(json.dumps(s, indent=1, default=str))
    print(json.dumps({k: v for k, v in s.items() if k != 'results'}, default=str))
    for r in s['results']: print('  ', r['user'], r['run_id'], r['fixture'], r['status'], r.get('value'), 'ok' if r['ok'] else 'NOT OK', r.get('error', ''))
