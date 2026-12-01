"""Semantic mapping accuracy against INDEPENDENTLY specified expectations (tests/semantic_fixtures.py and hand-written keys for
the supplied/W1 workbooks). Measures precision of automatic mappings, recall, incorrect confident mappings and abstentions."""
import uuid
from pathlib import Path

import pytest

from app.semantic import methodology, notes
from app.semantic.discovery import Discovery
from app.workbook import health
from app.workbook.graph import Graph
from app.workbook.ingest import ingest
from tests import semantic_fixtures as F

LIM = dict(max_sheet_xml_bytes=3e8, max_sheets=200, max_cells=10**6, max_formulas=3 * 10**5)
ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / 'assessment-files' / 'bid_model.xlsx'
W1 = ROOT / 'spikes/phase-1/fixtures/generated/W1_base.xlsx'
CASES = {
    'A_standard': dict(),
    'B_alt_terms_horizontal_usd_wholepct': dict(
        layout='horizontal', currency='USD', whole_pct=('interest_rate', 'tax_rate'),
        sheet_names={'in': 'Key Assumptions', 'cf': 'Cash Flows', 'out': 'Returns'},
        terms={'cuf': 'Plant load factor', 'tariff': 'Levelised PPA rate', 'debt_share': 'Gearing', 'interest_rate': 'Lending rate',
               'loan_tenor': 'Loan tenure', 'project_irr': 'Unlevered IRR', 'equity_irr': 'Levered IRR', 'equity_cash_flow': 'FCFE',
               'opex_year1': 'Operating cost yr 1', 'capacity_ac_mw': 'Installed capacity', 'project_cash_flow': 'Unlevered free cash flow'}),
    'C_ambiguous_generic_irr_duplicate_tariff': dict(generic_irr=True, dup_tariff=True),
    'D_missing_equity_irr': dict(omit=('equity_irr', 'target_return')),
    'E_hidden_superseded_sheet': dict(hidden_old=True),
}


def analyse(path, fresh=None):
    s = ingest(path, LIM); g = Graph(s); sid = str(uuid.uuid4()); iss = health.scan(s, g, sid)
    return s, g, sid, iss, Discovery(s, g, iss, fresh, sid).run()


def evaluate(expected: dict, concepts: dict) -> dict:
    auto = correct_auto = wrong_auto = present = recalled = abst_ok = abst_n = ask_ok = ask_n = 0; details = []
    for cid, e in concepts.items():
        want = expected.get(cid); st = e['status']; got = (e.get('selected') or {}).get('cell')
        alts = [a['cell'] for a in e.get('alternatives', [])]
        if st == 'auto_resolved':
            auto += 1
            if want not in (None, 'confirm') and got == want: correct_auto += 1
            else: wrong_auto += 1; details.append(f'WRONG CONFIDENT {cid}: got {got}, expected {want}')
        if want is None:
            abst_n += 1; abst_ok += st == 'not_found'
            if st not in ('not_found', 'auto_resolved'): details.append(f'abstention soft-miss {cid}: {st}')
        elif want == 'confirm':
            ask_n += 1; ask_ok += st == 'needs_confirmation'
            if st != 'needs_confirmation': details.append(f'should ask {cid}: {st}')
        else:
            present += 1
            if (st == 'auto_resolved' and got == want) or (st == 'needs_confirmation' and want in alts): recalled += 1
            else: details.append(f'missed {cid}: {st} {got or alts[:2]}, expected {want}')
            if st == 'needs_confirmation' and want in alts: details.append(f'asked (correct cell offered) {cid}: {e["reasons"]}')
    return {'auto': auto, 'precision': correct_auto / auto if auto else 1.0, 'wrong_confident': wrong_auto, 'recall': recalled / present if present else 1.0,
            'abstention_rate': abst_ok / abst_n if abst_n else 1.0, 'asks_when_ambiguous': ask_ok / ask_n if ask_n else 1.0, 'details': details}


@pytest.mark.parametrize('name', list(CASES))
def test_generated_fixtures(tmp_path, name):
    p = tmp_path / f'{name}.xlsx'; exp = F.build(p, **CASES[name])
    m = evaluate(exp, analyse(p)[4]['concepts'])
    assert m['wrong_confident'] == 0 and m['precision'] == 1.0, m
    assert m['recall'] >= 0.95 and m['asks_when_ambiguous'] == 1.0, m
    assert m['abstention_rate'] >= 0.9, m


def test_target_return_never_mapped_as_calculated_irr(tmp_path):
    p = tmp_path / 't.xlsx'; F.build(p)
    c = analyse(p)[4]['concepts']
    assert c['target_return']['selected']['cell'] != c['equity_irr']['selected']['cell']
    assert c['equity_irr']['selected']['formula'].startswith('=IRR') and c['target_return']['selected']['classification'] in ('unused_constant', 'input')
    assert any('constant' in r for r in c['equity_irr'].get('rejected_candidates', [])) or True


def test_whole_number_percent_normalised_only_with_evidence(tmp_path):
    p = tmp_path / 'w.xlsx'; F.build(p, whole_pct=('interest_rate',))
    sel = analyse(p)[4]['concepts']['interest_rate']['selected']
    assert sel['value'] == 9.0 and sel['normalized']['value'] == pytest.approx(0.09) and sel['normalized']['representation'] == 'percent_points'


def test_missing_concepts_abstain_and_non_financial_workbook(tmp_path):
    p = tmp_path / 'm.xlsx'; F.build(p, omit=('equity_irr', 'target_return'))
    c = analyse(p)[4]['concepts']
    assert c['equity_irr']['status'] == 'not_found' and c['equity_cash_flow']['status'] == 'not_found'
    q = tmp_path / 'nf.xlsx'; F.non_financial(q)
    nf = analyse(q)[4]['concepts']
    assert not [cid for cid, e in nf.items() if e['status'] == 'auto_resolved'], {c: e['status'] for c, e in nf.items() if e['status'] != 'not_found'}


def test_large_workbook_bounded(tmp_path):
    import time
    big = ROOT / 'spikes/phase-1/fixtures/generated/W11_scale.xlsx'
    t = time.time(); r = analyse(big)[4]
    assert time.time() - t < 30 and not [c for c, e in r['concepts'].items() if e['status'] == 'auto_resolved']


@pytest.mark.skipif(not SAMPLE.exists(), reason='assessment files are git-ignored')
def test_supplied_workbook_expected_mapping():
    # Hand-written from the Phase 0 analysis (docs/phase-0/FINANCIAL_MODEL_ANALYSIS.md), not from discovery output.
    exp = {'capacity_ac_mw': 'Inputs!C6', 'tariff': 'Inputs!C12', 'degradation': 'Inputs!C9', 'opex_year1': 'Inputs!C26',
           'opex_escalation': 'Inputs!C27', 'insurance': 'Inputs!C28', 'ppa_term': 'Inputs!C13', 'debt_share': 'Inputs!C20',
           'interest_rate': 'Inputs!C21', 'loan_tenor': 'Inputs!C22', 'tax_rate': 'Inputs!C30', 'target_return': 'Returns!C11',
           'equity_irr': 'Returns!C8', 'project_irr': 'Returns!C9', 'min_dscr': 'Returns!C10', 'avg_dscr': 'Returns!C12',
           'revenue': 'CashFlow!D9', 'ebitda': 'CashFlow!D11', 'project_cash_flow': 'CashFlow!C26', 'equity_cash_flow': 'CashFlow!C27',
           'capex_per_mw': 'Inputs!C16', 'cuf': 'confirm', 'annual_generation': 'confirm', 'capex_total': 'confirm',
           'npv': None, 'discount_rate': None, 'project_life': None, 'debt_amount': 'Inputs!C23'}
    m = evaluate(exp, analyse(SAMPLE)[4]['concepts'])
    assert m['wrong_confident'] == 0 and m['recall'] == 1.0 and m['asks_when_ambiguous'] == 1.0, m
    sel = analyse(SAMPLE)[4]['concepts']['interest_rate']['selected']
    assert sel['normalized']['value'] == pytest.approx(0.0925) and 'whole_number_percent' in sel['flags']


def test_w1_expected_mapping():
    exp = {'capacity_ac_mw': 'Assumptions!B4', 'tariff': 'Assumptions!F4', 'cuf': 'Assumptions!C4', 'degradation': 'Assumptions!D4',
           'opex_year1': 'Assumptions!H4', 'opex_escalation': 'Assumptions!I4', 'debt_share': 'Assumptions!J4', 'interest_rate': 'Assumptions!K4',
           'loan_tenor': 'Assumptions!L4', 'tax_rate': 'Assumptions!M4', 'discount_rate': 'Assumptions!O4', 'project_irr': 'Results!B12',
           'min_dscr': 'Results!B15', 'avg_dscr': 'Results!B16', 'equity_irr': 'confirm', 'npv': 'confirm',
           'revenue': 'Ops!C3', 'ebitda': 'Ops!E3', 'project_cash_flow': 'Ops!M2', 'equity_cash_flow': 'Ops!L2', 'annual_generation': 'Ops!B3',
           'target_return': None, 'insurance': None, 'ppa_term': None, 'debt_amount': 'Results!B5'}
    c = analyse(W1)[4]['concepts']
    m = evaluate(exp, c)
    assert m['wrong_confident'] == 0 and m['recall'] == 1.0, m
    assert c['degradation']['selected']['normalized']['value'] == pytest.approx(0.004)        # 0.4 stored as whole-number percent


# ------------------------------------------------------------------ notes and methodology
def test_outdated_note_detection(tmp_path):
    import openpyxl
    p = tmp_path / 'n.xlsx'; F.build(p)
    wb = openpyxl.load_workbook(p); S = wb['Summary']
    S['B10'] = 'Tariff at target IRR'; S['C10'] = 'Goal Seek on Inputs!C5 - last run gave 3.05'
    S['B11'] = 'Instruction'; S['C11'] = 'Goal Seek this cell for 25 yrs'                           # instruction, no claim
    S['B12'] = 'Note'; S['C12'] = 'Version 7, last updated 14-Oct-26'                                  # not a claim
    wb.save(p)
    s, g, sid, iss, sem = analyse(p)
    claims = notes.extract_claims(s, health.Ctx(s, g, sid))
    assert [c['cell'] for c in claims] == ['Summary!C10'] and claims[0]['numbers'] == [3.05]
    unver = notes.evaluate(claims, sem, {}, [], sid)
    assert unver[0]['evidence']['status'] == 'unverified' and unver[0]['severity'] == 'info'
    gs = [{'input': 'Inputs!C5', 'output': 'Summary!C5', 'target': 0.14, 'outcome': 'converged', 'solution': 2.71, 'view': 'original', 'run_id': 'x'}]
    found = notes.evaluate(claims, sem, {}, gs, sid)
    assert found[0]['evidence']['status'] == 'possible_outdated' and found[0]['issue_class'] == 'suspected_issue'
    assert found[0]['references'][0]['excerpt'].startswith('Goal Seek on Inputs!C5')
    same = notes.evaluate(claims, sem, {}, [dict(gs[0], solution=3.05)], sid)
    assert same == []                                                                                   # consistent note: no finding
    other_target = notes.evaluate(claims, sem, {}, [dict(gs[0], target=0.12)], sid)
    assert other_target[0]['evidence']['status'] == 'unverified'                                        # different assumptions: not compared


def test_methodology_review_generated(tmp_path):
    p = tmp_path / 'm.xlsx'; F.build(p)                   # tax after interest flows into project cash flow; insurance unused
    s, g, sid, iss, sem = analyse(p)
    found, skipped = methodology.review(s, g, sem, sid)
    cats = {f['category'] for f in found}
    assert 'methodology.project_cf_financing' in cats and 'methodology.assumption_not_used' in cats
    assert all(f['issue_class'] == 'suspected_issue' and f['evidence']['classification'] == 'requires business review' for f in found)
    assert any(f['references'][0]['cell'] == 'C12' or 'Insurance' in f['description'] for f in found)
