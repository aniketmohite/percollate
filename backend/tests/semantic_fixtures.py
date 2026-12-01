"""Independently specified semantic-mapping fixtures. Each builder returns (expected, meta) where expected maps a concept to
the cell that represents it, None (concept absent: the system must abstain) or 'confirm' (genuinely ambiguous: the system must
ask). Expectations are written by hand from the fixture design, not from the discovery code."""
import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter as L

N = 20
DEFAULT_TERMS = {'capacity_ac_mw': 'Contracted capacity', 'tariff': 'Tariff', 'cuf': 'CUF', 'degradation': 'Annual degradation',
                 'capex_per_mw': 'Capex per MW', 'opex_year1': 'O&M cost (year 1)', 'opex_escalation': 'O&M escalation', 'insurance': 'Insurance',
                 'debt_share': 'Debt share', 'interest_rate': 'Interest rate', 'loan_tenor': 'Loan tenor', 'tax_rate': 'Tax rate',
                 'discount_rate': 'Discount rate', 'target_return': 'Target equity IRR',
                 'project_irr': 'Project IRR', 'equity_irr': 'Equity IRR', 'min_dscr': 'Minimum DSCR', 'npv': 'Project NPV',
                 'revenue': 'Revenue', 'ebitda': 'EBITDA', 'project_cash_flow': 'Project cash flow', 'equity_cash_flow': 'Equity cash flow',
                 'annual_generation': 'Net generation (MU)', 'capex_total': 'Total project cost'}
VALUES = {'capacity_ac_mw': (150.0, 'MW', None), 'tariff': (3.4, 'INR/kWh', None), 'cuf': (0.28, '%', '0.0%'), 'degradation': (0.005, '%/yr', '0.0%'),
          'capex_per_mw': (3.6, 'INR Cr/MW', None), 'opex_year1': (6.5, 'INR lakh/MW', None), 'opex_escalation': (0.03, '%/yr', '0.0%'),
          'insurance': (0.002, '% of capex', '0.00%'), 'debt_share': (0.7, '%', '0%'), 'interest_rate': (0.09, '% p.a.', '0.00%'),
          'loan_tenor': (12, 'years', None), 'tax_rate': (0.25, '%', '0%'), 'discount_rate': (0.1, '%', '0%'), 'target_return': (0.14, '%', '0.0%')}
BLUE = Font(color='0000FF')


def build(path, terms=None, layout='vertical', whole_pct=(), currency='INR', omit=(), generic_irr=False, dup_tariff=False,
          hidden_old=False, sheet_names=None):
    terms = {**DEFAULT_TERMS, **(terms or {})}
    sn = {'in': 'Inputs', 'cf': 'CashFlow', 'out': 'Summary', **(sheet_names or {})}
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    I, C, S = wb.create_sheet(sn['in']), wb.create_sheet(sn['cf']), wb.create_sheet(sn['out'])
    q = lambda s: f"'{s}'" if not s.isalnum() else s
    A, expected = {}, {}
    keys = [k for k in VALUES if k not in omit]
    for i, k in enumerate(keys):
        v, unit, fmt = VALUES[k]
        if k in whole_pct: v, fmt, unit = v * 100, None, unit + ' (whole number)'
        if currency != 'INR': unit = unit.replace('INR', currency)
        if layout == 'vertical':
            r, c = 4 + i, 3; I.cell(r, 2, terms[k]); cell = I.cell(r, c, v); I.cell(r, 4, unit)
        else:
            r, c = 5, 2 + i; I.cell(4, c, terms[k]); cell = I.cell(r, c, v); I.cell(6, c, unit)
        cell.font = BLUE
        if fmt: cell.number_format = fmt
        A[k] = f"{q(sn['in'])}!${L(c)}${r}"; expected[k] = f"{sn['in']}!{L(c)}{r}"
    ref = lambda k: f"{A[k]}/100" if k in whole_pct else A[k]
    # derived total cost on the inputs sheet (formula)
    tr = 4 + len(keys) + 1 if layout == 'vertical' else 8
    I.cell(tr, 2, terms['capex_total']); I.cell(tr, 3, f"={A['capacity_ac_mw']}*{A['capex_per_mw']}")
    total = f"{q(sn['in'])}!$C${tr}"; expected['capex_total'] = f"{sn['in']}!C{tr}"
    if dup_tariff:   # a second, live tariff input with a different value (e.g. a merchant tail price) -> must ask
        I.cell(tr + 2, 2, 'Tariff'); I.cell(tr + 2, 3, 3.4).font = BLUE; I.cell(tr + 2, 4, 'INR/kWh')
        tariff2 = f"{q(sn['in'])}!$C${tr + 2}"; expected['tariff'] = 'confirm'
    # cash-flow sheet: year 0 in column C, years 1..N in D..
    C.cell(2, 2, 'Year'); [C.cell(2, c, c - 3) for c in range(3, 4 + N)]
    rows = ['annual_generation', 'revenue', 'opex', 'ebitda', 'interest', 'principal', 'tax', 'project_cash_flow', 'equity_cash_flow', 'dscr']
    R = {k: 4 + i for i, k in enumerate(rows)}
    labels = {'opex': 'O&M expense', 'interest': 'Interest', 'principal': 'Principal repayment', 'tax': 'Tax paid', 'dscr': 'DSCR'}
    for k, r in R.items():
        if k == 'equity_cash_flow' and 'equity_irr' in omit: continue
        C.cell(r, 2, labels.get(k) or terms[k])
    debt = f"{total}*{ref('debt_share')}"
    C.cell(R['project_cash_flow'], 3, f'=-{total}')
    if 'equity_irr' not in omit: C.cell(R['equity_cash_flow'], 3, f'=-({total}-{debt})')
    for c in range(4, 4 + N):
        y = f'{L(c)}2'; col = L(c)
        tariff_term = A['tariff'] if not dup_tariff else f"IF({y}<=7,{A['tariff']},{tariff2})"
        C.cell(R['annual_generation'], c, f"={A['capacity_ac_mw']}*{ref('cuf')}*8760*(1-{ref('degradation')})^({y}-1)/1000")
        C.cell(R['revenue'], c, f"={col}{R['annual_generation']}*{tariff_term}/10")
        C.cell(R['opex'], c, f"=-{A['capacity_ac_mw']}*{A['opex_year1']}*(1+{ref('opex_escalation')})^({y}-1)/100")
        C.cell(R['ebitda'], c, f"={col}{R['revenue']}+{col}{R['opex']}")
        C.cell(R['interest'], c, f"=-{debt}*(1-MIN({y}-1,{A['loan_tenor']})/{A['loan_tenor']})*{ref('interest_rate')}")
        C.cell(R['principal'], c, f"=-IF({y}<={A['loan_tenor']},{debt}/{A['loan_tenor']},0)")
        C.cell(R['tax'], c, f"=-MAX(0,({col}{R['ebitda']}+{col}{R['interest']})*{ref('tax_rate')})")
        C.cell(R['project_cash_flow'], c, f"={col}{R['ebitda']}+{col}{R['tax']}")
        if 'equity_irr' not in omit:
            C.cell(R['equity_cash_flow'], c, f"={col}{R['ebitda']}+{col}{R['interest']}+{col}{R['principal']}+{col}{R['tax']}")
        C.cell(R['dscr'], c, f'=IF(-({col}{R["interest"]}+{col}{R["principal"]})>0,({col}{R["ebitda"]}+{col}{R["tax"]})/-({col}{R["interest"]}+{col}{R["principal"]}),"")')
    last = L(3 + N); cfq = q(sn['cf'])
    for k in ('annual_generation', 'revenue', 'ebitda'): expected[k] = f"{sn['cf']}!D{R[k]}"
    expected['project_cash_flow'] = f"{sn['cf']}!C{R['project_cash_flow']}"
    expected['equity_cash_flow'] = None if 'equity_irr' in omit else f"{sn['cf']}!C{R['equity_cash_flow']}"
    outs = [('project_irr', f"=IRR({cfq}!C{R['project_cash_flow']}:{last}{R['project_cash_flow']})")]
    if 'equity_irr' not in omit: outs.append(('equity_irr', f"=IRR({cfq}!C{R['equity_cash_flow']}:{last}{R['equity_cash_flow']})"))
    outs += [('min_dscr', f"=MIN({cfq}!D{R['dscr']}:{last}{R['dscr']})"),
             ('npv', f"={cfq}!C{R['project_cash_flow']}+NPV({ref('discount_rate')},{cfq}!D{R['project_cash_flow']}:{last}{R['project_cash_flow']})")]
    S['B2'] = 'Results'
    for i, (k, f) in enumerate(outs, start=4):
        S.cell(i, 2, 'IRR' if (generic_irr and k in ('project_irr', 'equity_irr')) else terms[k]); S.cell(i, 3, f)
        expected[k] = 'confirm' if (generic_irr and k in ('project_irr', 'equity_irr')) else f"{sn['out']}!C{i}"
    if 'equity_irr' in omit: expected['equity_irr'] = None
    expected['insurance'] = expected.get('insurance')        # present but unused (still the insurance input)
    if hidden_old:
        H = wb.create_sheet('Old inputs'); H.sheet_state = 'hidden'
        H['B2'], H['C2'] = 'Tariff', 2.95; H['B3'], H['C3'] = 'Contracted capacity', 180.0
    for k in omit: expected[k] = None
    for k in ('ppa_term', 'project_life', 'debt_amount', 'avg_dscr', 'opex_year1_extra'): expected.setdefault(k, None)
    expected.pop('opex_year1_extra', None)
    wb.save(path)
    return expected


def non_financial(path):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Stock'
    ws.append(['SKU', 'Item', 'Quantity', 'Unit price', 'Line total'])
    for i in range(2, 30):
        ws.append([f'S{i:03d}', f'Widget {i}', i * 3, 1.5 + i / 10, f'=C{i}*D{i}'])
    ws['G2'], ws['H2'] = 'Total stock value', '=SUM(E2:E29)'
    wb.save(path)
    return {}
