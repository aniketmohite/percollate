"""Tender capacity / product extraction and comparable-auction matching.

Two kinds of input:
- the synthetic "clean" test pack (tests/fixtures/clean_pack; skipped when absent): a tender whose facts sit in a summary table,
  a bid model, and an eight-auction Solar (ISTS) history;
- generated tenders and histories with other numbers, labels and products, so nothing depends on the clean pack's values.
"""
import hashlib, json
from pathlib import Path

import openpyxl
import pytest

from app.market import comparables as CMP
from app.market.ingest import build
from app.market.product import compare, normalize_product
from app.tender import document, extract
from app.tender.ops import tender_analysis
from tests.conftest import create_project, upload
from tests.pdf_writer import Page, write_pdf
from tests.test_workbook_api import wait

PACK = Path(__file__).parent / 'fixtures' / 'clean_pack'
TENDER, MODEL, HISTORY = PACK / 'test_tender_clean.pdf', PACK / 'test_bid_model_clean.xlsx', PACK / 'test_auction_history_clean.xlsx'
needs_pack = pytest.mark.skipif(not TENDER.exists(), reason='clean test pack not present')


# ---------------------------------------------------------------- helpers
def table_pdf(path: Path, rows: list[tuple[str, str]], heading='1. Tender summary', extra_pages: list[list[str]] | None = None) -> Path:
    """A one-table tender page: ruled two-column "label | value" rows (pdfplumber reads ruled tables), plus optional prose pages."""
    pg = Page().text(60, 60, 'SYNTHETIC TEST TENDER', 14, bold=True).text(60, 90, heading, 12, bold=True)
    x0, x1, x2, y = 60, 260, 535, 120
    allrows = [('Field', 'Requirement')] + rows
    for i, (a, b) in enumerate(allrows):
        top = y + i * 22
        pg.line(x0, top, x2, top)
        pg.text(x0 + 6, top + 6, a, 10).text(x1 + 6, top + 6, b, 10)
    bottom = y + len(allrows) * 22
    pg.line(x0, bottom, x2, bottom)
    for x in (x0, x1, x2): pg.line(x, y, x, bottom)
    pg.para(60, bottom + 30, ['Bidders shall quote a single tariff in INR per kWh with two decimal places.',
                              'Bids are evaluated by the procurer in accordance with this document and its schedules.',
                              'This document is synthetic and is used only to test document reading.'])
    pages = [pg]
    for lines in extra_pages or []:
        p2 = Page(); p2.para(60, 80, lines); pages.append(p2)
    return write_pdf(pages, path)


def analyse_pdf(path: Path, tmp: Path) -> dict:
    ctx = {'source_path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'source_id': 'SRC-T', 'analysis_dir': str(tmp / 'out')}
    out = tender_analysis({}, ctx, tmp)
    assert out['status'] == 'succeeded', out
    return out['results']


def req(results: dict, rid: str) -> dict:
    return next(r for r in results['requirements'] if r['id'] == rid)


def history_xlsx(path: Path, auctions: list[tuple], bids: list[tuple], cap_header='Capacity (MW)', tariff_header='Final tariff (INR/kWh)') -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active; ws.title = 'Tenders'
    ws.append(['Historical tenders (synthetic)']); ws.append([])
    ws.append(['Tender ID', 'Auction date', 'Agency', cap_header, 'Highest winning tariff (INR/kWh)', 'Technology'])
    for a in auctions: ws.append(list(a))
    wb2 = wb.create_sheet('Bids')
    wb2.append(['Tender ID', 'Bidder', 'Offered capacity (MW)', tariff_header, 'Outcome'])
    for b in bids: wb2.append(list(b))
    wb.save(path)
    return path


def bids_for(aid, base=2.5):
    return [(aid, 'Alpha Power', 200, base, 'Won'), (aid, 'Beta Solar', 200, base + 0.03, 'Won'), (aid, 'Gamma Energy', 200, base + 0.08, 'Lost')]


# ---------------------------------------------------------------- the clean pack
@needs_pack
def test_clean_tender_capacity_is_read_with_citation_and_confidence(tmp_path):
    t = analyse_pdf(TENDER, tmp_path)
    cap = req(t, 'tender_capacity_mw')
    assert cap['kind'] == 'explicit' and cap['value']['value'] == 500 and cap['unit'] == 'MW'
    assert cap['value']['original'] == '500 MW'                                   # the original text is kept next to the number
    ref = cap['references'][0]
    assert ref['source_id'] == 'SRC-T' and ref['page'] == 2 and 'Procurement capacity 500 MW' in ref['excerpt']
    assert cap['validation'] == 'quote_verified' and cap['confidence'] == 'high' and cap['detail']['extraction'] == 'table_row'
    doc = document.parse_pdf(TENDER, tmp_path)
    assert document.find_quote(doc, ref['excerpt'], ref['page'])                  # the citation exists on that page


@needs_pack
def test_clean_tender_other_summary_fields(tmp_path):
    t = analyse_pdf(TENDER, tmp_path)
    got = {k: req(t, k)['value']['value'] for k in ('min_bid_mw', 'max_bid_mw', 'capacity_step_mw', 'ppa_term_years', 'min_cuf_pct', 'scsd_months',
                                                       'emd_per_mw', 'pbg_per_mw')}
    assert got == {'min_bid_mw': 50, 'max_bid_mw': 300, 'capacity_step_mw': 10, 'ppa_term_years': 25, 'min_cuf_pct': 24, 'scsd_months': 18,
                   'emd_per_mw': 500000, 'pbg_per_mw': 1200000}
    for k in got: assert req(t, k)['references'] and req(t, k)['kind'] == 'explicit', k
    # only rules the tender does not state remain as questions; the stated ones are no longer asked
    asked = {i['id'] for i in t['interpretations']}
    assert not asked & {'rule_absent:min_bid_mw', 'rule_absent:max_bid_mw', 'rule_absent:capacity_step_mw'}


@needs_pack
def test_clean_tender_states_no_tariff_ceiling(tmp_path):
    t = analyse_pdf(TENDER, tmp_path)
    c = req(t, 'tariff_ceiling')
    assert c['kind'] == 'missing' and c['value']['value'] is None                 # nothing invented
    assert c['detail'].get('stated_absent') and c['references'][0]['page'] == 2 and 'Not stated' in c['references'][0]['excerpt']
    q = next(i for i in t['interpretations'] if i['id'] == 'rule_absent:tariff_ceiling')
    assert q['references'] and q['references'][0]['page'] == 2                    # the question cites where the tender says so


@needs_pack
def test_clean_tender_product_is_normalised(tmp_path):
    p = analyse_pdf(TENDER, tmp_path)['product']
    assert (p['technology'], p['connection'], p['product']) == ('solar', 'ISTS', 'solar_ists')
    assert p['original'] == 'Solar photovoltaic, ISTS-connected' and p['page'] == 2 and p['method'] == 'table_row' and not p['uncertain']


@needs_pack
def test_clean_history_gives_eight_comparable_auctions(tmp_path):
    t = analyse_pdf(TENDER, tmp_path)
    ds = build(HISTORY, 'SRC-M', {})
    assert ds['counts'] == {'auctions': 8, 'bids': 24}                           # one record per auction, not one per sheet
    sel = CMP.select(ds, CMP.tender_profile(t))
    assert sel['n'] == 8 and len(set(sel['included'])) == 8
    assert all(r['product']['product'] == 'solar_ists' and r['included'] for r in sel['rows'])
    assert all(v and v > 0 for v in sel['capacities'].values())                  # the auction table's "Capacity (MW)" is capacity offered
    st = CMP.market_stats(ds, sel)
    assert st['n'] == 8 and all(p['clearing'] is not None for p in st['per_auction'])   # "Outcome: Won" marks the winners
    assert all(r['category'] == 'Solar (ISTS)' for r in sel['rows'])


@needs_pack
def test_clean_pack_api_keeps_tender_and_model_capacity_apart(client):
    """Full upload journey through the API: the tender's 500 MW drives the auction rules; the model's own capacity stays the
    model's (the tender value is never replaced by it, nor the other way round). Comparables: 8."""
    c = client
    c.post('/api/auth/register', json={'email': 'clean@example.com', 'password': 'password-123'})
    pid = create_project(c, 'Clean pack')['id']
    ids = {}
    for f, cat in ((TENDER, 'tender_document'), (MODEL, 'financial_workbook'), (HISTORY, 'auction_data')):
        r = upload(c, pid, f.name, f.read_bytes(), cat); assert r.status_code == 201, r.text
        ids[cat] = r.json()['document']['id']
    r = c.post(f'/api/projects/{pid}/tender/analysis', json={'use_ai': False}); assert wait(c, pid, r.json()['id'], 120)['status'] == 'succeeded'
    r = c.post(f'/api/projects/{pid}/market/analysis'); assert wait(c, pid, r.json()['id'], 120)['status'] == 'succeeded'
    sid = ids['financial_workbook']
    r = c.post(f'/api/projects/{pid}/workbooks/{sid}/analysis'); assert wait(c, pid, r.json()['id'], 120)['status'] == 'succeeded'
    r = c.post(f'/api/projects/{pid}/workbooks/{sid}/semantic', json={'force': False, 'use_ai': False})
    if r.status_code == 202: assert wait(c, pid, r.json()['id'], 120)['status'] in ('succeeded', 'partial')
    t = c.get(f'/api/projects/{pid}/tender').json()
    cap = next(x for x in t['requirements'] if x['id'] == 'tender_capacity_mw')
    assert cap['value']['value'] == 500 and cap['references'][0]['page'] == 2
    assert t['rules']['tender_capacity_mw'] == 500
    sem = c.get(f'/api/projects/{pid}/workbooks/{sid}/semantic').json()
    model_cap = ((sem.get('concepts') or {}).get('capacity_ac_mw') or {}).get('recommended') or {}
    assert model_cap.get('value') == 100                                           # the model assumes a 100 MW bid
    assert t['rules']['tender_capacity_mw'] != model_cap.get('value')
    m = c.get(f'/api/projects/{pid}/market').json()
    assert m['comparables']['n'] == 8 and m['comparables']['tender_product']['product'] == 'solar_ists'
    rd = c.get(f'/api/projects/{pid}/bid/readiness').json()
    assert not any(b['code'] == 'TENDER_CAPACITY_MISSING' for b in rd.get('blockers', []))


# ---------------------------------------------------------------- generated tenders: other values and labels
@pytest.mark.parametrize('label,value,expected,confidence', [
    ('Tendered capacity', '750 MW', 750, 'high'), ('Total capacity', '1,250 MW', 1250, 'high'), ('Capacity offered', '400 MW', 400, 'high'),
    ('Procurement capacity', '1.2 GW', 1200, 'high'), ('Bid capacity', '900 MW', 900, 'medium'),
])
def test_capacity_labels_values_and_gw(tmp_path, label, value, expected, confidence):
    t = analyse_pdf(table_pdf(tmp_path / 't.pdf', [(label, value), ('Technology', 'Wind, ISTS-connected'), ('PPA term', '25 years')]), tmp_path)
    cap = req(t, 'tender_capacity_mw')
    assert cap['value']['value'] == expected and cap['unit'] == 'MW' and cap['value']['original'] == value and cap['confidence'] == confidence
    if value.endswith('GW'): assert cap['detail'].get('converted_from') == 'GW'


def test_capacity_range_or_missing_is_not_invented(tmp_path):
    """A per-bidder range is not the tendered total, and a missing field stays missing (no value taken from anywhere else)."""
    t = analyse_pdf(table_pdf(tmp_path / 't.pdf', [('Bid capacity', '50 MW to 300 MW per bidder'), ('Technology', 'Solar PV')]), tmp_path)
    for rid in ('tender_capacity_mw', 'ppa_term_years', 'scsd_months', 'tariff_ceiling'):
        r = req(t, rid)
        assert r['kind'] == 'missing' and r['value']['value'] is None and not r['references'], rid


def test_prose_and_table_statement_of_one_value_is_counted_once(tmp_path):
    t = analyse_pdf(table_pdf(tmp_path / 't.pdf', [('Tendered capacity', '600 MW')],
                              extra_pages=[['The total capacity offered under this RfS is 600 MW.']]), tmp_path)
    cap = req(t, 'tender_capacity_mw')
    assert cap['kind'] == 'explicit' and cap['conflict'] == 'none' and cap['value']['value'] == 600
    t2 = analyse_pdf(table_pdf(tmp_path / 't2.pdf', [('Tendered capacity', '600 MW')],
                               extra_pages=[['The total capacity offered under this RfS is 800 MW.']]), tmp_path)
    assert req(t2, 'tender_capacity_mw')['kind'] == 'conflicting'                 # a different value elsewhere is a real conflict


# ---------------------------------------------------------------- product normalisation
@pytest.mark.parametrize('text', ['Solar PV', 'Solar photovoltaic, ISTS-connected', 'Solar (ISTS)', 'ISTS-connected solar', 'interstate solar',
                                  'Inter-State Solar PV power projects', 'SPV (ISTS)'])
def test_solar_variants(text):
    p = normalize_product(text)
    assert p['technology'] == 'solar' and p['original'] == text
    if 'ists' in text.lower() or 'inter' in text.lower(): assert p['connection'] == 'ISTS' and p['product'] == 'solar_ists'


@pytest.mark.parametrize('text,tech,conn', [
    ('Wind (ISTS)', 'wind', 'ISTS'), ('Wind-Solar Hybrid', 'hybrid', None), ('Solar + ESS', 'solar_storage', None), ('Solar with BESS', 'solar_storage', None),
    ('FDRE (assured peak)', 'fdre', None), ('Round-the-clock RE', 'fdre', None), ('Solar (State)', 'solar', 'state'), ('Intra-state solar', 'solar', 'state'),
    ('Standalone battery storage', 'storage', None),
])
def test_other_products_are_distinct(text, tech, conn):
    p = normalize_product(text)
    assert (p['technology'], p['connection']) == (tech, conn)


def test_no_substring_false_positives():
    assert normalize_product('The process is less than the excess')['technology'] is None      # "ess" inside words is not storage
    assert normalize_product('XYZ Pvt Ltd')['technology'] is None                              # "Pvt" is not PV
    assert normalize_product('Solar (ISTS / intra-state)')['uncertain']                        # contradictory connection: flagged


def test_compare_excludes_other_products_and_flags_unstated_connection():
    tender = normalize_product('Solar photovoltaic, ISTS-connected')
    for other in ('Wind (ISTS)', 'Wind-Solar Hybrid', 'Solar + ESS', 'FDRE (assured peak)', 'Solar (State)', 'Battery storage (ISTS)'):
        ok, why, _ = compare(tender, normalize_product(other, short_label=True))
        assert not ok and why, other
    ok, why, unsure = compare(tender, normalize_product('Solar', short_label=True))
    assert ok and unsure == ['grid connection not stated in the auction category']
    assert compare(tender, normalize_product('Solar (ISTS)', short_label=True))[0]


def test_selection_over_a_mixed_history(tmp_path):
    t = analyse_pdf(table_pdf(tmp_path / 't.pdf', [('Tendered capacity', '450 MW'), ('Technology', 'Solar PV, inter-state transmission connected')]), tmp_path)
    cats = {'A-1': 'Solar (ISTS)', 'A-2': 'ISTS Solar PV', 'A-3': 'Wind (ISTS)', 'A-4': 'Wind-Solar Hybrid', 'A-5': 'Solar + ESS',
            'A-6': 'Solar (State)', 'A-7': 'FDRE (assured peak)', 'A-8': 'Solar'}
    auctions = [(k, f'2025-0{i + 1}-10', 'SECI', 500, 2.6, v) for i, (k, v) in enumerate(cats.items())]
    bids = [b for k in cats for b in bids_for(k)]
    ds = build(history_xlsx(tmp_path / 'h.xlsx', auctions, bids), 'SRC-M', {})
    sel = CMP.select(ds, CMP.tender_profile(t))
    assert sorted(sel['included']) == ['A-1', 'A-2', 'A-8']
    row = {r['auction_id']: r for r in sel['rows']}
    assert row['A-8']['uncertain'] and any('grid connection' in n for n in sel['notes'])
    assert 'state' in ' '.join(row['A-6']['reasons']) and 'hybrid' in ' '.join(row['A-4']['reasons'])


def test_unknown_tender_technology_selects_nothing(tmp_path):
    t = analyse_pdf(table_pdf(tmp_path / 't.pdf', [('Tendered capacity', '300 MW')]), tmp_path)
    ds = build(history_xlsx(tmp_path / 'h.xlsx', [('A-1', '2025-01-10', 'SECI', 500, 2.6, 'Solar (ISTS)')], bids_for('A-1')), 'SRC-M', {})
    sel = CMP.select(ds, CMP.tender_profile(t))
    assert sel['n'] == 0 and sel['notes'][0].startswith('The tender technology is unknown')


# ---------------------------------------------------------------- units, duplicates, outcome
def test_paise_and_gw_columns_are_proposed_then_converted(tmp_path):
    auctions = [('A-1', '2025-01-10', 'SECI', 0.5, 2.6, 'Solar (ISTS)')]
    bids = [('A-1', 'Alpha Power', 200, 250, 'Won'), ('A-1', 'Beta Solar', 200, 258, 'Lost')]
    f = history_xlsx(tmp_path / 'h.xlsx', auctions, bids, cap_header='Capacity (GW)', tariff_header='Final tariff (paise/kWh)')
    ds = build(f, 'SRC-M', {})
    props = {p['id']: p for p in ds['proposals']}
    assert 'capacity_unit:Tenders:capacity_offered_mw' in props and 'paise_column:Bids:final_tariff' in props
    assert ds['auctions'][0]['capacity_offered_mw']['value'] == 0.5                   # nothing converted before the user decides
    ds2 = build(f, 'SRC-M', {k: {'decision': 'accept'} for k in props})
    a = ds2['auctions'][0]['capacity_offered_mw']; b = ds2['bids'][0]['final_tariff']
    assert a['value'] == 500 and a['original'] == 0.5 and b['value'] == 2.5 and b['original'] == 250


def test_inr_per_kwh_and_mw_need_no_conversion(tmp_path):
    ds = build(history_xlsx(tmp_path / 'h.xlsx', [('A-1', '2025-01-10', 'SECI', 500, 2.6, 'Solar (ISTS)')], bids_for('A-1')), 'SRC-M', {})
    assert not [p for p in ds['proposals'] if p['type'] in ('unit_conversion', 'currency_assumption')]
    assert ds['auctions'][0]['capacity_offered_mw']['value'] == 500 and ds['bids'][0]['final_tariff']['value'] == 2.5


def test_duplicate_bid_rows_are_not_counted_twice(tmp_path):
    bids = bids_for('A-1') + [bids_for('A-1')[0]]
    f = history_xlsx(tmp_path / 'h.xlsx', [('A-1', '2025-01-10', 'SECI', 500, 2.6, 'Solar (ISTS)')], bids)
    ds = build(f, 'SRC-M', {})
    dup = [p for p in ds['proposals'] if p['id'].startswith('drop_duplicate')]
    assert len(dup) == 1
    ds2 = build(f, 'SRC-M', {dup[0]['id']: {'decision': 'accept'}})
    assert len(CMP.stacks(ds2)['A-1']) == 3


def test_outcome_column_marks_winners(tmp_path):
    ds = build(history_xlsx(tmp_path / 'h.xlsx', [('A-1', '2025-01-10', 'SECI', 500, 2.6, 'Solar (ISTS)')], bids_for('A-1', 2.4)), 'SRC-M', {})
    assert [b['successful']['value'] for b in ds['bids']] == [True, True, False]
    sel = CMP.select(ds, {'tags': ['solar', 'ists'], 'product': normalize_product('Solar ISTS')})
    assert CMP.market_stats(ds, sel)['per_auction'][0]['clearing'] == pytest.approx(2.43)


# ---------------------------------------------------------------- recalculation inputs in prefixed SpreadsheetML
def test_prefixed_spreadsheetml_cells_can_be_patched():
    """Some generators write <x:c r="B6"> (a namespace prefix). Trial tariffs must still be written into a copy of the model;
    before this, every recalculation of such a model failed with "cell B6 does not exist"."""
    from app.workbook.patching import PatchError, _set
    xml = ('<x:worksheet xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><x:sheetData><x:row r="6">'
           '<x:c r="A6" t="str"><x:v>Bid tariff</x:v></x:c><x:c r="B6" s="3"><x:v>2.5</x:v></x:c><x:c r="C6"><x:f>B6*2</x:f><x:v>5</x:v></x:c>'
           '</x:row></x:sheetData></x:worksheet>')
    out = _set(xml, 'B6', 2.61)
    assert '<x:c r="B6" s="3"><x:v>2.61</x:v></x:c>' in out and out.replace('<x:c r="B6" s="3"><x:v>2.61</x:v></x:c>', '') == \
        xml.replace('<x:c r="B6" s="3"><x:v>2.5</x:v></x:c>', '')
    with pytest.raises(PatchError, match='holds a formula'): _set(xml, 'C6', 1.0)
    plain = '<worksheet><sheetData><row r="1"><c r="A1"><v>1</v></c></row></sheetData></worksheet>'
    assert '<c r="A1"><v>2.0</v></c>' in _set(plain, 'A1', 2)


@needs_pack
def test_clean_model_tariff_cell_patches_without_touching_other_parts():
    import io, zipfile
    from app.workbook import patching
    from app.workbook.xmlread import sheet_parts
    src = MODEL.read_bytes()
    out = patching.apply(src, {'Inputs!B6': 2.61})
    z, o = zipfile.ZipFile(io.BytesIO(out)), zipfile.ZipFile(io.BytesIO(src))
    part = sheet_parts(z)['Inputs']
    assert '<x:v>2.61</x:v>' in z.read(part).decode()
    assert all(o.read(n) == z.read(n) for n in o.namelist() if n != part)
