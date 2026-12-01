"""Generate and SEAL the two held-out evaluation workbooks (H1, H2).

Sealing rules: no engine, ingestion rule or semantic mapping may be run on or tuned against these files before the final
evaluation phase. This script writes the workbooks + SEAL.json (hashes) + expected_sealed.json (independent reference
results). The expected values come from the plain-Python reference functions below, written from the spec in
heldout/README.md, not from any engine.
Limitation: these are developer-authored; they are not equivalent to a third-party workbook.
"""
import calendar, datetime as dt, hashlib, json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'fixtures'))
import openpyxl
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.utils import get_column_letter as L
import reference as ref

MONTHLY_CUF = [0.22, 0.25, 0.27, 0.28, 0.26, 0.20, 0.16, 0.17, 0.21, 0.24, 0.23, 0.21]


# ---------------------------------------------------------------- H1: seasonal profile + sculpted debt (horizontal years)
H1 = dict(mw=120.0, degr=0.006, tariff=2.48, capex_cr=3.85, om_cr_y1=0.055, om_esc=0.035, base_rate=0.0825,
          spread_bps=125.0, tenor=16, target_dscr=1.30, tax=0.2517, years=25)


def h1_reference(p=H1):
    rate = p['base_rate'] + p['spread_bps'] / 10000
    days = [calendar.monthrange(2027, m)[1] for m in range(1, 13)]        # non-leap reference year
    gen1 = sum(c * d * 24 for c, d in zip(MONTHLY_CUF, days)) * p['mw'] / 1000   # MU
    cost = p['mw'] * p['capex_cr']
    cfads_pre = []
    for y in range(1, p['years'] + 1):
        gen = gen1 * (1 - p['degr']) ** (y - 1)
        rev = gen * p['tariff'] / 10
        om = p['mw'] * p['om_cr_y1'] * (1 + p['om_esc']) ** (y - 1)
        cfads_pre.append(rev - om)
    ds = [cfads_pre[y] / p['target_dscr'] if y < p['tenor'] else 0.0 for y in range(p['years'])]
    debt = ref.npv(rate, ds)
    debt = min(debt, 0.75 * cost)
    eq = [-(cost - debt)]
    bal = debt
    for y in range(p['years']):
        intr = bal * rate if y < p['tenor'] else 0.0
        d_s = min(ds[y], bal + intr) if y < p['tenor'] else 0.0
        prin = d_s - intr; bal -= prin
        pbt = cfads_pre[y] - intr - cost / p['years']
        tax = max(0.0, pbt * p['tax'])
        eq.append(cfads_pre[y] - tax - d_s)
    return dict(gen_y1=gen1, debt=debt, gearing=debt / cost, equity_irr=ref.irr(eq), rate=rate)


def build_h1(path):
    p = H1; wb = openpyxl.Workbook(); s = wb.active; s.title = 'Setup'
    s.merge_cells('C3:E3'); s['C3'] = 'PROJECT SETUP – HELD-OUT H1'
    s['C5'], s['D5'], s['E5'] = 'Item', 'Input', 'Units'
    rows = [('Plant capacity', p['mw'], 'MWac'), ('Annual output decline', p['degr'], '%/yr'), ('Levelised PPA rate', p['tariff'], 'Rs/kWh'),
            ('All-in capex', p['capex_cr'], 'Rs Cr per MW'), ('Opex first year', p['om_cr_y1'], 'Rs Cr per MW'), ('Opex inflation', p['om_esc'], '%/yr'),
            ('Base lending rate', p['base_rate'], '%'), ('Lender margin', p['spread_bps'], 'bps'), ('Loan life', p['tenor'], 'years'),
            ('Sizing DSCR', p['target_dscr'], 'x'), ('Effective tax', p['tax'], '%'), ('Operating life', p['years'], 'years')]
    A = {}
    for i, (lab, v, u) in enumerate(rows, start=6):
        s[f'C{i}'], s[f'D{i}'], s[f'E{i}'] = lab, v, u; A[lab] = f'Setup!$D${i}'
    s['C19'] = 'All-in interest'; s['D19'] = f"={A['Base lending rate']}+{A['Lender margin']}/10000"; s['E19'] = '%'
    wb.defined_names['AllInRate'] = DefinedName('AllInRate', attr_text='Setup!$D$19')
    pr = wb.create_sheet('Profile')
    pr['A1'] = 'Month'; pr['A2'] = 'PLF'; pr['A3'] = 'Days'
    for m in range(12):
        c = L(m + 2); pr[f'{c}1'] = m + 1; pr[f'{c}2'] = MONTHLY_CUF[m]; pr[f'{c}3'] = calendar.monthrange(2027, m + 1)[1]
    pr['A5'] = 'Year-1 MU'; pr['B5'] = f"=SUMPRODUCT(B2:M2,B3:M3)*24*{A['Plant capacity']}/1000"
    pr['A6'] = 'July PLF (lookup)'; pr['B6'] = '=HLOOKUP(7,B1:M2,2,FALSE)'
    an = wb.create_sheet('Annual'); n = p['years']
    labels = ['Year', 'Energy MU', 'Revenue', 'Opex', 'CFADS pre-tax', 'Sculpted debt service', 'Opening debt', 'Interest',
              'Debt service', 'Principal', 'Closing debt', 'Depreciation', 'PBT', 'Tax', 'Equity flow']
    for i, lab in enumerate(labels, start=1): an.cell(i, 1, lab)
    an['B15'] = '=-(Annual!B16)'  # placeholder replaced below
    for y in range(0, n + 1):
        c = L(y + 2); pc = L(y + 1)
        an[f'{c}1'] = y
        if y == 0:
            an[f'{c}11'] = '=Summary!B3'; an[f'{c}15'] = '=-(Summary!B2-Summary!B3)'; continue
        an[f'{c}2'] = f"=Profile!$B$5*(1-{A['Annual output decline']})^({c}1-1)"
        an[f'{c}3'] = f"={c}2*{A['Levelised PPA rate']}/10"
        an[f'{c}4'] = f"={A['Plant capacity']}*{A['Opex first year']}*(1+{A['Opex inflation']})^({c}1-1)"
        an[f'{c}5'] = f'={c}3-{c}4'
        an[f'{c}6'] = f"=IF({c}1<={A['Loan life']},{c}5/{A['Sizing DSCR']},0)"
        an[f'{c}7'] = f'={pc}11'
        an[f'{c}8'] = f"=IF({c}1<={A['Loan life']},{c}7*AllInRate,0)"
        an[f'{c}9'] = f"=IF({c}1<={A['Loan life']},MIN({c}6,{c}7+{c}8),0)"
        an[f'{c}10'] = f'={c}9-{c}8'
        an[f'{c}11'] = f'={c}7-{c}10'
        an[f'{c}12'] = f"=Summary!$B$2/{A['Operating life']}"
        an[f'{c}13'] = f'={c}5-{c}8-{c}12'
        an[f'{c}14'] = f"=MAX(0,{c}13*{A['Effective tax']})"
        an[f'{c}15'] = f'={c}5-{c}14-{c}9'
    last = L(n + 2)
    sm = wb.create_sheet('Summary')
    sm['A2'] = 'Capex Rs Cr'; sm['B2'] = f"={A['Plant capacity']}*{A['All-in capex']}"
    sm['A3'] = 'Debt sized'; sm['B3'] = f'=MIN(NPV(AllInRate,Annual!C6:{last}6),0.75*B2)'
    sm['A4'] = 'Gearing'; sm['B4'] = '=B3/B2'
    sm['A5'] = 'Equity IRR'; sm['B5'] = f'=IRR(Annual!B15:{last}15)'
    sm['A6'] = 'Year-1 energy MU'; sm['B6'] = '=Profile!B5'
    wb.save(path)
    e = h1_reference()
    return {'Summary!B3': e['debt'], 'Summary!B4': e['gearing'], 'Summary!B5': e['equity_irr'], 'Summary!B6': e['gen_y1'],
            'Profile!B6': MONTHLY_CUF[6], 'Setup!D19': e['rate']}


# ---------------------------------------------------------------- H2: escalating tariff, dates, XNPV, hidden calc sheet, sheet-scoped names
H2 = dict(mw=60.0, cuf=0.245, tariff0=2.90, esc=0.01, esc_years=10, capex=4.4, om=0.06, disc=0.105, start=dt.date(2028, 7, 1), years=20)


def h2_reference(p=H2):
    cost = p['mw'] * p['capex']
    flows, dates = [-cost], [p['start']]
    lcoe_num, lcoe_den = cost, 0.0
    for y in range(1, p['years'] + 1):
        t = p['tariff0'] * (1 + p['esc']) ** min(y - 1, p['esc_years'])
        gen = p['mw'] * p['cuf'] * 8760 / 1000
        cf = gen * t / 10 - p['mw'] * p['om']
        d = ref.eomonth(ref.edate(p['start'], 12 * y), 0)
        flows.append(cf); dates.append(d)
        lcoe_num += p['mw'] * p['om'] / (1 + p['disc']) ** y; lcoe_den += gen / (1 + p['disc']) ** y
    return dict(xnpv=ref.xnpv(p['disc'], flows, dates), xirr=ref.xirr(flows, dates), lcoe=lcoe_num / lcoe_den * 10,
                tariff_y15=p['tariff0'] * (1 + p['esc']) ** min(14, p['esc_years']))


def build_h2(path):
    p = H2; wb = openpyxl.Workbook(); d = wb.active; d.title = 'Drivers'
    items = [('MW', p['mw']), ('Net CUF', p['cuf']), ('Starting tariff', p['tariff0']), ('Indexation', p['esc']),
             ('Indexation years', p['esc_years']), ('Capex/MW (Cr)', p['capex']), ('O&M/MW (Cr)', p['om']), ('Hurdle', p['disc']),
             ('Start date', f"=DATE({p['start'].year},{p['start'].month},{p['start'].day})"), ('Tenure', p['years'])]
    for i, (k, v) in enumerate(items, start=2):
        d[f'A{i}'] = k; d[f'B{i}'] = v
    cs = wb.create_sheet('calc'); cs.sheet_state = 'hidden'
    cs.defined_names['esc_cap'] = DefinedName('esc_cap', attr_text='Drivers!$B$6')   # sheet-scoped on hidden calc sheet
    cs['A1'], cs['B1'], cs['C1'], cs['D1'], cs['E1'] = 'Yr', 'Date', 'Tariff', 'Cash flow', 'DF'
    cs['A2'] = 0; cs['B2'] = '=Drivers!B10'; cs['D2'] = '=-Drivers!B2*Drivers!B7'
    for y in range(1, p['years'] + 1):
        r = y + 2
        cs[f'A{r}'] = y
        cs[f'B{r}'] = f'=EOMONTH(EDATE(Drivers!$B$10,12*A{r}),0)'
        cs[f'C{r}'] = f'=Drivers!$B$4*(1+Drivers!$B$5)^MIN(A{r}-1,esc_cap)'
        cs[f'D{r}'] = f'=Drivers!$B$2*Drivers!$B$3*8760/1000*C{r}/10-Drivers!$B$2*Drivers!$B$8'
        cs[f'E{r}'] = f'=1/(1+Drivers!$B$9)^A{r}'
    last = p['years'] + 2
    o = wb.create_sheet('Outputs')
    o['A1'] = 'XNPV @ hurdle'; o['B1'] = f'=XNPV(Drivers!B9,calc!D2:D{last},calc!B2:B{last})'
    o['A2'] = 'XIRR'; o['B2'] = f'=IFERROR(XIRR(calc!D2:D{last},calc!B2:B{last}),"n/a")'
    o['A3'] = 'LCOE Rs/kWh'; o['B3'] = (f'=(Drivers!B2*Drivers!B7+SUMPRODUCT(calc!E3:E{last})*Drivers!B2*Drivers!B8)'
                                        f'/(SUMPRODUCT(calc!E3:E{last})*Drivers!B2*Drivers!B3*8760/1000)*10')
    o['A4'] = 'Tariff in year 15'; o['B4'] = '=INDEX(calc!C3:C22,MATCH(15,calc!A3:A22,0))'
    wb.save(path)
    e = h2_reference()
    return {'Outputs!B1': e['xnpv'], 'Outputs!B2': e['xirr'], 'Outputs!B3': e['lcoe'], 'Outputs!B4': e['tariff_y15']}


def main():
    sealed = HERE / 'sealed'; sealed.mkdir(exist_ok=True)
    if (sealed / 'SEAL.json').exists():
        print('already sealed; refusing to regenerate (would break the seal)'); return
    exp = {'H1_heldout.xlsx': build_h1(sealed / 'H1_heldout.xlsx'), 'H2_heldout.xlsx': build_h2(sealed / 'H2_heldout.xlsx')}
    (sealed / 'expected_sealed.json').write_text(json.dumps(exp, indent=1))
    seal = {n: hashlib.sha256((sealed / n).read_bytes()).hexdigest() for n in ('H1_heldout.xlsx', 'H2_heldout.xlsx', 'expected_sealed.json')}
    seal['sealed_at'] = dt.datetime.now().isoformat(timespec='seconds'); seal['rule'] = 'Do not open with any engine or ingestion code before Phase 6.'
    (sealed / 'SEAL.json').write_text(json.dumps(seal, indent=1))
    print('sealed:', {k: v[:12] for k, v in seal.items() if k.endswith(('xlsx', 'json'))})


if __name__ == '__main__':
    main()
