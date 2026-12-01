"""Phase 0 financial experiments on the SAMPLE workbook.

(A) indep(): an independent first-principles model written from the business logic (NOT from the workbook's
    formulas). It is deliberately sample-specific: it exists only as a reference to cross-check the evaluator.
(B) Scenario propagation, goal seek, scenario table, defect impact, sensitivity and MW invariance, using
    mini_eval on the parsed workbook (in-memory overrides; the original file is never touched).

Cell addresses below refer to the sample workbook ONLY. This is analysis code, never application logic.
Usage: python3 -I experiments.py"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import BID_MODEL_JSON
from mini_eval import Workbook, irr


def indep(tariff=2.62, mw=200, cuf=0.31, dcac=1.4, degr=0.005, loss=0.015, capex_mult=1.0, debt=0.70, rate=0.0925,
          tenor=18, om=7.0, omesc=0.03, tax=0.2517, dep_life=25, success=1.0, years=25, insurance=0.0,
          om_y6_override=None):
    """Independent reference model. om_y6_override replicates the sample's hardcoded year-6 O&M (INR Cr)."""
    equip = (145 + 30) * dcac + 22 + 40                      # INR lakh/MW(AC)
    sub = equip + equip * 0.089 + 28 + 15 + 25 + 20
    capex_lakh_mw = sub * 1.02 + success
    cost = mw * capex_lakh_mw * capex_mult / 100              # INR Cr
    D = cost * debt; E = cost - D
    bal = D; eq = [-E]; prj = [-cost]; dscr = []
    for y in range(1, years + 1):
        gen = mw * cuf * 8760 * (1 - degr) ** (y - 1) / 1000 * (1 - loss)   # MU
        rev = gen * tariff / 10                                            # INR Cr
        omc = mw * om * (1 + omesc) ** (y - 1) / 100
        if om_y6_override is not None and y == 6:
            omc = om_y6_override
        ebitda = rev - omc - cost * insurance
        intr = bal * rate; prin = D / tenor if y <= tenor else 0
        pbt = ebitda - intr - cost / dep_life
        tx = max(0, pbt * tax)
        prj.append(ebitda - tx); eq.append(ebitda - intr - prin - tx)
        if intr + prin > 1e-4:
            dscr.append((ebitda - tx) / (intr + prin))
        bal -= prin
    return dict(cost=cost, eirr=irr(eq), pirr_full=irr(prj), pirr_excl_last=irr(prj[:-1]),
                mindscr=min(dscr), avgdscr=sum(dscr) / len(dscr))


def bisect(f, target, lo=1.5, hi=4.5, n=80):
    for _ in range(n):
        mid = (lo + hi) / 2
        if f(mid) < target: lo = mid
        else: hi = mid
    return (lo + hi) / 2


def wb_outputs(wb):
    return {k: wb.value('Returns', r) for k, r in
            [('eirr', 'C8'), ('pirr', 'C9'), ('mindscr', 'C10'), ('avgdscr', 'C12'), ('rev1', 'C13')]}


def wb_eirr(wb, tariff, extra=None):
    wb.overrides.clear(); wb.cache.clear()
    for k, v in (extra or {}).items():
        wb.set(*k, v)
    wb.set('Inputs', 'C12', tariff)
    return wb.value('Returns', 'C8')


def main():
    base = indep(om_y6_override=14.0)
    print('INDEPENDENT (replicating hardcode):', {k: round(v, 6) for k, v in base.items()})
    wb = Workbook(BID_MODEL_JSON)
    print('WORKBOOK RECALC baseline:     ', {k: round(v, 6) for k, v in wb_outputs(wb).items()})

    t = time.perf_counter(); wb.set('Inputs', 'C12', 2.70); o = wb_outputs(wb); dt = (time.perf_counter() - t) * 1000
    print(f'Tariff 2.70 -> eirr {o["eirr"]:.6f} pirr {o["pirr"]:.6f} mindscr {o["mindscr"]:.6f} ({dt:.1f} ms); '
          f'independent eirr {indep(tariff=2.70, om_y6_override=14.0)["eirr"]:.6f}')

    t = time.perf_counter(); ts = bisect(lambda tf: wb_eirr(wb, tf), 0.14)
    print(f'Tariff for 14% equity IRR (as-is): {ts:.4f} [{(time.perf_counter() - t) * 1000:.0f} ms / 80 recalcs]')
    for sc in (2, 3):
        print(f'  Scenario {sc}: tariff@14% = {bisect(lambda tf: wb_eirr(wb, tf, {("Inputs", "C5"): float(sc)}), 0.14):.4f}; '
              f'eIRR@2.62 = {wb_eirr(wb, 2.62, {("Inputs", "C5"): float(sc)}):.4%}')

    fixed = indep(); ins = indep(insurance=0.0025)
    print('\nDefect impact at 2.62 (independent model):')
    print(f'  as-is eIRR {base["eirr"]:.4%} | fix yr-6 O&M {fixed["eirr"]:.4%} | + insurance {ins["eirr"]:.4%} (minDSCR {ins["mindscr"]:.4f})')
    print(f'  project IRR full 25 yrs {base["pirr_full"]:.4%} vs workbook range {base["pirr_excl_last"]:.4%}')
    ind = lambda **kw: bisect(lambda tf: indep(tariff=tf, **kw)['eirr'], 0.14)
    print(f'  tariff@14%: as-is {ind(om_y6_override=14.0):.4f} | fix O&M {ind():.4f} | fix O&M + insurance {ind(insurance=0.0025):.4f}')

    print('\nSensitivity of equity IRR to +/-10% (as-is):')
    b = base['eirr']
    for k, v in [('cuf', 0.31), ('capex_mult', 1.0), ('rate', 0.0925), ('om', 7.0), ('debt', 0.70),
                 ('degr', 0.005), ('tariff', 2.62), ('tax', 0.2517)]:
        lo = indep(**{k: v * 0.9, 'om_y6_override': 14.0})['eirr']; hi = indep(**{k: v * 1.1, 'om_y6_override': 14.0})['eirr']
        print(f'  {k:11} -10%: {lo - b:+.2%}   +10%: {hi - b:+.2%}')

    print('\nMW invariance (workbook as-is vs year-6 O&M scaled):')
    for mw in (50, 100, 200, 700):
        wb.overrides.clear(); wb.cache.clear(); wb.set('Inputs', 'C6', float(mw)); a = wb.value('Returns', 'C8')
        wb.set('CashFlow', 'I10', -mw * 7 * 1.03 ** 5 / 100); f = wb.value('Returns', 'C8')
        print(f'  {mw:4d} MW: as-is {a:.4%}  scaled {f:.4%}')


if __name__ == '__main__':
    main()
