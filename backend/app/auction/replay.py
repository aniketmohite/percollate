"""Historical replay: insert a hypothetical bid into each comparable historical bid stack and allocate under the CURRENT tender's
rules (engine.allocate). Results are reported as "k of n comparable auctions" with the assumptions; never as probabilities.
"""
from decimal import Decimal

from app.auction.engine import Bid, allocate, our_outcome, quantize_tariff, validate_our_bid

D = Decimal
STATEMENT = 'Received an allocation in {k} of {n} comparable historical auctions under the stated replay assumptions.'


def _d(x):
    return D(str(x)) if x is not None else None


def stack_bids(stack: list[dict]) -> list[Bid]:
    out = []
    for i, b in enumerate(stack):
        ft = (b.get('final_tariff') or {}).get('value'); q = (b.get('quoted_capacity_mw') or {}).get('value')
        if ft is None or q is None: continue
        fr = (b.get('first_round_tariff') or {}).get('value')
        out.append(Bid(id=f'h{i}', final_tariff=_d(round(ft, 6)), capacity_mw=_d(q), first_round_tariff=_d(round(fr, 6)) if fr is not None else None,
                       label=(b.get('bidder') or {}).get('display') or (b.get('bidder') or {}).get('original')))
    return out


def rules_for(auction_capacity: float, rules: dict, capacity_mode: str, current_capacity: float | None) -> dict:
    r = dict(rules)
    r['tender_capacity_mw'] = auction_capacity if capacity_mode == 'historical' else (current_capacity or auction_capacity)
    return r


def replay_point(stacks: dict, capacities: dict, rules: dict, tariff: float, capacity_mw: float, capacity_mode: str = 'historical',
                 tie_policy: str = 'conditional', keep_trace: bool = False) -> dict:
    t = quantize_tariff(D(str(tariff)), rules)
    ours = Bid(id='ours', final_tariff=t, capacity_mw=D(str(capacity_mw)), first_round_tariff=t, ours=True, label='Our bid')
    problems = validate_our_bid(ours, rules)
    if problems: return {'tariff': str(t), 'capacity_mw': capacity_mw, 'invalid': problems}
    per, k_low, k_high, full_low, full_high, mw_low, mw_high = [], 0, 0, 0, 0, D(0), D(0)
    for aid, stack in stacks.items():
        bids = stack_bids(stack) + [ours]
        r = rules_for(capacities[aid], rules, capacity_mode, rules.get('tender_capacity_mw'))
        o = our_outcome(bids, r, tie_policy)
        lo, hi = D(o['mw_low']), D(o['mw_high'])
        k_low += lo > 0; k_high += hi > 0; full_low += lo >= ours.capacity_mw; full_high += hi >= ours.capacity_mw; mw_low += lo; mw_high += hi
        row = {'auction_id': aid, 'mw_low': float(lo), 'mw_high': float(hi), 'outcome': o['outcome'], 'conditional': o['conditional'],
               'acceptance_low': (o['detail_low'] or {}).get('acceptance'), 'acceptance_high': (o['detail_high'] or {}).get('acceptance'),
               'S_E': float(D(o['S_E'])), 'L1': o['L1'], 'band_bound': o['band_bound'], 'eliminated': o['eliminated'],
               'tie_notes': o['order_notes'][:3]}
        if keep_trace: row['trace'] = o['trace']
        per.append(row)
    n = len(per)
    dist = {}
    for p_ in per:
        key = f"{p_['mw_low']:g}" if p_['mw_low'] == p_['mw_high'] else f"{p_['mw_low']:g}-{p_['mw_high']:g}"
        dist[key] = dist.get(key, 0) + 1
    partial_low = sum(1 for p_ in per if 0 < p_['mw_low'] < capacity_mw); partial_high = sum(1 for p_ in per if 0 < p_['mw_high'] < capacity_mw)
    none_low = sum(1 for p_ in per if p_['mw_high'] == 0); none_high = sum(1 for p_ in per if p_['mw_low'] == 0)
    k_text = f'{k_low}' if k_low == k_high else f'{k_low} to {k_high}'
    return {'tariff': float(t), 'capacity_mw': capacity_mw, 'n': n, 'k_low': k_low, 'k_high': k_high, 'full_low': full_low, 'full_high': full_high,
            'expected_mw_low': float(mw_low / n) if n else 0.0, 'expected_mw_high': float(mw_high / n) if n else 0.0,
            'partial_low': partial_low, 'partial_high': partial_high, 'none_low': none_low, 'none_high': none_high, 'allocated_mw_distribution': dist,
            'statement': STATEMENT.format(k=k_text, n=n), 'conditional_auctions': sum(1 for p in per if p['conditional']),
            'optional_partial_auctions': sum(1 for p in per if 'optional' in (p['acceptance_low'], p['acceptance_high'])), 'per_auction': per}


def historical_rule_differences(stacks: dict, capacities: dict, rules: dict) -> dict:
    """Allocate each historical stack (without our bid) under the current rules and compare with the recorded awards."""
    diffs = []
    for aid, stack in stacks.items():
        bids = stack_bids(stack)
        if not bids: continue
        res = allocate(bids, rules_for(capacities[aid], rules, 'historical', None), 'last')
        recorded = {f'h{i}': ((b.get('capacity_awarded_mw') or {}).get('value') or 0) for i, b in enumerate(stack)}
        changed = [bid.id for bid in bids if abs(float(D(res['awards'].get(bid.id, {}).get('mw', '0'))) - recorded.get(bid.id, 0)) > 1e-6]
        rec_total = sum(recorded.values()); new_total = float(D(res['S_E']) - D(res['unallocated_mw']))
        if changed:
            diffs.append({'auction_id': aid, 'bids_with_different_award': len(changed), 'recorded_awarded_mw': rec_total, 'current_rules_awarded_mw': new_total,
                          'band_bound': res['band_bound'], 'S_E': res['S_E']})
    return {'auctions_with_differences': len(diffs), 'n': len(stacks), 'details': diffs[:50],
            'statement': f'Under the current tender rules, {len(diffs)} of {len(stacks)} comparable auctions would have produced different awards than recorded; '
                         'bidders then behaved under their own rules.'}


def disclosure(dataset: dict, sel: dict, rules: dict, decisions_used: dict, tie_policy: str, rule_diff: dict, capacity_mode: str) -> dict:
    return {'statement_template': STATEMENT, 'source_synthetic': bool(dataset.get('synthetic_declared')), 'n_comparable': sel['n'],
            'comparability_criteria': sel['criteria'], 'historical_rule_differences': [rule_diff['statement']],
            'cni_examples_present': sel['cni_examples_present'], 'like_for_like': sel.get('like_for_like', True),
            'competitor_assumption': 'Historical final tariffs held fixed; no e-RA response to our bid is modelled.',
            'tie_assumption': {'conditional': 'Historical data has no bid time stamps: where our bid ties at the margin, the outcome is shown as a range (best/worst case).',
                               'lose': 'Ties at the margin are assumed lost (conservative).', 'win': 'Ties at the margin are assumed won (optimistic).'}[tie_policy],
            'partial_allocation_assumption': (f'Partial awards in steps of {rules.get("partial_award_step_mw"):g} MW, minimum {rules.get("min_award_mw")} MW'
                                              if rules.get('partial_awards_allowed', True) and rules.get('partial_award_step_mw') else 'No partial awards modelled'
                                              if not rules.get('partial_awards_allowed', True) else 'Partial awards of any size') +
                                             '; a competitor offered a refusable partial award is assumed to accept it.',
            'timing_limitations': 'Only final tariffs are recorded: e-RA rounds, bid timing and bidder behaviour under different rules are not modelled.',
            'capacity_mode': 'each historical auction\'s own capacity' if capacity_mode == 'historical' else 'the current tender\'s capacity applied to every historical stack',
            'interpretations_used': decisions_used}
