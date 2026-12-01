"""Deterministically generate the Phase 1 engine-evaluation corpus from SPEC.md.

Expected results are written to expected.json from fixtures/reference.py (independent Python) or from hand-derived /
Microsoft-documented values. No engine under test is used here. Generated files: fixtures/generated/ (git-tracked,
small) except the scale workbook which is regenerated on demand.
Usage: .venv/bin/python -I fixtures/generate.py
"""
import datetime as dt, hashlib, io, json, os, random, re, sys, shutil
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import openpyxl
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.utils import get_column_letter as L
import reference as ref
import xml_patch as xp

ROOT = HERE.parents[2]
SAMPLE = ROOT / 'assessment-files' / 'bid_model.xlsx'
GEN = HERE / 'generated'
EXPECTED = {}


def q(sheet):
    return f"'{sheet}'" if re.search(r'[^A-Za-z0-9_]', sheet) else sheet


def save(wb, name):
    p = GEN / name; wb.save(p); return p


# ------------------------------------------------------------------ W1 independent project-finance model
W1_KEYS = [('capacity_mw', 'Installed capacity', 'MW AC'), ('cuf', 'Capacity utilisation (P50)', '%'),
           ('degradation_pct', 'Degradation', '% p.a. (whole number)'), ('hours', 'Hours in year', 'h'),
           ('tariff', 'PPA tariff', 'INR/kWh'), ('capex_cr_per_mw', 'EPC + development cost', 'INR Cr/MW'),
           ('opex_lakh_per_mw', 'O&M year 1', 'INR lakh/MW'), ('opex_esc', 'O&M escalation', '% p.a.'),
           ('debt_share', 'Gearing', '%'), ('interest', 'Interest rate', '% p.a.'), ('tenor', 'Debt tenor', 'yrs'),
           ('tax', 'Corporate tax', '%'), ('life', 'Depreciation life', 'yrs'), ('disc', 'Discount rate', '%'),
           ('case', 'Resource case', 'text'), ('cod', 'Commercial operation date', 'date'),
           ('fin_close', 'Financial close', 'date')]


def build_w1(name, params=None, sheets=None, order=None, a_origin=(3, 2), ts_off=0, use_names=False,
             extra=False, hidden=False):
    p = dict(ref.W1_DEFAULTS, **(params or {}))
    S = {**dict(A='Assumptions', C='Cases', T='Timeline', O='Ops', D='Debt', R='Results'), **(sheets or {})}
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    ws = {k: wb.create_sheet(S[k]) for k in (order or 'ACTODR')}
    if extra:
        n = wb.create_sheet('Notes'); n['A1'] = 'Reviewer notes'; n['B3'] = 999.0; n['B4'] = '=B3*2'
    if hidden:
        h = wb.create_sheet('Old_Inputs'); h['A1'] = 'superseded'; h['B2'] = 3.10; h['B3'] = 0.31; h.sheet_state = 'hidden'
    # Assumptions: horizontal table (labels row r0, values r0+1, units r0+2)
    r0, c0 = a_origin; A = {}
    a = ws['A']; a.cell(r0 - 1, c0, 'KEY ASSUMPTIONS')
    for i, (k, label, unit) in enumerate(W1_KEYS):
        c = c0 + i
        a.cell(r0, c, label); a.cell(r0 + 2, c, unit)
        if k == 'cod': v = f"=DATE({p['cod'].year},{p['cod'].month},{p['cod'].day})"
        elif k == 'fin_close': v = f"=DATE({p['fin_close'].year},{p['fin_close'].month},{p['fin_close'].day})"
        else: v = p[k]
        a.cell(r0 + 1, c, v)
        addr = f"{q(S['A'])}!${L(c)}${r0 + 1}"
        if use_names:
            nm = 'in_' + k
            if k == 'tax':
                ws['O'].defined_names[nm] = DefinedName(nm, attr_text=addr)   # sheet-scoped name on Ops
            else:
                wb.defined_names[nm] = DefinedName(nm, attr_text=addr)
            A[k] = nm
        else:
            A[k] = addr
    # Cases
    c = ws['C']; c.append(['Case', 'CUF factor', 'Capex factor'])
    for k, (f1, f2) in ref.W1_CASES.items(): c.append([k, f1, f2])
    CS = q(S['C'])
    # Results (top block of derived drivers)
    R = ws['R']; RS = q(S['R'])
    rows = [('Selected CUF factor', f"=VLOOKUP({A['case']},{CS}!$A$2:$C$4,2,FALSE)"),
            ('Selected capex factor', f"=INDEX({CS}!$C$2:$C$4,MATCH({A['case']},{CS}!$A$2:$A$4,0))"),
            ('Project cost (INR Cr)', f"={A['capacity_mw']}*{A['capex_cr_per_mw']}*B3"),
            ('Debt', f"=B4*{A['debt_share']}"), ('Equity', '=B4-B5'),
            ('Annual debt service', f"=-PMT({A['interest']},{A['tenor']},B5)")]
    for i, (lab, f) in enumerate(rows, start=2): R.cell(i, 1, lab); R.cell(i, 2, f)
    first, last = 2 + ts_off, 2 + ts_off + p['years']          # year-0 row and last row on Timeline/Ops/Debt
    T, O, D = ws['T'], ws['O'], ws['D']; TS, OS, DS = q(S['T']), q(S['O']), q(S['D'])
    for sh, hdr in ((T, ['Year', 'Period end', 'Calendar year']),
                    (O, ['Year', 'Generation MU', 'Revenue', 'O&M', 'EBITDA', 'Depreciation', 'Interest', 'PBT', 'Tax', 'CFADS', 'DSCR', 'Equity CF', 'Project CF']),
                    (D, ['Year', 'Opening', 'Debt service', 'Interest', 'Principal', 'Closing'])):
        for j, h in enumerate(hdr, start=1): sh.cell(1 + ts_off, j, h)
    for y in range(0, p['years'] + 1):
        r = first + y
        T.cell(r, 1, y)
        T.cell(r, 2, f"={A['fin_close']}" if y == 0 else f"=EDATE({A['cod']},12*A{r})")
        T.cell(r, 3, f'=YEAR(B{r})')
        O.cell(r, 1, f'={TS}!A{r}'); D.cell(r, 1, f'={TS}!A{r}')
        if y == 0:
            D.cell(r, 6, f'={RS}!B5'); O.cell(r, 12, f'=-{RS}!B6'); O.cell(r, 13, f'=-{RS}!B4'); continue
        D.cell(r, 2, f'=F{r - 1}')
        D.cell(r, 3, f"=IF(A{r}<={A['tenor']},{RS}!$B$7,0)")
        D.cell(r, 4, f"=IF(A{r}<={A['tenor']},B{r}*{A['interest']},0)")
        D.cell(r, 5, f'=C{r}-D{r}'); D.cell(r, 6, f'=B{r}-E{r}')
        O.cell(r, 2, f"={A['capacity_mw']}*{A['cuf']}*{RS}!$B$2*{A['hours']}*(1-{A['degradation_pct']}/100)^(A{r}-1)/1000")
        O.cell(r, 3, f"=B{r}*{A['tariff']}/10")
        O.cell(r, 4, f"={A['capacity_mw']}*{A['opex_lakh_per_mw']}*(1+{A['opex_esc']})^(A{r}-1)/100")
        O.cell(r, 5, f'=C{r}-D{r}')
        O.cell(r, 6, f"={RS}!$B$4/{A['life']}")
        O.cell(r, 7, f'={DS}!D{r}')
        O.cell(r, 8, f'=E{r}-G{r}-F{r}')
        O.cell(r, 9, f"=MAX(0,H{r}*{A['tax']})")
        O.cell(r, 10, f'=E{r}-I{r}')
        O.cell(r, 11, f'=IF({DS}!C{r}>0,J{r}/{DS}!C{r},"")')
        O.cell(r, 12, f'=J{r}-{DS}!C{r}')
        O.cell(r, 13, f'=J{r}')
    outs = [('Equity IRR', f'=IRR({OS}!L{first}:L{last})', 'equity_irr'),
            ('Equity XIRR', f'=XIRR({OS}!L{first}:L{last},{TS}!B{first}:B{last})', 'equity_xirr'),
            ('Project IRR', f'=IRR({OS}!M{first}:M{last})', 'project_irr'),
            ('Project NPV', f"={OS}!M{first}+NPV({A['disc']},{OS}!M{first + 1}:M{last})", 'project_npv'),
            ('Project XNPV', f"=XNPV({A['disc']},{OS}!M{first}:M{last},{TS}!B{first}:B{last})", 'project_xnpv'),
            ('Min DSCR', f'=MIN({OS}!K{first + 1}:K{last})', 'min_dscr'),
            ('Avg DSCR', f'=AVERAGE({OS}!K{first + 1}:K{last})', 'avg_dscr'),
            ('Last cash-flow date', f'={TS}!B{last}', 'last_cf_date_serial'),
            ('Year-1 revenue', f'={OS}!C{first + 1}', 'year1_revenue'),
            ('Check', '=IF(AND(B15>1,B10>B12),"OK","CHECK")', None)]
    for i, (lab, f, _) in enumerate(outs, start=10): R.cell(i, 1, lab); R.cell(i, 2, f)
    path = save(wb, name)
    exp = ref.w1(**{k: v for k, v in (params or {}).items()})
    outputs = {f"{S['R']}!B{i}": exp[key] for i, (_, _, key) in enumerate(outs, start=10) if key}
    outputs[f"{S['R']}!B19"] = 'OK' if (exp['min_dscr'] > 1 and exp['equity_irr'] > exp['project_irr']) else 'CHECK'
    outputs[f"{S['R']}!B4"] = exp['project_cost']; outputs[f"{S['R']}!B7"] = exp['annual_debt_service']
    inputs = {k: f"{S['A']}!{L(c0 + i)}{r0 + 1}" for i, (k, _, _) in enumerate(W1_KEYS)}
    scen = [{'id': 'tariff_2.80', 'overrides': {inputs['tariff']: 2.80}, 'expected': _w1_out(S, outs, dict(params or {}, tariff=2.80))},
            {'id': 'interest_8.5', 'overrides': {inputs['interest']: 0.085}, 'expected': _w1_out(S, outs, dict(params or {}, interest=0.085))},
            {'id': 'case_P90_text', 'overrides': {inputs['case']: 'P90'}, 'expected': _w1_out(S, outs, dict(params or {}, case='P90'))}]
    goal = {'input': inputs['tariff'], 'output': f"{S['R']}!B10", 'target': 0.14,
            'expected': _solve(lambda t: ref.w1(**dict(params or {}, tariff=t))['equity_irr'], 0.14), 'tol': 5e-5}
    EXPECTED[name] = dict(kind='independent_pf', outputs=outputs, scenarios=scen, goal_seek=goal, inputs=inputs,
                          truth='fixtures/reference.py::w1 (independent Python)')


def _w1_out(S, outs, params):
    e = ref.w1(**params)
    return {f"{S['R']}!B{i}": e[key] for i, (_, _, key) in enumerate(outs, start=10) if key}


def _solve(f, target, lo=0.5, hi=8.0):
    for _ in range(200):
        mid = (lo + hi) / 2
        if f(mid) < target: lo = mid
        else: hi = mid
    return (lo + hi) / 2


# ------------------------------------------------------------------ W2 function examples (docs / hand-derived)
def build_w2():
    wb = openpyxl.Workbook(); s = wb.active; s.title = 'Fn'
    for i, v in enumerate([-70000, 12000, 15000, 18000, 21000, 26000], 1): s[f'H{i}'] = v
    for i, (v, d) in enumerate(zip(ref.MS_XIRR_VALUES, ref.MS_XIRR_DATES), 1):
        s[f'I{i}'] = v; s[f'J{i}'] = f'=DATE({d.year},{d.month},{d.day})'
    for i, (k, a, b) in enumerate([('A', 10, 100), ('B', 20, 200), ('C', 30, 300)], 2):
        s[f'K{i}'] = k; s[f'L{i}'] = a; s[f'M{i}'] = b
    for i, (a, b) in enumerate([(1, 10), (2, 20), (3, 30)], 2): s[f'N{i}'] = a; s[f'O{i}'] = b
    for c, (h, v) in zip('PQR', [(1, 5), (2, 6), (3, 7)]): s[f'{c}1'] = h; s[f'{c}2'] = v
    for i, v in enumerate([30, 20, 10], 1): s[f'S{i}'] = v
    cases = [
        ('PMT', '=PMT(8%/12,10,10000)', -1037.032089, 'MS docs PMT'),
        ('NPV', '=NPV(10%,-10000,3000,4200,6800)', 1188.443412, 'MS docs NPV'),
        ('IRR5', '=IRR(H1:H5)', -0.021244848, 'MS docs IRR'),
        ('IRR6', '=IRR(H1:H6)', 0.086630948, 'MS docs IRR'),
        ('XIRR', '=XIRR(I1:I5,J1:J5)', 0.373362535, 'MS docs XIRR'),
        ('XNPV', '=XNPV(0.09,I1:I5,J1:J5)', 2086.647602, 'MS docs XNPV'),
        ('EDATE', '=EDATE(DATE(2011,1,31),1)', ref.serial(dt.date(2011, 2, 28)), 'MS docs semantics'),
        ('EOMONTH', '=EOMONTH(DATE(2011,1,1),1)', ref.serial(dt.date(2011, 2, 28)), 'MS docs EOMONTH'),
        ('YEAR', '=YEAR(DATE(2028,4,1))', 2028, 'hand'),
        ('DATEADD', '=DATE(2024,2,29)+365', ref.serial(dt.date(2025, 2, 28)), 'hand'),
        ('DAYS', '=_xlfn.DAYS(DATE(2025,3,1),DATE(2024,3,1))', 365, 'hand'),
        ('YEARFRAC1', '=YEARFRAC(DATE(2024,1,1),DATE(2024,7,1),1)', 182 / 366, 'hand: actual/actual same leap year'),
        ('VLOOKUP_exact', '=VLOOKUP("B",K2:M4,2,FALSE)', 20, 'hand'),
        ('VLOOKUP_approx', '=VLOOKUP(2.5,N2:O4,2,TRUE)', 20, 'hand'),
        ('HLOOKUP', '=HLOOKUP(2,P1:R2,2,FALSE)', 6, 'hand'),
        ('INDEX_MATCH', '=INDEX(M2:M4,MATCH("C",K2:K4,0))', 300, 'hand'),
        ('MATCH_asc', '=MATCH(2.5,N2:N4,1)', 2, 'hand'),
        ('MATCH_desc', '=MATCH(25,S1:S3,-1)', 1, 'hand'),
        ('XLOOKUP', '=_xlfn.XLOOKUP("C",K2:K4,L2:L4)', 30, 'hand'),
        ('IF_AND_NOT', '=IF(AND(1<2,NOT(FALSE)),"yes","no")', 'yes', 'hand'),
        ('IFS', '=_xlfn.IFS(5>10,"a",5>3,"b")', 'b', 'hand'),
        ('SUMIF', '=SUMIF(N2:N4,">1",O2:O4)', 50, 'hand'),
        ('SUMIFS', '=SUMIFS(O2:O4,N2:N4,">=2",O2:O4,"<30")', 20, 'hand'),
        ('COUNTIF', '=COUNTIF(N2:N4,">=2")', 2, 'hand'),
        ('SUMPRODUCT', '=SUMPRODUCT(N2:N4,O2:O4)', 140, 'hand'),
        ('ROUND_half', '=ROUND(2.675,2)', 2.68, 'Excel decimal rounding (binary float trap)'),
        ('ROUNDDOWN', '=ROUNDDOWN(2.679,2)', 2.67, 'hand'),
        ('MAX_MIN', '=MAX(MIN(5,3),2)', 3, 'hand'),
        ('IFERROR', '=IFERROR(1/0,-1)', -1, 'hand'),
        ('OR', '=OR(FALSE,1>2)', False, 'hand'),
        ('PCT', '=5%*200', 10, 'hand'),
        ('ABS_neg_pow', '=-2^2', 4, 'Excel precedence: unary minus before ^'),
    ]
    out = {}
    for i, (k, f, v, src) in enumerate(cases, 1):
        s[f'A{i}'] = k; s[f'B{i}'] = f; out[f'Fn!B{i}'] = v
    save(wb, 'W2_functions.xlsx')
    EXPECTED['W2_functions.xlsx'] = dict(kind='functions', outputs=out, truth='Microsoft documentation examples + hand derivation',
                                         labels={f'Fn!B{i}': k for i, (k, *_ ) in enumerate(cases, 1)})


# ------------------------------------------------------------------ W7 circular, W8 external, W9 unsupported, W10 errors
def build_misc():
    for name, iterate in (('W7_circular.xlsx', False), ('W7_circular_iterative.xlsx', True)):
        wb = openpyxl.Workbook(); s = wb.active; s.title = 'Circ'
        s['A1'], s['B1'] = 'Cost', 1000; s['A2'], s['B2'] = 'Debt share', 0.7; s['A3'], s['B3'] = 'IDC rate', 0.1
        s['A4'], s['B4'] = 'Debt', '=B2*(B1+B5)'; s['A5'], s['B5'] = 'IDC', '=B3*B4'
        if iterate:
            wb.calculation.iterate = True; wb.calculation.iterateCount = 200; wb.calculation.iterateDelta = 1e-9
        save(wb, name)
        e = ref.w7()
        EXPECTED[name] = dict(kind='circular', outputs={'Circ!B4': e['debt'], 'Circ!B5': e['idc']}, must_flag=not iterate,
                              truth='closed-form fixed point (reference.w7)')
    wb = openpyxl.Workbook(); s = wb.active; s.title = 'Ext'
    s['A1'] = 'Linked value'; s['B1'] = "='[other_model.xlsx]Sheet1'!$A$1*2"; s['B2'] = '=B1+1'
    save(wb, 'W8_external.xlsx')
    EXPECTED['W8_external.xlsx'] = dict(kind='external', outputs={'Ext!B1': None, 'Ext!B2': None}, must_flag=True,
                                        truth='external target does not exist: value must be flagged, never invented')
    wb = openpyxl.Workbook(); s = wb.active; s.title = 'U'
    for i, (a, b) in enumerate([(1, 10), (2, 20), (3, 30)], 2): s[f'N{i}'] = a; s[f'O{i}'] = b
    cases = [('OFFSET', '=OFFSET(N2,1,1)', 20), ('SUM_OFFSET', '=SUM(OFFSET(O2,0,0,3,1))', 60),
             ('INDIRECT', '=INDIRECT("O4")', 30), ('TODAY', '=TODAY()', 'volatile:today'),
             ('RAND', '=RAND()', 'volatile:unit'), ('LET', '=_xlfn.LET(_xlpm.x,5,_xlpm.x*2)', 10),
             ('LAMBDA', '=_xlfn.LAMBDA(_xlpm.x,_xlpm.x+1)(2)', 3), ('FILTER', '=_xlfn._xlws.FILTER(O2:O4,O2:O4>15)', 20),
             ('UNKNOWN_FN', '=FOOBARFN(1)', '#NAME?')]
    out = {}
    for i, (k, f, v) in enumerate(cases, 1): s[f'A{i}'] = k; s[f'B{i}'] = f; out[f'U!B{i}'] = v
    save(wb, 'W9_unsupported.xlsx')
    EXPECTED['W9_unsupported.xlsx'] = dict(kind='unsupported', outputs=out, labels={f'U!B{i}': k for i, (k, *_ ) in enumerate(cases, 1)},
                                           truth='hand-derived; volatile/unknown must be correct or flagged')
    wb = openpyxl.Workbook(); s = wb.active; s.title = 'E'
    for i, v in enumerate([1, 2, 3], 1): s[f'T{i}'] = v
    for c, (k, a, b) in zip((2, 3, 4), [('A', 10, 100), ('B', 20, 200), ('C', 30, 300)]): s[f'K{c}'] = k; s[f'L{c}'] = a; s[f'M{c}'] = b
    s['E1'] = '=1/0'; s['E2'] = 5; s['E3'] = 6
    cases = [('DIV0', '=1/0', '#DIV/0!'), ('NA', '=VLOOKUP("Z",K2:M4,2,FALSE)', '#N/A'), ('REF', '=#REF!+1', '#REF!'),
             ('IFERROR_caught', '=IFERROR(1/0,"caught")', 'caught'), ('IRR_no_sign_change', '=IRR(T1:T3)', '#NUM!'),
             ('SQRT_neg', '=SQRT(-1)', '#NUM!'), ('TEXT_TIMES', '="abc"*2', '#VALUE!'),
             ('SUM_propagates', '=SUM(E1:E3)', '#DIV/0!'), ('PMT_nper0', '=PMT(0.1,0,1000)', '#NUM!')]
    out = {}
    for i, (k, f, v) in enumerate(cases, 1): s[f'A{i}'] = k; s[f'B{i}'] = f; out[f'E!B{i}'] = v
    save(wb, 'W10_errors.xlsx')
    EXPECTED['W10_errors.xlsx'] = dict(kind='errors', outputs=out, labels={f'E!B{i}': k for i, (k, *_ ) in enumerate(cases, 1)},
                                       truth='Excel error semantics (hand-derived)')


# ------------------------------------------------------------------ W0 sample-based fixtures (copies only)
def w0_reference_outputs(tariff=2.62, mw=200):
    sys.path.insert(0, str(ROOT / 'spikes' / 'phase-0'))
    from experiments import indep
    e = indep(tariff=tariff, mw=mw, om_y6_override=14.0)
    return e


def build_w0():
    data = SAMPLE.read_bytes()
    (GEN / 'W0_sample.xlsx').write_bytes(data)
    parts = xp.sheet_parts(data)
    base = w0_reference_outputs()
    outs = {'Returns!C8': base['eirr'], 'Returns!C9': base['pirr_excl_last'], 'Returns!C10': base['mindscr'],
            'Returns!C12': base['avgdscr'], 'Inputs!C18': base['cost']}
    sys.path.insert(0, str(ROOT / 'spikes' / 'phase-0'))
    from experiments import indep
    def o(**kw):
        kw.setdefault('om_y6_override', 14.0)   # replicate the sample's hardcoded year-6 O&M (as-is model)
        e = indep(**kw)
        return {'Returns!C8': e['eirr'], 'Returns!C10': e['mindscr']}
    scen = [
        {'id': 'tariff_2.70', 'overrides': {'Inputs!C12': 2.70}, 'expected': o(tariff=2.70)},
        {'id': 'capacity_100MW', 'overrides': {'Inputs!C6': 100.0}, 'expected': {'Returns!C8': indep(mw=100, om_y6_override=14.0)['eirr']}},
        {'id': 'module_price_+10pct', 'overrides': {'Capex!D5': 159.5}, 'expected': None, 'note': 'construction-cost sensitivity; reference via capex multiplier equivalence not exact -> cross-engine agreement only'},
        {'id': 'capex_multiplier_1.10', 'overrides': {'Scenarios!E5': 1.10}, 'expected': o(capex_mult=1.10)},
        {'id': 'interest_10.25', 'overrides': {'Inputs!C21': 10.25}, 'expected': o(rate=0.1025)},
        {'id': 'debt_share_60', 'overrides': {'Inputs!C20': 0.60}, 'expected': o(debt=0.60)},
        {'id': 'fix_yr6_om', 'overrides': {'CashFlow!I10': -200 * 7 * 1.03 ** 5 / 100},
         'expected': {'Returns!C8': indep()['eirr']}, 'note': 'proposed correction applied as value patch of the pattern formula result'},
    ]
    goal = {'input': 'Inputs!C12', 'output': 'Returns!C8', 'target': 0.14,
            'expected': _solve(lambda t: indep(tariff=t, om_y6_override=14.0)['eirr'], 0.14), 'tol': 5e-5}
    EXPECTED['W0_sample.xlsx'] = dict(kind='sample', outputs=outs, scenarios=scen, goal_seek=goal,
                                      truth='spikes/phase-0/experiments.py::indep (independent, written from business logic)',
                                      insurance_correction={'note': 'formula patch, evaluated in Phase 3 overlay tests',
                                                            'expected_eirr': indep(insurance=0.0025)['eirr']})
    # cache-state variants (byte-level patches of a copy)
    ins, ret = parts['Inputs'], parts['Returns']
    (GEN / 'W6_cache_missing.xlsx').write_bytes(xp.rewrite(data, {p: xp.strip_formula_caches for p in parts.values()}))
    (GEN / 'W6_cache_stale.xlsx').write_bytes(xp.rewrite(data, {ins: lambda x: xp.set_constant(x, 'C12', 2.75)}))
    (GEN / 'W6_cache_wrong.xlsx').write_bytes(xp.rewrite(data, {ret: lambda x: xp.set_cached(x, 'C8', 0.25)}))
    e275 = indep(tariff=2.75, om_y6_override=14.0)
    EXPECTED['W6_cache_valid.xlsx'] = dict(alias='W0_sample.xlsx', kind='cache', outputs=outs, cache='valid')
    shutil.copy(GEN / 'W0_sample.xlsx', GEN / 'W6_cache_valid.xlsx')
    EXPECTED['W6_cache_missing.xlsx'] = dict(kind='cache', outputs=outs, cache='missing')
    EXPECTED['W6_cache_stale.xlsx'] = dict(kind='cache', outputs={'Returns!C8': e275['eirr'], 'Returns!C10': e275['mindscr']}, cache='stale',
                                           note='input edited to 2.75 without recalculation; cached outputs still reflect 2.62')
    EXPECTED['W6_cache_wrong.xlsx'] = dict(kind='cache', outputs=outs, cache='wrong', note='cached Returns!C8 set to 0.25')
    # structural variant via openpyxl: rename + reorder + extra + hidden (formulas rewritten); caches are dropped by openpyxl
    wb = openpyxl.load_workbook(SAMPLE)
    ren = {'Inputs': 'Key Inputs', 'CashFlow': 'Cash Flow (INR Cr)', 'Returns': 'Summary', 'Generation': 'Gen Profile'}
    def fix(f):
        for old, new in ren.items():
            f = re.sub(r"(?<![A-Za-z0-9_'])" + old + r"!", q(new) + '!', f)
        return f
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith('='): c.value = fix(c.value)
    for n in list(wb.defined_names.values()):
        n.attr_text = fix(n.attr_text)
    for old, new in ren.items(): wb[old].title = new
    x = wb.create_sheet('Distractor', 0); x['A1'] = 'Tariff'; x['B1'] = 9.99; x['A2'] = 'Equity IRR'; x['B2'] = 0.5
    h = wb.create_sheet('Scratch_hidden'); h['A1'] = 'old'; h['B1'] = '=Summary!C8*0'; h.sheet_state = 'hidden'
    wb._sheets.reverse()
    wb.save(GEN / 'W5_sample_renamed_reordered.xlsx')
    EXPECTED['W5_sample_renamed_reordered.xlsx'] = dict(kind='metamorphic', parent='W0_sample.xlsx',
        outputs={'Summary!C8': base['eirr'], 'Summary!C9': base['pirr_excl_last'], 'Summary!C10': base['mindscr'], 'Key Inputs!C18': base['cost']},
        scenarios=[{'id': 'tariff_2.70', 'overrides': {'Key Inputs!C12': 2.70}, 'expected': {'Summary!C8': indep(tariff=2.70, om_y6_override=14.0)['eirr']}}])


# ------------------------------------------------------------------ W11 scale, W12 corrupt, W13 encrypted
def build_scale(rows=100, months=480):
    wb = openpyxl.Workbook(); s = wb.active; s.title = 'Grid'
    for r in range(rows):
        R = r + 2; s.cell(R, 1, float(r + 1)); g = 1 + 0.001 * (r % 7 + 1)
        for m in range(1, months):
            C = m + 1
            above = f'+{L(C)}{R - 1}*0.0001' if r > 0 else ''
            s.cell(R, C, f'={L(C - 1)}{R}*{g!r}{above}')
    lastc = L(months); s['A1'] = 'scale'
    o = wb.create_sheet('Out'); o['A1'] = f'=SUM(Grid!{lastc}2:{lastc}{rows + 1})'; o['A2'] = f'=Grid!{lastc}{rows + 1}'
    o['A3'] = 0.0  # input cell for scenario re-calc timing (not referenced)
    save(wb, 'W11_scale.xlsx')
    e = ref.w11(rows, months)
    EXPECTED['W11_scale.xlsx'] = dict(kind='scale', outputs={'Out!A1': e['sum_last_col'], 'Out!A2': e['corner']},
                                      formulas=rows * (months - 1) + 2, truth='reference.w11')


def build_bad():
    (GEN / 'W12_empty.xlsx').write_bytes(b'')
    random.seed(7); (GEN / 'W12_random_bytes.xlsx').write_bytes(bytes(random.getrandbits(8) for _ in range(4096)))
    w1 = (GEN / 'W1_base.xlsx').read_bytes(); (GEN / 'W12_truncated.xlsx').write_bytes(w1[: len(w1) // 2])
    import msoffcrypto
    from msoffcrypto.format.ooxml import OOXMLFile
    with open(GEN / 'W1_base.xlsx', 'rb') as fi, open(GEN / 'W13_encrypted.xlsx', 'wb') as fo:
        OOXMLFile(fi).encrypt('fixture-password', fo)
    for n in ('W12_empty.xlsx', 'W12_random_bytes.xlsx', 'W12_truncated.xlsx', 'W13_encrypted.xlsx'):
        EXPECTED[n] = dict(kind='invalid', must_reject=True, outputs={})


def main():
    GEN.mkdir(exist_ok=True)
    assert ref.test_reference_against_docs()
    build_w1('W1_base.xlsx')
    build_w1('W1_renamed.xlsx', sheets=dict(A='Inputs & Drivers', O='Operations CF', R='KPI Summary', T='Time line'))
    build_w1('W1_reordered.xlsx', order='RDOTCA')
    build_w1('W1_relocated.xlsx', a_origin=(9, 5), ts_off=4)
    build_w1('W1_extra_hidden.xlsx', extra=True, hidden=True)
    build_w1('W1_named_ranges.xlsx', use_names=True)
    build_w1('W1_alt_inputs.xlsx', params=dict(case='P90', tariff=2.80, capacity_mw=90.0, interest=0.088))
    build_w2(); build_misc(); build_w0(); build_scale(); build_bad()
    for n in EXPECTED:
        p = GEN / n; EXPECTED[n]['sha256'] = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
    (HERE / 'expected.json').write_text(json.dumps(EXPECTED, indent=1, default=str))
    print(f'generated {len(EXPECTED)} fixtures -> {GEN}')


if __name__ == '__main__':
    main()
