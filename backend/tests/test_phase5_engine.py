"""Auction engine and replay: hand-computed edge cases (independent of production output), plus recommendation logic."""
from decimal import Decimal as D

import pytest

from app.auction.engine import Bid, allocate, band_bound, our_outcome, quantize_tariff, validate_our_bid
from app.bid.recommend import recommend

BASE = dict(tender_capacity_mw=500, effective_capacity_factor=0.8, min_bid_mw=50, max_bid_mw=500, capacity_step_mw=10, tariff_decimals=2,
            tariff_precision_mode='truncate', price_band_pct=0.02, price_band_rounding='truncate', min_award_mw=50, min_award_inclusive=True,
            partial_award_step_mw=10, partial_awards_allowed=True, partial_mandatory_acceptance_pct=0.5, eliminate_highest_before_auction=False,
            tie_break=['earlier_last_bid_time', 'lower_first_round_tariff', 'lots'])


def b(i, t, mw, fr=None, ts=None, ours=False):
    return Bid(id=i, final_tariff=D(str(t)), capacity_mw=D(str(mw)), first_round_tariff=D(str(fr)) if fr else None, timestamp=ts, ours=ours)


def mw(res, i): return D(res['awards'][i]['mw'])


def test_eligible_capacity_and_band_by_hand():
    # S_T = 1000 -> S_E = min(800, 500) = 500. L1 = 2.50, bound = trunc(2.55) = 2.55
    bids = [b('a', 2.50, 200), b('b', 2.53, 200), b('c', 2.55, 300), b('d', 2.56, 300)]
    r = allocate(bids, BASE)
    assert r['S_T'] == '1000' and D(r['S_E']) == 500 and r['band_bound'] == '2.55'
    assert (mw(r, 'a'), mw(r, 'b'), mw(r, 'c'), mw(r, 'd')) == (200, 200, 100, 0)       # c partial 100 of 300; d above range
    assert r['awards']['c']['acceptance'] == 'optional' and r['awards']['d']['status'] == 'outside_range'
    assert any(t['step'] == 'outside_range' for t in r['trace'])


def test_under_subscription_awards_less_than_tender():
    # S_T = 400 -> S_E = 0.8 * 400 = 320 < 500. a 200 + b 100 = 300; 20 MW left for a2 is below the 50 MW minimum -> 20 unallocated
    r = allocate([b('a', 2.5, 200), b('b', 2.5, 100, ts=2), b('a2', 2.51, 100)], BASE)
    assert D(r['S_E']) == 320 and D(r['unallocated_mw']) == 20
    assert (mw(r, 'a'), mw(r, 'b'), mw(r, 'a2')) == (200, 100, 0) and r['awards']['a2']['status'] == 'below_minimum'


def test_band_rounding_modes_differ():
    l1 = D('1.65')
    assert band_bound(l1, {**BASE, 'price_band_rounding': 'truncate'}) == D('1.68')
    assert band_bound(D('1.675'), {**BASE, 'price_band_rounding': 'round'}) == D('1.71')       # 1.7085 -> 1.71
    assert band_bound(D('1.675'), {**BASE, 'price_band_rounding': 'truncate'}) == D('1.70')
    assert band_bound(l1, {**BASE, 'price_band_rounding': 'none'}) == D('1.6830')


def test_tariff_precision_truncates_not_rounds():
    assert quantize_tariff(D('1.637'), BASE) == D('1.63')
    assert quantize_tariff(D('1.637'), {**BASE, 'tariff_precision_mode': 'round'}) == D('1.64')


def test_tie_without_timestamps_gives_conditional_range():
    # remaining after a: 400 - 300 = 100; ours (100) ties with x (100) at 2.52 with no time stamps -> 0 or 100 for us
    bids = [b('a', 2.50, 300), b('x', 2.52, 100), b('ours', 2.52, 100, ours=True), b('y', 2.53, 100)]
    rules = {**BASE, 'tender_capacity_mw': 400, 'effective_capacity_factor': None}
    o = our_outcome(bids, rules, 'conditional')
    assert o['conditional'] and (D(o['mw_low']), D(o['mw_high'])) == (0, 100) and 'time stamps' in o['order_notes'][0]['reason']
    assert D(our_outcome(bids, rules, 'lose')['mw_low']) == 0 and D(our_outcome(bids, rules, 'win')['mw_high']) == 100


def test_tie_with_timestamps_is_decided():
    bids = [b('a', 2.50, 300), b('x', 2.52, 100, ts=5.0), b('ours', 2.52, 100, ts=3.0, ours=True)]
    o = our_outcome(bids, {**BASE, 'tender_capacity_mw': 400, 'effective_capacity_factor': None}, 'conditional')
    assert not o['conditional'] and D(o['mw_low']) == 100


def test_tie_same_timestamp_falls_to_first_round_tariff():
    bids = [b('a', 2.50, 300), b('x', 2.52, 100, fr=2.60, ts=1.0), b('ours', 2.52, 100, fr=2.58, ts=1.0, ours=True)]
    o = our_outcome(bids, {**BASE, 'tender_capacity_mw': 400, 'effective_capacity_factor': None}, 'conditional')
    assert not o['conditional'] and D(o['mw_low']) == 100


def test_minimum_award_inclusive_vs_exclusive():
    # 500 tender, no factor: a 450 -> 50 left for b (quoted 100)
    rules = {**BASE, 'effective_capacity_factor': None}
    bids = [b('a', 2.5, 450), b('b', 2.51, 100)]
    assert mw(allocate(bids, rules), 'b') == 50
    assert mw(allocate(bids, {**rules, 'min_award_inclusive': False}), 'b') == 0           # "greater than 50 MW" reading
    assert mw(allocate([b('a', 2.5, 460), b('b', 2.51, 100)], rules), 'b') == 0             # 40 < 50


def test_partial_step_and_mandatory_acceptance():
    rules = {**BASE, 'effective_capacity_factor': None, 'tender_capacity_mw': 380}
    r = allocate([b('a', 2.5, 200), b('b', 2.51, 300)], rules)                              # 180 left -> 180 of 300 = 60% -> mandatory
    assert mw(r, 'b') == 180 and r['awards']['b']['acceptance'] == 'mandatory'
    r = allocate([b('a', 2.5, 200), b('b', 2.51, 300)], {**rules, 'partial_award_step_mw': 50})   # floor(180/50)*50 = 150
    assert mw(r, 'b') == 150
    r = allocate([b('a', 2.5, 200), b('b', 2.51, 300)], {**rules, 'partial_awards_allowed': False})
    assert mw(r, 'b') == 0 and r['awards']['b']['status'] == 'no_partial'


def test_h1_elimination_and_exceptions():
    rules = {**BASE, 'eliminate_highest_before_auction': True, 'elimination_skip_if_tied': True, 'elimination_requires_capacity_cover': True,
             'elimination_min_remaining_bidders': 3}
    bids = [b('a', 2.50, 300, fr=2.60), b('b', 2.51, 300, fr=2.61), b('c', 2.52, 300, fr=2.62), b('h', 2.49, 200, fr=2.70)]   # S_T 1100, 0.8*S_T=880 > 500
    r = allocate(bids, rules)
    assert r['eliminated'] == 'h' and r['awards']['h']['status'] == 'eliminated'             # 0.8*(1100-200)=720 > 500 and 3 remain
    r = allocate(bids, {**rules, 'elimination_min_remaining_bidders': 4})
    assert r['eliminated'] is None and any('fewer than 4' in t['detail'] for t in r['trace'])
    tied = [b('a', 2.50, 300, fr=2.60), b('b', 2.51, 300, fr=2.70), b('c', 2.52, 300, fr=2.62), b('h', 2.49, 200, fr=2.70)]
    assert allocate(tied, rules)['eliminated'] is None
    small = [b('a', 2.50, 250, fr=2.60), b('b', 2.51, 250, fr=2.61), b('c', 2.52, 50, fr=2.62), b('h', 2.49, 100, fr=2.70)]   # 0.8*650=520>500; after: 0.8*550=440<=500
    assert allocate(small, rules)['eliminated'] is None


def test_ceiling_excludes_and_our_bid_validation():
    r = allocate([b('a', 3.2, 100), b('b', 3.0, 100)], {**BASE, 'tariff_ceiling': 3.1})
    assert r['awards'].get('a') is None or r['awards']['a']['status'] != 'full'
    assert any('above the ceiling' in t['detail'] for t in r['trace'])
    probs = validate_our_bid(b('o', 2.5, 45, ours=True), BASE)
    assert {p['code'] for p in probs} == {'BELOW_MIN_BID', 'NOT_A_MULTIPLE'}


def test_no_bids_and_single_bid():
    assert allocate([], BASE)['S_T'] == '0'
    r = allocate([b('a', 2.5, 100)], BASE)                                                   # S_E = 80 -> partial 80 (>= 50% -> mandatory)
    assert mw(r, 'a') == 80 and r['awards']['a']['acceptance'] == 'mandatory'


def _pt(t, k, irr, n=10, dscr=1.3):
    return {'tariff': t, 'k_low': k, 'k_high': k, 'n': n, 'full_low': k, 'full_high': k, 'expected_mw_low': 0, 'expected_mw_high': 0,
            'statement': f'Received an allocation in {k} of {n} comparable historical auctions under the stated replay assumptions.',
            'financial_status': 'ok', 'equity_irr': irr, 'min_dscr': dscr, 'meets_financial_targets': irr >= 0.12, 'partial_awards': []}


def test_recommendation_outcomes():
    params = {'targets': {'target_equity_irr': 0.12, 'competitiveness_threshold': 0.5, 'min_comparables': 5}}
    pts = [_pt(2.50, 9, 0.115), _pt(2.52, 8, 0.121), _pt(2.54, 6, 0.124), _pt(2.56, 4, 0.127)]
    r = recommend(pts, params, 200)
    assert r['outcome'] == 'BID_RANGE' and (r['range_low'], r['range_high']) == (2.52, 2.54) and r['walk_away_tariff'] == 2.52
    hi = {'targets': {**params['targets'], 'target_equity_irr': 0.126}}
    for p in pts: p['meets_financial_targets'] = p['equity_irr'] >= 0.126
    r = recommend(pts, hi, 200)
    assert r['outcome'] == 'NO_BID' and r['walk_away_tariff'] == 2.56 and any(c['lever'] == 'target_equity_irr' for c in r['what_would_need_to_change'])
    few = [dict(p, n=3, k_low=2, k_high=2) for p in pts]
    assert recommend(few, params, 200)['outcome'] == 'INSUFFICIENT_EVIDENCE'
    assert recommend(pts, {**params, 'blockers': [{'code': 'X', 'message': 'confirm rules'}]}, 200)['outcome'] == 'BLOCKED'
    assert 'probab' not in r['explanation'].lower()
