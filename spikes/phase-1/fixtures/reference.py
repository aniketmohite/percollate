"""Independent reference calculations for Phase 1 fixtures.

Written from fixtures/SPEC.md in plain Python. It never imports or calls any engine under test, and it never reads a
workbook. Function implementations (PMT, IRR, XIRR, NPV, XNPV, EDATE) are also checked against Microsoft's published
documentation examples in DOC_EXAMPLES (see test_reference_against_docs).
"""
import datetime as dt
import math

# --------------------------------------------------------------------------- Excel-equivalent primitives

def pmt(rate, nper, pv, fv=0.0, when=0):
    if rate == 0:
        return -(pv + fv) / nper
    f = (1 + rate) ** nper
    return -(rate * (pv * f + fv)) / ((1 + rate * when) * (f - 1))


def npv(rate, values):
    return sum(v / (1 + rate) ** (i + 1) for i, v in enumerate(values))


def _root(f, lo, hi, n=400):
    flo = f(lo)
    for _ in range(n):
        mid = (lo + hi) / 2; fm = f(mid)
        if (fm > 0) == (flo > 0): lo, flo = mid, fm
        else: hi = mid
    return (lo + hi) / 2


def irr(values):
    if not (any(v < 0 for v in values) and any(v > 0 for v in values)):
        raise ValueError('#NUM!')
    f = lambda r: sum(v / (1 + r) ** i for i, v in enumerate(values))
    # scan for a sign change on a grid, then bisect (unique root for conventional flows)
    grid = [-0.99 + k * 0.01 for k in range(0, 1100)]
    prev = grid[0]
    for r in grid[1:]:
        if (f(prev) > 0) != (f(r) > 0):
            return _root(f, prev, r)
        prev = r
    raise ValueError('#NUM!')


def xnpv(rate, values, dates):
    d0 = dates[0]
    return sum(v / (1 + rate) ** ((d - d0).days / 365.0) for v, d in zip(values, dates))


def xirr(values, dates):
    f = lambda r: xnpv(r, values, dates)
    grid = [-0.99 + k * 0.01 for k in range(0, 1100)]
    prev = grid[0]
    for r in grid[1:]:
        if (f(prev) > 0) != (f(r) > 0):
            return _root(f, prev, r)
        prev = r
    raise ValueError('#NUM!')


def edate(d, months):
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year; m += 1
    last = [31, 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return dt.date(y, m, min(d.day, last))


def eomonth(d, months):
    e = edate(dt.date(d.year, d.month, 1), months + 1)
    return e - dt.timedelta(days=1)


def serial(d):
    return (d - dt.date(1899, 12, 30)).days


# Microsoft documentation examples (support.microsoft.com function pages) used as an external oracle.
DOC_EXAMPLES = {
    'PMT(8%/12,10,10000)': (-1037.032089, 1e-5),
    'NPV(10%,-10000,3000,4200,6800)': (1188.443412, 1e-5),
    'IRR(-70000,12000,15000,18000,21000)': (-0.021244848, 1e-8),
    'IRR(-70000,12000,15000,18000,21000,26000)': (0.086630948, 1e-8),
    'XNPV(9%, MS xirr flows)': (2086.647602, 1e-5),
    'XIRR(MS xirr flows)': (0.373362535, 1e-8),
}
MS_XIRR_VALUES = [-10000, 2750, 4250, 3250, 2750]
MS_XIRR_DATES = [dt.date(2008, 1, 1), dt.date(2008, 3, 1), dt.date(2008, 10, 30), dt.date(2009, 2, 15), dt.date(2009, 4, 1)]


def test_reference_against_docs():
    got = {
        'PMT(8%/12,10,10000)': pmt(0.08 / 12, 10, 10000),
        'NPV(10%,-10000,3000,4200,6800)': npv(0.10, [-10000, 3000, 4200, 6800]),
        'IRR(-70000,12000,15000,18000,21000)': irr([-70000, 12000, 15000, 18000, 21000]),
        'IRR(-70000,12000,15000,18000,21000,26000)': irr([-70000, 12000, 15000, 18000, 21000, 26000]),
        'XNPV(9%, MS xirr flows)': xnpv(0.09, MS_XIRR_VALUES, MS_XIRR_DATES),
        'XIRR(MS xirr flows)': xirr(MS_XIRR_VALUES, MS_XIRR_DATES),
    }
    bad = {k: (got[k], v) for k, (v, tol) in DOC_EXAMPLES.items() if abs(got[k] - v) > tol}
    assert edate(dt.date(2011, 1, 31), 1) == dt.date(2011, 2, 28)
    assert eomonth(dt.date(2011, 1, 1), 1) == dt.date(2011, 2, 28)
    assert not bad, bad
    return got


# --------------------------------------------------------------------------- W1: independent project-finance model

W1_DEFAULTS = dict(
    capacity_mw=150.0, cuf=0.27, degradation_pct=0.4, hours=8760.0, tariff=2.55,
    capex_cr_per_mw=4.10, opex_lakh_per_mw=6.0, opex_esc=0.04, debt_share=0.75, interest=0.095, tenor=15,
    tax=0.25, life=20, disc=0.10, case='P50', cod=dt.date(2028, 4, 1), fin_close=dt.date(2026, 10, 1), years=20,
)
W1_CASES = {'P50': (1.00, 1.00), 'P90': (0.95, 1.03), 'Upside': (1.03, 0.98)}


def w1(**kw):
    p = dict(W1_DEFAULTS, **kw)
    cuf_f, capex_f = W1_CASES[p['case']]
    cost = p['capacity_mw'] * p['capex_cr_per_mw'] * capex_f
    debt = cost * p['debt_share']; equity = cost - debt
    ds = -pmt(p['interest'], p['tenor'], debt)
    bal = debt
    eq = [-equity]; prj = [-cost]; dates = [p['fin_close']]; dscr = []
    for y in range(1, p['years'] + 1):
        gen = p['capacity_mw'] * p['cuf'] * cuf_f * p['hours'] * (1 - p['degradation_pct'] / 100) ** (y - 1) / 1000
        rev = gen * p['tariff'] / 10
        opex = p['capacity_mw'] * p['opex_lakh_per_mw'] * (1 + p['opex_esc']) ** (y - 1) / 100
        ebitda = rev - opex
        d_s = ds if y <= p['tenor'] else 0.0
        intr = bal * p['interest'] if y <= p['tenor'] else 0.0
        prin = d_s - intr
        bal -= prin
        pbt = ebitda - intr - cost / p['life']
        tax = max(0.0, pbt * p['tax'])
        cfads = ebitda - tax
        if d_s > 0: dscr.append(cfads / d_s)
        eq.append(cfads - d_s); prj.append(cfads); dates.append(edate(p['cod'], 12 * y))
    return {
        'project_cost': cost, 'debt': debt, 'annual_debt_service': ds,
        'equity_irr': irr(eq), 'equity_xirr': xirr(eq, dates), 'project_irr': irr(prj),
        'project_npv': prj[0] + npv(p['disc'], prj[1:]), 'project_xnpv': xnpv(p['disc'], prj, dates),
        'min_dscr': min(dscr), 'avg_dscr': sum(dscr) / len(dscr), 'last_cf_date_serial': serial(dates[-1]),
        'year1_revenue': p['capacity_mw'] * p['cuf'] * cuf_f * p['hours'] / 1000 * p['tariff'] / 10,
    }


# --------------------------------------------------------------------------- W7: circular IDC

def w7(cost=1000.0, share=0.7, rate=0.1):
    # debt = share*(cost+idc); idc = rate*debt  -> debt = share*cost/(1-share*rate)
    debt = share * cost / (1 - share * rate)
    return {'debt': debt, 'idc': rate * debt}


# --------------------------------------------------------------------------- W11: scale model

def w11(rows=100, months=480, seed_rate=0.001):
    """Row r, month m: v[r][0] = r+1; v[r][m] = v[r][m-1]*(1+seed_rate*(r%7+1)) + (v[r-1][m] if r>0 else 0)*0.0001
    Output: SUM of last column, and value at last row/last month."""
    prev_row = None; total = 0.0; last = None
    rows_vals = []
    for r in range(rows):
        row = [float(r + 1)]
        g = 1 + seed_rate * (r % 7 + 1)
        for m in range(1, months):
            row.append(row[m - 1] * g + (prev_row[m] * 0.0001 if prev_row is not None else 0.0))
        rows_vals.append(row); prev_row = row
    total = sum(r[-1] for r in rows_vals)
    return {'sum_last_col': total, 'corner': rows_vals[-1][-1]}


if __name__ == '__main__':
    print('doc examples ok:', test_reference_against_docs())
    print('W1 base:', w1())
    print('W7:', w7())
    print('W11:', w11())
