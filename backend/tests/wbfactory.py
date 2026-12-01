"""Generated test workbooks with independently recorded injected defects (answer keys).

The model is deliberately unlike the assessment sample (vertical driver list, 12-year horizontal calc block, per-row
totals column, cumulative row with a special first year). Layout is parameterised (sheet names, order, offsets) so the
same logical model appears in different structures. Each injected defect records (detector category, cell) in KEY.
"""
import openpyxl
from openpyxl.styles import Font
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.utils import get_column_letter as L

N = 12


def q(s):
    return f"'{s}'" if not s.replace('_', '').isalnum() else s


def build(path, defects=(), names=None, order=None, off=(0, 0), named=False, hidden_archive=False, extra_note=True):
    names = {'D': 'Drivers', 'C': 'Calc', 'S': 'Summary', **(names or {})}
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    sh = {k: wb.create_sheet(names[k]) for k in (order or 'DCS')}
    D, C, S = sh['D'], sh['C'], sh['S']; dq, cq = q(names['D']), q(names['C'])
    key = {}
    r0, c0 = 4 + off[0], 2 + off[1]
    D.merge_cells(start_row=r0 - 2, start_column=c0, end_row=r0 - 2, end_column=c0 + 2)
    D.cell(r0 - 2, c0, 'PROJECT DRIVERS')
    rate_whole = 'whole_percent' in defects
    drivers = [('Plant capacity', 80.0, 'MW', None), ('Specific yield', 1.75, 'GWh/MW', None), ('Price', 3.1, 'INR/kWh', None),
               ('Price escalation', 0.02, '% p.a.', '0.0%'), ('Opex year 1', 0.9, 'INR Cr/MW', None), ('Opex inflation', 0.04, '% p.a.', '0.0%'),
               ('Debt', 300.0, 'INR Cr', None), ('Lending rate', 8.5 if rate_whole else 0.085, '% p.a.', None if rate_whole else '0.00%'),
               ('Capex', 420.0, 'INR Cr', None), ('Discount rate', 0.1, '%', '0.0%')]
    if 'disconnected' in defects: drivers.append(('Insurance rate', 0.002, '% of capex', '0.00%'))
    A = {}
    blue = Font(color='0000FF')
    for i, (lab, v, unit, fmt) in enumerate(drivers):
        r = r0 + i
        D.cell(r, c0, lab); cell = D.cell(r, c0 + 1, v); cell.font = blue
        if fmt: cell.number_format = fmt
        D.cell(r, c0 + 2, unit)
        A[lab] = f'{dq}!${L(c0 + 1)}${r}'
        if lab == 'Insurance rate': key['disconnected'] = ('model_health.disconnected_assumption', f"{names['D']}!{L(c0 + 1)}{r}")
        if lab == 'Lending rate' and rate_whole: key['whole_percent'] = ('model_health.units_percent', f"{names['D']}!{L(c0 + 1)}{r}")
    if extra_note:
        D.cell(r0 + len(drivers) + 2, c0, 'Model version'); D.cell(r0 + len(drivers) + 2, c0 + 1, 3)      # descriptive number, no unit/style
    if named:
        wb.defined_names['Price'] = DefinedName('Price', attr_text=A['Price'])
        C.defined_names['Esc'] = DefinedName('Esc', attr_text=A['Price escalation'])           # sheet-scoped
    price = 'Price' if named else A['Price']; esc = 'Esc' if named else A['Price escalation']
    # Calc: year header row 3, rows 5..9, year 0 in column C, years in D..O, totals in P
    first, last, tot = 4, 3 + N, 4 + N
    C.cell(3, 2, 'Year'); [C.cell(3, c, c - 3) for c in range(3, last + 1)]
    labels = {5: 'Revenue', 6: 'Opex', 7: 'Interest', 8: 'Net cash flow', 9: 'Cumulative'}
    for r, lab in labels.items(): C.cell(r, 2, lab)
    C.cell(8, 3, f"=-{A['Capex']}")
    rate = f"{A['Lending rate']}/100" if rate_whole else A['Lending rate']
    for c in range(first, last + 1):
        cl = L(c)
        C.cell(5, c, f"={A['Plant capacity']}*{A['Specific yield']}*{price}*(1+{esc})^({cl}3-1)")
        C.cell(6, c, f"=-{A['Plant capacity']}*{A['Opex year 1']}*(1+{A['Opex inflation']})^({cl}3-1)")
        C.cell(7, c, f"=-{A['Debt']}*{rate}")
        C.cell(8, c, f"=SUM({cl}5:{cl}7)")
        C.cell(9, c, f"=C8+{cl}8" if c == first else f"={L(c - 1)}9+{cl}8")         # valid special first period
    for r in (5, 6, 7, 8):
        C.cell(r, tot, f"=SUM({L(first)}{r}:{L(last)}{r})")                         # per-row total (legit range end)
    if 'hardcode' in defects:
        c = first + 5; C.cell(5, c, 123.45); key['hardcode'] = ('model_health.formula_pattern', f"{names['C']}!{L(c)}5")
    if 'missing' in defects:
        c = first + 7; C.cell(6, c).value = None; key['missing'] = ('model_health.formula_pattern', f"{names['C']}!{L(c)}6")
    S['A1'] = 'Summary'
    S['A3'], S['B3'] = 'Equity IRR', f"=IRR({cq}!C8:{L(last - (1 if 'truncated_range' in defects else 0))}8)"
    S['A4'], S['B4'] = 'NPV', f"={cq}!C8+NPV({A['Discount rate']},{cq}!{L(first)}8:{L(last)}8)"
    S['A5'], S['B5'] = 'Total revenue', f"={cq}!{L(tot)}5"
    S['A6'], S['B6'] = 'Peak cumulative', f"=MAX({cq}!{L(first)}9:{L(last)}9)"
    if 'truncated_range' in defects: key['truncated_range'] = ('model_health.calculation_range', f"{names['S']}!B3")
    if 'broken_ref' in defects:
        S['A7'], S['B7'] = 'Ratio', '=#REF!*2'; key['broken_ref'] = ('model_health.formula_errors', f"{names['S']}!B7")
    if 'div0' in defects:
        S['A8'], S['B8'] = 'Coverage', f"={cq}!{L(first)}5/0"; key['div0'] = ('model_health.formula_errors', f"{names['S']}!B8")
    if hidden_archive or 'hidden_competing' in defects:
        H = wb.create_sheet('Archive'); H.sheet_state = 'hidden'
        H['A1'], H['B1'] = 'Plant capacity', 95.0 if 'hidden_competing' in defects else 80.0
        if 'hidden_competing' in defects: key['hidden_competing'] = ('model_health.competing_assumption', 'Archive!B1')
    wb.save(path)
    return key, {'drivers': A, 'irr_cell': f"{names['S']}!B3", 'price_cell': A['Price'].replace("'", '').replace('$', ''),
                 'npv_cell': f"{names['S']}!B4"}
