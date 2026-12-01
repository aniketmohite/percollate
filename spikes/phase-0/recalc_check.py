"""Recalculate every formula with mini_eval and compare against the workbook's cached values.
Also lists numeric constants that no formula references and writes the static dependency map.
Usage: python3 -I recalc_check.py   (after xlsx_inspect.py has produced out/bid_model.json)"""
import json, sys, time
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from paths import BID_MODEL_JSON, OUT
from mini_eval import Workbook, XLError, Unsupported


def run(json_path=BID_MODEL_JSON, tol=1e-9):
    wb = Workbook(json_path)
    t = time.perf_counter()
    fcells = [k for k, c in wb.cells.items() if c['formula'] is not None]
    mism, unsup, errs = [], [], []
    for k in fcells:
        try:
            v = wb.value(*k)
        except Unsupported as e:
            unsup.append((k, str(e))); continue
        except XLError as e:
            errs.append((k, e.code)); continue
        cv = wb.cells[k]['value']
        if isinstance(v, XLError):
            errs.append((k, v.code)); continue
        if isinstance(cv, float) or isinstance(v, float):
            try:
                if abs(float(v) - float(cv)) > tol * max(1, abs(float(cv))):
                    mism.append((k, v, cv))
            except (TypeError, ValueError):
                mism.append((k, v, cv))
        elif v != cv and not (v in ('', None) and cv in ('', None)):
            mism.append((k, v, cv))
    ms = (time.perf_counter() - t) * 1000
    referenced = set().union(*wb.deps.values()) if wb.deps else set()
    unreferenced = [(f'{s}!{r}', c['value']) for (s, r), c in wb.cells.items()
                    if c['formula'] is None and isinstance(c['value'], float) and (s, r) not in referenced]
    json.dump({f'{a}!{b}': sorted(f'{x}!{y}' for x, y in v) for (a, b), v in wb.deps.items()},
              open(OUT / 'deps.json', 'w'), indent=0)
    return dict(formulas=len(fcells), ms=ms, mismatches=mism, unsupported=unsup, errors=errs, unreferenced=unreferenced)


if __name__ == '__main__':
    r = run()
    print(f"formula cells={r['formulas']} recalculated in {r['ms']:.1f} ms; mismatches={len(r['mismatches'])} "
          f"unsupported={len(r['unsupported'])} errors={len(r['errors'])}")
    for m in r['mismatches'][:20]: print('  MISMATCH', m)
    for u in r['unsupported'][:20]: print('  UNSUPPORTED', u)
    for e in r['errors'][:20]: print('  ERROR', e)
    print('numeric constants not referenced by any formula (excluding year/index rows is up to the reader):')
    for k, v in r['unreferenced']:
        print('  ', k, v)
