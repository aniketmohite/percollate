"""Structural ingestion, dependency graph and health-scanner tests on generated workbooks (no LibreOffice needed)."""
import uuid

import openpyxl
import pytest
from openpyxl.worksheet.table import Table
from openpyxl.workbook.defined_name import DefinedName

from app.workbook import health
from app.workbook.graph import Graph
from app.workbook.ingest import LimitExceeded, ingest
from tests import wbfactory

LIM = dict(max_sheet_xml_bytes=300e6, max_sheets=200, max_cells=1_000_000, max_formulas=300_000)
ALL_DEFECTS = ('hardcode', 'missing', 'truncated_range', 'disconnected', 'whole_percent', 'hidden_competing', 'broken_ref')


def analyse(path):
    s = ingest(path, LIM); g = Graph(s)
    return s, g, health.scan(s, g, str(uuid.uuid4()))


def found(issues, cat, cell):
    return any(i['category'] == cat and any(f"{r['sheet']}!{r['cell']}" == cell for r in i['references']) for i in issues)


# ------------------------------------------------------------------ ingestion
def test_ingest_metadata_formats_merged_hidden_sparse(tmp_path):
    p = tmp_path / 'm.xlsx'
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Odd Name & Co'
    ws.merge_cells('A1:C1'); ws['A1'] = 'Header'
    ws['A3'] = 0.25; ws['A3'].number_format = '0.0%'
    ws['A4'] = 1234.5; ws['A4'].number_format = '"₹"#,##0.00'
    ws['A5'] = '=A3*2'
    ws['ZZ5000'] = 7                                                     # sparse far-away cell
    import datetime as dt
    ws['A6'] = dt.date(2028, 4, 1); ws['A6'].number_format = 'dd-mmm-yyyy'
    h = wb.create_sheet('Back'); h.sheet_state = 'hidden'; h['A1'] = 1
    wb.defined_names['Rate'] = DefinedName('Rate', attr_text="'Odd Name & Co'!$A$3")
    ws.row_dimensions[10].hidden = True
    wb.save(p)
    s = ingest(p, LIM)
    t = s['totals']
    assert t['sheets'] == 2 and t['hidden_sheets'] == 1 and t['populated_cells'] == 7 and t['formula_cells'] == 1
    assert t['formulas_with_saved_value'] == 0                         # openpyxl writes no cached values -> explicit
    c = s['cells']
    assert c["Odd Name & Co!A3"]['nk'] == 'percent' and c["Odd Name & Co!A4"]['nk'] == 'currency' and c["Odd Name & Co!A6"]['nk'] == 'date'
    assert c["Odd Name & Co!A5"] == {'f': '=A3*2', 'c': None}
    sh = s['sheets'][0]
    assert sh['merged'] == ['A1:C1'] and 10 in sh['hidden_rows'] and sh['used_range'] == 'A1:ZZ5000'
    assert {'name': 'Rate', 'scope': None, 'refers_to': "'Odd Name & Co'!$A$3", 'hidden': False} in s['defined_names']


def test_limits_produce_structured_errors(tmp_path):
    p = tmp_path / 'big.xlsx'; wb = openpyxl.Workbook(); ws = wb.active
    for r in range(1, 301): ws.cell(r, 1, r); ws.cell(r, 2, f'=A{r}*2')
    wb.save(p)
    with pytest.raises(LimitExceeded, match='populated cells'): ingest(p, dict(LIM, max_cells=100))
    with pytest.raises(LimitExceeded, match='formulas'): ingest(p, dict(LIM, max_formulas=50))


def test_saved_values_read_when_present():
    s = ingest(str(pytest.importorskip('pathlib').Path(__file__).resolve().parents[2] / 'spikes/phase-1/fixtures/generated/W6_cache_valid.xlsx'), LIM)
    assert s['totals']['formulas_with_saved_value'] == s['totals']['formula_cells'] > 500


# ------------------------------------------------------------------ dependency graph
def test_graph_refs_names_ranges_tables_dynamic(tmp_path):
    p = tmp_path / 'g.xlsx'
    wb = openpyxl.Workbook(); a = wb.active; a.title = 'In puts'; b = wb.create_sheet('Out')
    a['A1'] = 2; a['A2'] = 3; a['B1'] = '=A1+A2'
    for r in range(1, 2001): a.cell(r, 5, r)                          # E1:E2000
    b['A1'] = "='In puts'!B1*Rate"; b['A2'] = '=SUM(\'In puts\'!E:E)'; b['A3'] = '=INDIRECT("A1")'; b['A4'] = '=Local*2'
    wb.defined_names['Rate'] = DefinedName('Rate', attr_text="'In puts'!$A$2")
    b.defined_names['Local'] = DefinedName('Local', attr_text="'In puts'!$A$1")
    b['C1'], b['D1'] = 'Amt', 'Qty'; b['C2'], b['D2'] = 5, 6; b['C3'], b['D3'] = 7, 8
    b.add_table(Table(displayName='T1', ref='C1:D3')); b['A5'] = '=SUM(T1[Amt])'
    wb.save(p)
    s = ingest(p, LIM); g = Graph(s)
    assert g.prec['In puts!B1'] == {'In puts!A1', 'In puts!A2'}
    assert g.prec['Out!A1'] == {'In puts!B1', 'In puts!A2'}                     # cross-sheet + workbook name
    assert g.prec['Out!A4'] == {'In puts!A1'}                                  # sheet-scoped name
    assert len(g.prec['Out!A2']) == 2000                                       # whole column -> only populated cells
    assert {'Out!C2', 'Out!D3'} <= g.prec['Out!A5']                            # table ref resolved (conservatively, whole table)
    assert [d['cell'] for d in g.dependents('In puts!A1', depth=3)] == ['In puts!B1', 'Out!A4', 'Out!A1']
    assert 'In puts!A1' in g.leaf_inputs('Out!A1') and g.path('In puts!A1', 'Out!A1') == ['In puts!A1', 'In puts!B1', 'Out!A1']
    cov = g.coverage
    assert cov['status'] == 'partial' and any('INDIRECT' in r for r in cov['reasons'])     # dynamic refs reported, not hidden


def test_circular_detection_respects_iteration(tmp_path):
    for iterate in (False, True):
        p = tmp_path / f'c{iterate}.xlsx'; wb = openpyxl.Workbook(); ws = wb.active
        ws['A1'] = 1000; ws['A2'] = '=0.7*(A1+A3)'; ws['A3'] = '=0.1*A2'
        if iterate: wb.calculation.iterate = True
        wb.save(p)
        s, g, iss = analyse(p)
        circ = [i for i in iss if i['category'] == 'model_health.circular_reference']
        assert g.cycles() == [['Sheet!A2', 'Sheet!A3']] and len(circ) == 1
        assert circ[0]['issue_class'] == ('suspected_issue' if iterate else 'confirmed_defect')
        assert circ[0]['severity'] == ('info' if iterate else 'high')


def test_large_workbook_graph_is_bounded(tmp_path):
    p = tmp_path / 'l.xlsx'; wb = openpyxl.Workbook(); ws = wb.active
    for r in range(1, 20001): ws.cell(r, 1, r); ws.cell(r, 2, f'=A{r}*2')
    ws['C1'] = '=SUM(B:B)'; wb.save(p)
    s = ingest(p, LIM); g = Graph(s)
    assert len(g.prec['Sheet!C1']) == 20000 and s['totals']['formula_cells'] == 20001


# ------------------------------------------------------------------ health scanner vs answer keys
@pytest.mark.parametrize('layout', [
    dict(),
    dict(names={'D': 'Assumptions (v2)', 'C': 'Cash flows', 'S': 'KPIs'}, order='SCD'),
    dict(off=(6, 3)),
    dict(named=True),
])
def test_injected_defects_found_in_any_layout(tmp_path, layout):
    p = tmp_path / 'd.xlsx'
    key, _ = wbfactory.build(p, defects=ALL_DEFECTS, **layout)
    s, g, iss = analyse(p)
    missed = [d for d, (cat, cell) in key.items() if not found(iss, cat, cell)]
    assert not missed, (missed, [(i['category'], [r['sheet'] + '!' + r['cell'] for r in i['references']]) for i in iss])
    hc = next(i for i in iss if i['category'] == 'model_health.formula_pattern' and 'Hardcoded' in i['description'])
    assert hc['issue_class'] == 'confirmed_defect' and hc['evidence']['expected_formula'].startswith('=')


@pytest.mark.parametrize('layout', [dict(), dict(names={'D': 'In', 'C': 'CF', 'S': 'Out'}, order='CSD', off=(2, 1)), dict(named=True)])
def test_clean_model_has_no_false_positives(tmp_path, layout):
    p = tmp_path / 'clean.xlsx'
    wbfactory.build(p, defects=(), hidden_archive=True, **layout)     # includes valid exceptions: special first year, totals,
    s, g, iss = analyse(p)                                            # year header sequence, descriptive number, identical hidden data
    assert iss == [], [(i['category'], i['description']) for i in iss]


def test_detection_rates_summary(tmp_path):
    """Recall over individually injected defects + false positives on matched clean twins (reported in the Phase 3 report)."""
    tp = fn = fp = 0
    for d in ALL_DEFECTS:
        p = tmp_path / f'{d}.xlsx'; key, _ = wbfactory.build(p, defects=(d,))
        s, g, iss = analyse(p)
        cat, cell = key[d]
        if found(iss, cat, cell): tp += 1
        else: fn += 1
        fp += sum(1 for i in iss if not any(f"{r['sheet']}!{r['cell']}" == cell for r in i['references']))
    assert (tp, fn) == (len(ALL_DEFECTS), 0) and fp == 0, (tp, fn, fp)
