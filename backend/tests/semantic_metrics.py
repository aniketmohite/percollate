"""Reproducible semantic-mapping metrics against the independent expectations used by tests/test_semantic.py.
Usage: uv run python -m tests.semantic_metrics [out.json]   (deterministic discovery only; no LLM involved)"""
import json, sys, tempfile, time
from pathlib import Path

from tests import semantic_fixtures as F
from tests.test_semantic import CASES, SAMPLE, W1, analyse, evaluate

SAMPLE_KEY = {'capacity_ac_mw': 'Inputs!C6', 'tariff': 'Inputs!C12', 'degradation': 'Inputs!C9', 'opex_year1': 'Inputs!C26',
              'opex_escalation': 'Inputs!C27', 'insurance': 'Inputs!C28', 'ppa_term': 'Inputs!C13', 'debt_share': 'Inputs!C20',
              'interest_rate': 'Inputs!C21', 'loan_tenor': 'Inputs!C22', 'tax_rate': 'Inputs!C30', 'target_return': 'Returns!C11',
              'equity_irr': 'Returns!C8', 'project_irr': 'Returns!C9', 'min_dscr': 'Returns!C10', 'avg_dscr': 'Returns!C12',
              'revenue': 'CashFlow!D9', 'ebitda': 'CashFlow!D11', 'project_cash_flow': 'CashFlow!C26', 'equity_cash_flow': 'CashFlow!C27',
              'capex_per_mw': 'Inputs!C16', 'cuf': 'confirm', 'annual_generation': 'confirm', 'capex_total': 'confirm',
              'npv': None, 'discount_rate': None, 'project_life': None, 'debt_amount': 'Inputs!C23'}
W1_KEY = {'capacity_ac_mw': 'Assumptions!B4', 'tariff': 'Assumptions!F4', 'cuf': 'Assumptions!C4', 'degradation': 'Assumptions!D4',
          'opex_year1': 'Assumptions!H4', 'opex_escalation': 'Assumptions!I4', 'debt_share': 'Assumptions!J4', 'interest_rate': 'Assumptions!K4',
          'loan_tenor': 'Assumptions!L4', 'tax_rate': 'Assumptions!M4', 'discount_rate': 'Assumptions!O4', 'project_irr': 'Results!B12',
          'min_dscr': 'Results!B15', 'avg_dscr': 'Results!B16', 'equity_irr': 'confirm', 'npv': 'confirm',
          'revenue': 'Ops!C3', 'ebitda': 'Ops!E3', 'project_cash_flow': 'Ops!M2', 'equity_cash_flow': 'Ops!L2', 'annual_generation': 'Ops!B3',
          'target_return': None, 'insurance': None, 'ppa_term': None, 'debt_amount': 'Results!B5'}


def main(out=None):
    rows, d = [], Path(tempfile.mkdtemp())
    items = [(n, lambda n=n: (d / f'{n}.xlsx', F.build(d / f'{n}.xlsx', **CASES[n]))) for n in CASES]
    items.append(('W1_phase1_fixture', lambda: (W1, W1_KEY)))
    if SAMPLE.exists(): items.append(('supplied_bid_model', lambda: (SAMPLE, SAMPLE_KEY)))
    for name, mk in items:
        path, exp = mk(); t = time.time(); concepts = analyse(path)[4]['concepts']
        m = evaluate(exp, concepts); m['ms'] = int((time.time() - t) * 1000); m['workbook'] = name
        m['expected_present'] = sum(1 for v in exp.values() if v not in (None, 'confirm'))
        m['expected_ambiguous'] = sum(1 for v in exp.values() if v == 'confirm'); m['expected_absent'] = sum(1 for v in exp.values() if v is None)
        m['needs_confirmation'] = sum(1 for e in concepts.values() if e['status'] == 'needs_confirmation')
        rows.append(m)
    keys = ('auto', 'wrong_confident', 'expected_present', 'expected_ambiguous', 'expected_absent', 'needs_confirmation')
    agg = {k: sum(r[k] for r in rows) for k in keys}
    agg['precision'] = sum(r['precision'] * r['auto'] for r in rows) / max(1, agg['auto'])
    agg['recall'] = sum(r['recall'] * r['expected_present'] for r in rows) / max(1, agg['expected_present'])
    res = {'generated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'method': 'deterministic discovery vs hand-written expectations',
           'workbooks': rows, 'aggregate': agg}
    txt = json.dumps(res, indent=2)
    if out: Path(out).write_text(txt)
    for r in rows:
        print(f"{r['workbook']:42s} auto={r['auto']:2d} precision={r['precision']:.3f} wrong_confident={r['wrong_confident']} recall={r['recall']:.3f} "
              f"abstain={r['abstention_rate']:.2f} asks={r['asks_when_ambiguous']:.2f} needs_conf={r['needs_confirmation']} {r['ms']}ms")
    print('AGGREGATE', {k: (round(v, 3) if isinstance(v, float) else v) for k, v in agg.items()})
    return res


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else None)
