"""TEST ORACLE ONLY. Independent first-principles model of the assessment sample (copied from spikes/phase-0/experiments.py,
written from business logic, not from the workbook's formulas). Never imported by application code."""


def irr(cfs):
    f = lambda r: sum(c / (1 + r) ** i for i, c in enumerate(cfs))
    lo, hi = -0.99, 1.0
    for _ in range(300):
        mid = (lo + hi) / 2
        if (f(lo) > 0) == (f(mid) > 0): lo = mid
        else: hi = mid
    return (lo + hi) / 2


def sample(tariff=2.62, mw=200, cuf=0.31, dcac=1.4, degr=0.005, loss=0.015, capex_mult=1.0, debt=0.70, rate=0.0925,
           tenor=18, om=7.0, omesc=0.03, tax=0.2517, dep_life=25, success=1.0, years=25, insurance=0.0, om_y6_override=14.0):
    equip = (145 + 30) * dcac + 22 + 40
    capex_lakh_mw = (equip + equip * 0.089 + 28 + 15 + 25 + 20) * 1.02 + success
    cost = mw * capex_lakh_mw * capex_mult / 100
    D = cost * debt; bal = D; eq = [-(cost - D)]; prj = [-cost]; dscr = []
    for y in range(1, years + 1):
        gen = mw * cuf * 8760 * (1 - degr) ** (y - 1) / 1000 * (1 - loss)
        omc = mw * om * (1 + omesc) ** (y - 1) / 100
        if om_y6_override is not None and y == 6: omc = om_y6_override        # replicates the sample hardcode (absolute INR Cr)
        ebitda = gen * tariff / 10 - omc - cost * insurance
        intr = bal * rate; prin = D / tenor if y <= tenor else 0
        tx = max(0, (ebitda - intr - cost / dep_life) * tax)
        prj.append(ebitda - tx); eq.append(ebitda - intr - prin - tx)
        if intr + prin > 1e-4: dscr.append((ebitda - tx) / (intr + prin))
        bal -= prin
    return {'eirr': irr(eq), 'pirr_wb': irr(prj[:-1]), 'mindscr': min(dscr), 'cost': cost}


def solve(f, target, lo=1.5, hi=4.5):
    for _ in range(100):
        mid = (lo + hi) / 2
        if f(mid) < target: lo = mid
        else: hi = mid
    return (lo + hi) / 2
