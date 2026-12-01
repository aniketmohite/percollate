"""Run every candidate engine over the fixture corpus and classify each check against INDEPENDENT expected values.

Classification per check:
  correct   - value equals the independent expectation (numeric tolerance max(1e-9, 1e-7*|x|))
  blocked   - engine returned an error / unsupported / missing flag where a value was expected (safe)
  diff_err  - expected an Excel error, engine returned a different error (safe, but semantics differ)
  incorrect - engine returned a non-error value that is wrong  ==> SILENT WRONG RESULT
  rejected  - invalid file refused at load (correct behaviour for invalid inputs)
  accepted_invalid - invalid file loaded without error (bad)
Usage: .venv/bin/python -I harness/run_matrix.py [engine ...]
"""
import datetime as dt, json, shutil, sys, time, tempfile, traceback
from pathlib import Path
HERE = Path(__file__).resolve().parent; P1 = HERE.parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(P1 / 'fixtures')); sys.path.insert(0, str(P1.parent / 'phase-0'))
from engines import ENGINES, LoadError, FormulasLib
import xlsx_inspect

EXP = json.load(open(P1 / 'fixtures' / 'expected.json'))
GEN = P1 / 'fixtures' / 'generated'
OUT = P1 / 'out'; OUT.mkdir(exist_ok=True)
TODAY = (dt.date.today() - dt.date(1899, 12, 30)).days
FLAGGED = {'UNSUPPORTED', 'MISSING', 'ENGINE_ERROR', 'TIMEOUT', 'CIRCULAR'}


def is_err(v):
    return isinstance(v, str) and (v.startswith('#') or v in FLAGGED)


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def classify(exp, got, must_flag=False):
    if exp is None:
        return 'blocked' if (got is None or is_err(got)) else 'incorrect'
    if isinstance(exp, str) and exp.startswith('#'):
        if got == exp: return 'correct'
        return 'diff_err' if is_err(got) else 'incorrect'
    if exp == 'volatile:today':
        return 'correct' if (num(got) and int(got) == TODAY) else ('blocked' if is_err(got) else 'incorrect')
    if exp == 'volatile:unit':
        return 'correct' if (num(got) and 0 <= got < 1) else ('blocked' if is_err(got) else 'incorrect')
    if is_err(got) or got is None: return 'blocked'
    if num(exp):
        return 'correct' if (num(got) and abs(got - exp) <= max(1e-9, 1e-7 * abs(exp))) else 'incorrect'
    return 'correct' if got == exp else 'incorrect'


def cached_values(path):
    """Engine-independent read of cached values (for the cache-consistency check)."""
    j = OUT / 'cache_tmp.json'
    try:
        xlsx_inspect.main(str(path), str(j)); d = json.load(open(j))
        return {f"{s['name']}!{c['ref']}": c['value'] for s in d['sheets'] for c in s['cells'] if c['formula'] is not None}
    except Exception:
        return {}


def input_value(path, key):
    j = OUT / 'input_tmp.json'; xlsx_inspect.main(str(path), str(j)); d = json.load(open(j))
    s, c = key.rsplit('!', 1)
    return [x['value'] for sh in d['sheets'] if sh['name'] == s for x in sh['cells'] if x['ref'] == c][0]


def goal_seek(eng, h, g):
    """Illinois (regula falsi) on a bracket around the current value; counts recalculations."""
    n = 0
    def f(x):
        nonlocal n; n += 1
        v = eng.recalc(h, {g['input']: x}, [g['output']]).values[g['output']]
        if not num(v): raise ValueError(f'non-numeric output {v!r}')
        return v - g['target']
    x0 = g['x0']; lo, hi = x0 / 1.25, x0 * 1.25
    flo, fhi = f(lo), f(hi)
    for _ in range(3):                       # expand the bracket if the target is outside it
        if flo * fhi <= 0: break
        lo, hi = lo / 1.25, hi * 1.25; flo, fhi = f(lo), f(hi)
    if flo * fhi > 0: return None, n, 'no bracket'
    side = 0
    for _ in range(60):
        x = (lo * fhi - hi * flo) / (fhi - flo); fx = f(x)
        if abs(fx) < 1e-9 or abs(hi - lo) < 1e-9: return x, n, 'ok'
        if fx * fhi > 0:
            hi, fhi = x, fx
            if side == -1: flo /= 2
            side = -1
        else:
            lo, flo = x, fx
            if side == 1: fhi /= 2
            side = 1
    return x, n, 'max-iter'


def run_engine(name):
    eng = ENGINES[name]()
    rows = []
    for fx, e in EXP.items():
        if fx == 'W11_scale.xlsx': continue
        src = GEN / fx
        wd = Path(tempfile.mkdtemp(prefix=f'{name}_', dir=OUT))
        rec = dict(engine=name, fixture=fx, kind=e['kind'], checks=[])
        try:
            t = time.perf_counter(); h = eng.load(src, wd); rec['load_ms'] = (time.perf_counter() - t) * 1000
        except LoadError as ex:
            rec['load_error'] = str(ex)[:200]
            rec['checks'].append(dict(id='load', cls='rejected' if e.get('must_reject') else 'blocked', got=str(ex)[:120]))
            rows.append(rec); shutil.rmtree(wd, ignore_errors=True); continue
        except Exception as ex:
            rec['load_error'] = f'UNEXPECTED {type(ex).__name__}: {ex}'[:200]
            rec['checks'].append(dict(id='load', cls='rejected' if e.get('must_reject') else 'blocked', got=rec['load_error']))
            rows.append(rec); shutil.rmtree(wd, ignore_errors=True); continue
        if e.get('must_reject'):
            rec['checks'].append(dict(id='load', cls='accepted_invalid')); rows.append(rec); eng.close(h); shutil.rmtree(wd, ignore_errors=True); continue
        try:
            rec['capabilities'] = eng.capabilities(h)
            outs = list(e['outputs'])
            t = time.perf_counter(); r = eng.recalc(h, {}, outs); rec['recalc_ms'] = (time.perf_counter() - t) * 1000
            for k in outs:
                rec['checks'].append(dict(id=f'base:{e.get("labels", {}).get(k, k)}', cls=classify(e['outputs'][k], r.values.get(k), e.get('must_flag')),
                                          exp=e['outputs'][k], got=r.values.get(k), flag=r.flags.get(k)))
            # cache-consistency signal (harness-level, engine-independent read of cached values)
            cache = cached_values(src)
            mism = [k for k in outs if k in cache and num(cache[k]) and num(r.values.get(k)) and abs(cache[k] - r.values[k]) > max(1e-9, 1e-7 * abs(cache[k]))]
            rec['cache_present'] = any(cache.get(k) is not None for k in outs)
            rec['cache_mismatch'] = mism
            for sc in e.get('scenarios', []):
                if not sc.get('expected'):
                    rec['checks'].append(dict(id=f"scen:{sc['id']}", cls='skipped_no_reference')); continue
                t = time.perf_counter(); rs = eng.recalc(h, sc['overrides'], list(sc['expected'])); ms = (time.perf_counter() - t) * 1000
                for k, v in sc['expected'].items():
                    rec['checks'].append(dict(id=f"scen:{sc['id']}:{k}", cls=classify(v, rs.values.get(k)), exp=v, got=rs.values.get(k), ms=ms,
                                              flag=rs.flags.get(k), engine_errors=rs.engine_errors[:1]))
            if e.get('goal_seek'):
                g = dict(e['goal_seek']); g['x0'] = input_value(src, g['input']); t = time.perf_counter()
                try:
                    x, n, st = goal_seek(eng, h, g)
                except Exception as ex:
                    x, n, st = None, 0, f'error {ex}'
                ms = (time.perf_counter() - t) * 1000
                cls = 'correct' if (x is not None and abs(x - g['expected']) <= g['tol']) else ('blocked' if x is None else 'incorrect')
                rec['checks'].append(dict(id='goal_seek', cls=cls, exp=g['expected'], got=x, recalcs=n, ms=ms, status=st))
        except Exception as ex:
            rec['harness_error'] = traceback.format_exc()[-400:]
        finally:
            eng.close(h); shutil.rmtree(wd, ignore_errors=True)
        rows.append(rec)
    return rows


def main(names):
    allrows = []
    for n in names:
        t = time.perf_counter(); rows = run_engine(n)
        print(f'{n}: {len(rows)} fixtures in {time.perf_counter() - t:.1f}s')
        allrows += rows
    prev = json.load(open(OUT / 'matrix.json')) if (OUT / 'matrix.json').exists() else []
    keep = [r for r in prev if r['engine'] not in names]
    json.dump(keep + allrows, open(OUT / 'matrix.json', 'w'), indent=1, default=str)


if __name__ == '__main__':
    main(sys.argv[1:] or list(ENGINES))
