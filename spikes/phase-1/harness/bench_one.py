"""Benchmark one engine on one fixture in a FRESH process (so peak RSS is attributable).
Usage: python -I bench_one.py <engine> <fixture> -> prints one JSON line."""
import json, os, resource, shutil, subprocess, sys, tempfile, time
from pathlib import Path
HERE = Path(__file__).resolve().parent; P1 = HERE.parent
sys.path.insert(0, str(HERE))
t_import = time.perf_counter()
from engines import ENGINES
import run_matrix as rm
IMPORT_MS = (time.perf_counter() - t_import) * 1000


def du(p):
    return sum(f.stat().st_size for f in Path(p).rglob('*') if f.is_file())


def main(engine, fixture):
    e = rm.EXP[fixture]; src = rm.GEN / fixture
    eng = ENGINES[engine](timeout=300) if engine == 'C_libreoffice' else ENGINES[engine]()
    wd = Path(tempfile.mkdtemp(prefix='bench_', dir=rm.OUT)); out = dict(engine=engine, fixture=fixture, import_ms=IMPORT_MS)
    try:
        t = time.perf_counter(); h = eng.load(src, wd); out['load_ms'] = (time.perf_counter() - t) * 1000
        out['disk_bytes_after_load'] = du(wd)
        outs = list(e['outputs'])
        t = time.perf_counter(); r = eng.recalc(h, {}, outs); out['recalc_ms'] = (time.perf_counter() - t) * 1000
        out['correct'] = sum(rm.classify(e['outputs'][k], r.values.get(k)) == 'correct' for k in outs); out['n'] = len(outs)
        out['values'] = {k: str(v)[:20] for k, v in r.values.items()}
        sc = (e.get('scenarios') or [{'overrides': {'Out!A3': 1.0}}])[0]
        t = time.perf_counter(); eng.recalc(h, sc['overrides'], outs); out['scenario_ms'] = (time.perf_counter() - t) * 1000
        if e.get('goal_seek'):
            g = dict(e['goal_seek']); g['x0'] = rm.input_value(src, g['input'])
            t = time.perf_counter(); x, n, st = rm.goal_seek(eng, h, g); out['goal_seek_ms'] = (time.perf_counter() - t) * 1000
            out['goal_seek_recalcs'] = n; out['goal_seek_ok'] = x is not None and abs(x - g['expected']) <= g['tol']
        eng.close(h)
    except Exception as ex:
        out['error'] = f'{type(ex).__name__}: {str(ex)[:200]}'
    finally:
        shutil.rmtree(wd, ignore_errors=True)
    out['leftover_files'] = wd.exists()
    ru_self = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss; ru_ch = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    div = 1 if sys.platform == 'darwin' else 1 / 1024   # macOS reports bytes, Linux KiB
    out['peak_rss_self_mb'] = ru_self * div / 1e6 if sys.platform == 'darwin' else ru_self / 1024
    out['peak_rss_children_mb'] = ru_ch * div / 1e6 if sys.platform == 'darwin' else ru_ch / 1024
    print(json.dumps(out))


if __name__ == '__main__':
    import warnings; warnings.filterwarnings('ignore')
    main(sys.argv[1], sys.argv[2])
