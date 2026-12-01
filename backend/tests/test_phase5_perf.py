"""Phase 5 performance measurements (opt-in: PERCOLLATE_PERF=1). Writes docs/phase-5/performance.json.
Durations are wall-clock on this machine; memory is the peak Python allocation (tracemalloc) plus process max RSS."""
import csv, io, json, os, resource, time, tracemalloc
from decimal import Decimal
from pathlib import Path

import pytest

from tests.test_phase5_supplied import ROOT, _confirm_rules, calc_engine, proj  # noqa: F401
from tests.test_workbook_api import wait

pytestmark = [pytest.mark.skipif(os.environ.get('PERCOLLATE_PERF') != '1', reason='set PERCOLLATE_PERF=1'),
              pytest.mark.skipif(not (ROOT / 'tender.pdf').exists(), reason='assessment files not present')]
OUT = Path(__file__).resolve().parents[2] / 'docs' / 'phase-5' / 'performance.json'


def _measure(fn, repeat=1):
    tracemalloc.start(); t0 = time.perf_counter()
    for _ in range(repeat): r = fn()
    dt = (time.perf_counter() - t0) / repeat
    _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    return r, {'seconds': round(dt, 4), 'peak_python_mb': round(peak / 1e6, 1)}


def test_measure(proj, calc_engine, tmp_path):
    from app.auction.engine import Bid, allocate
    from app.auction.replay import replay_point
    from app.market.comparables import select, stacks
    from app.market.ingest import build
    from app.tender import document, extract
    m = {}
    doc, m['tender_parse_128_pages'] = _measure(lambda: document.parse_pdf(ROOT / 'tender.pdf', tmp_path))
    _, m['tender_deterministic_extraction'] = _measure(lambda: extract.run({'main': doc}, {'main': 's'}))
    dec = {'paise_to_inr:MOCK-2023-008': {'decision': 'accept'}, 'drop_duplicate:Bids:317': {'decision': 'accept'}}
    ds, m['market_ingest_supplied_316_bids'] = _measure(lambda: build(ROOT / 'auction_history.xlsx', 's', dec))
    rows = [['Tender ID', 'Bidder', 'Quoted capacity (MW)', 'Financial bid tariff (INR/kWh)', 'Final e-RA tariff (INR/kWh)', 'Capacity awarded (MW)', 'e-RA date', 'Category']]
    for a in range(2000):
        for b in range(25): rows.append([f'T{a}', f'Bidder {b}', 50 + 10 * (b % 5), 2.6 + b * 0.01, 2.5 + b * 0.01, 50 if b < 10 else 0, '2025-01-15', 'Solar (ISTS)'])
    big = tmp_path / 'big.csv'; buf = io.StringIO(); csv.writer(buf).writerows(rows); big.write_text(buf.getvalue())
    _, m['market_ingest_50000_bid_rows_csv'] = _measure(lambda: build(big, 's', {}))
    sel = select(ds, {'tags': ['solar', 'ists', 'cni']})
    stk = {a: stacks(ds)[a] for a in sel['included']}
    rules = dict(tender_capacity_mw=700, effective_capacity_factor=0.8, min_bid_mw=50, max_bid_mw=700, capacity_step_mw=10, tariff_decimals=2,
                 tariff_precision_mode='truncate', price_band_pct=0.02, price_band_rounding='truncate', min_award_mw=50, min_award_inclusive=True,
                 partial_award_step_mw=10, partial_awards_allowed=True, partial_mandatory_acceptance_pct=0.5, eliminate_highest_before_auction=True,
                 elimination_skip_if_tied=True, elimination_requires_capacity_cover=True, elimination_min_remaining_bidders=3,
                 tie_break=['earlier_last_bid_time', 'lower_first_round_tariff', 'lots'])
    bids = [Bid(id=f'b{i}', final_tariff=Decimal('2.5') + Decimal(i) / 100, capacity_mw=Decimal(100), first_round_tariff=Decimal('2.6') + Decimal(i) / 100) for i in range(13)]
    _, m['auction_allocation_13_bids'] = _measure(lambda: allocate(bids, rules), repeat=500)
    _, m['historical_replay_one_tariff_13_auctions'] = _measure(lambda: replay_point(stk, sel['capacities'], rules, 2.54, 200, 'historical', 'conditional'), repeat=20)
    # full simulation through the real API + run worker + LibreOffice
    c, pid, ids = proj
    t0 = time.perf_counter()
    r = c.post(f'/api/projects/{pid}/tender/analysis', json={'use_ai': False}); wait(c, pid, r.json()['id'], 300)
    m['tender_analysis_run_api'] = {'seconds': round(time.perf_counter() - t0, 2)}
    t0 = time.perf_counter(); r = c.post(f'/api/projects/{pid}/market/analysis'); wait(c, pid, r.json()['id'], 120)
    m['market_analysis_run_api'] = {'seconds': round(time.perf_counter() - t0, 2)}
    base = f'/api/projects/{pid}/workbooks/{ids["financial_workbook"]}'
    for s in ('analysis', 'baseline'): wait(c, pid, c.post(f'{base}/{s}').json()['id'], 180)
    wait(c, pid, c.post(f'{base}/semantic', json={}).json()['id'], 300)
    _confirm_rules(c, pid, c.get(f'/api/projects/{pid}/tender').json())
    wait(c, pid, c.post(f'/api/projects/{pid}/market/decisions', json={'proposal_id': 'paise_to_inr:MOCK-2023-008', 'decision': 'accept'}).json()['id'], 120)
    for label, alt in (('bid_simulation_21_tariffs_one_capacity', []), ('bid_simulation_21_tariffs_three_capacities', [100, 300])):
        c.put(f'/api/projects/{pid}/bid/settings', json={'capacity_mw': 200, 'target_equity_irr': 0.14, 'tie_policy': 'lose', 'alternative_capacities': alt,
                                                         'grid': {'from': 2.45, 'to': 2.65, 'step': 0.01}})
        t0 = time.perf_counter(); r = c.post(f'/api/projects/{pid}/bid/simulations'); run = wait(c, pid, r.json()['id'], 600)
        res = run['results']
        m[label] = {'seconds': round(time.perf_counter() - t0, 2), 'libreoffice_recalculations': res['engine']['scenarios'], 'timings_ms': res['timings_ms'],
                    'result_json_kb': round(len(json.dumps(res)) / 1024, 1)}
    m['process_max_rss_mb'] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 1)       # macOS reports bytes
    m['machine_note'] = 'Measured on the development Mac; LibreOffice headless; 2 calculation worker slots.'
    OUT.parent.mkdir(parents=True, exist_ok=True); OUT.write_text(json.dumps(m, indent=2))
    print(json.dumps(m, indent=2))
