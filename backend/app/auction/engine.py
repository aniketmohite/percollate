"""Deterministic, configurable reverse-auction allocation with a step-by-step execution trace.

Rules come from an AuctionRuleConfig (derived from the tender + the user's decisions); nothing here is tender-specific.
Arithmetic uses Decimal. Ties that the rules break by information the data does not contain (e.g. bid time stamps) are not
guessed: the outcome for the bid of interest is returned as a range (best case / worst case) and flagged conditional, unless
the caller explicitly chooses a tie policy.
"""
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_UP

D = Decimal


@dataclass
class Bid:
    id: str
    final_tariff: Decimal
    capacity_mw: Decimal
    first_round_tariff: Decimal | None = None
    timestamp: float | None = None            # time of the last bid (smaller = earlier)
    ours: bool = False
    label: str | None = None


class RuleError(ValueError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message); self.code = code; self.message = message; self.details = details or {}


def _q(decimals: int) -> Decimal:
    return D(1).scaleb(-int(decimals))


def quantize_tariff(t: Decimal, rules: dict) -> Decimal:
    mode = ROUND_DOWN if rules.get('tariff_precision_mode', 'truncate') == 'truncate' else ROUND_HALF_UP
    return D(t).quantize(_q(rules.get('tariff_decimals', 2)), mode)


def band_bound(l1: Decimal, rules: dict) -> Decimal | None:
    pct = rules.get('price_band_pct')
    if pct is None: return None
    exact = l1 * (1 + D(str(pct)))
    r = rules.get('price_band_rounding') or 'none'
    if r == 'none': return exact
    return exact.quantize(_q(rules.get('tariff_decimals', 2)), ROUND_DOWN if r == 'truncate' else ROUND_HALF_UP)


def validate_our_bid(b: Bid, rules: dict) -> list[dict]:
    problems = []
    lo, hi, step = rules.get('min_bid_mw'), rules.get('max_bid_mw'), rules.get('capacity_step_mw')
    if lo is not None and b.capacity_mw < D(str(lo)): problems.append({'code': 'BELOW_MIN_BID', 'message': f'{b.capacity_mw} MW is below the minimum bid of {lo:g} MW.'})
    if hi is not None and b.capacity_mw > D(str(hi)): problems.append({'code': 'ABOVE_MAX_BID', 'message': f'{b.capacity_mw} MW is above the maximum bid of {hi:g} MW.'})
    if step and (b.capacity_mw / D(str(step))) % 1 != 0: problems.append({'code': 'NOT_A_MULTIPLE', 'message': f'{b.capacity_mw} MW is not a multiple of {step:g} MW.'})
    if b.final_tariff <= 0: problems.append({'code': 'INVALID_TARIFF', 'message': 'The tariff must be positive.'})
    ceil = rules.get('tariff_ceiling')
    if ceil is not None and b.final_tariff > D(str(ceil)): problems.append({'code': 'ABOVE_CEILING', 'message': f'{b.final_tariff} exceeds the ceiling {ceil:g}.'})
    return problems


TIE_KEYS = ('earlier_last_bid_time', 'lower_first_round_tariff', 'larger_capacity', 'lots')


def _order(bids: list[Bid], rules: dict, ours_position: str) -> tuple[list[Bid], list[dict]]:
    """Ascending final tariff. Within a tie, apply the tie-break keys while the data supports them; if a key needs data that is
    missing for the tied bids, the remaining order is undetermined and `ours_position` (first|last) places our bid."""
    groups: dict[Decimal, list[Bid]] = {}
    for b in bids: groups.setdefault(b.final_tariff, []).append(b)
    out, notes = [], []
    for t in sorted(groups):
        g = groups[t]
        if len(g) == 1: out += g; continue
        keys = list(rules.get('tie_break') or [])
        decided, used = False, []
        for k in keys:
            if k == 'earlier_last_bid_time':
                if all(b.timestamp is not None for b in g):
                    g.sort(key=lambda b: b.timestamp); decided = len({b.timestamp for b in g}) == len(g); used.append(k)
                    if decided: break
                    continue
                notes.append({'tariff': str(t), 'bids': len(g), 'undetermined_by': k, 'reason': 'time stamps are not available'}); break
            if k == 'lower_first_round_tariff' and all(b.first_round_tariff is not None for b in g):
                g.sort(key=lambda b: (b.timestamp if b.timestamp is not None else 0, b.first_round_tariff)); used.append(k)
                decided = len({(b.timestamp, b.first_round_tariff) for b in g}) == len(g)
                if decided: break
                continue
            if k == 'larger_capacity':
                g.sort(key=lambda b: -b.capacity_mw); used.append(k); decided = len({b.capacity_mw for b in g}) == len(g)
                if decided: break
                continue
            if k == 'lots':
                notes.append({'tariff': str(t), 'bids': len(g), 'undetermined_by': 'lots', 'reason': 'a draw of lots is random'}); break
            notes.append({'tariff': str(t), 'bids': len(g), 'undetermined_by': k, 'reason': 'data for this tie-break is not available'}); break
        if not decided and any(b.ours for b in g):
            others = [b for b in g if not b.ours]; ours = [b for b in g if b.ours]
            g = ours + others if ours_position == 'first' else others + ours
        elif not decided and not keys:
            notes.append({'tariff': str(t), 'bids': len(g), 'undetermined_by': None, 'reason': 'the rules state no tie-break'})
            if any(b.ours for b in g):
                others = [b for b in g if not b.ours]; ours = [b for b in g if b.ours]
                g = ours + others if ours_position == 'first' else others + ours
        out += g
    return out, notes


def allocate(bids: list[Bid], rules: dict, ours_position: str = 'last') -> dict:
    trace = []
    log = lambda step, detail, **kv: trace.append({'step': step, 'detail': detail, **{k: (str(v) if isinstance(v, Decimal) else v) for k, v in kv.items()}})
    cap = D(str(rules['tender_capacity_mw']))
    qualified = []
    ceil = rules.get('tariff_ceiling')
    for b in bids:
        if b.capacity_mw <= 0 or b.final_tariff <= 0:
            log('exclude', f'{b.label or b.id}: non-positive capacity or tariff', bid=b.id); continue
        if ceil is not None and b.final_tariff > D(str(ceil)):
            log('exclude', f'{b.label or b.id}: tariff {b.final_tariff} above the ceiling {ceil}', bid=b.id); continue
        qualified.append(b)
    if not qualified:
        return {'awards': {}, 'trace': trace, 'S_T': '0', 'S_E': '0', 'L1': None, 'band_bound': None, 'eliminated': None, 'order_notes': [], 'unallocated_mw': str(cap)}
    S_T = sum((b.capacity_mw for b in qualified), D(0))
    factor = rules.get('effective_capacity_factor')
    S_E = min(D(str(factor)) * S_T, cap) if factor is not None else min(cap, S_T)
    log('eligible_capacity', f'S_T = {S_T} MW from {len(qualified)} qualified bids; S_E = min({factor if factor is not None else 1} × S_T, {cap}) = {S_E} MW',
        S_T=S_T, S_E=S_E)
    eliminated = None
    if rules.get('eliminate_highest_before_auction') and factor is not None and D(str(factor)) * S_T > cap:
        frt = lambda b: b.first_round_tariff if b.first_round_tariff is not None else b.final_tariff
        hi = max(frt(b) for b in qualified); top = [b for b in qualified if frt(b) == hi]
        reason = None
        if len(top) > 1 and rules.get('elimination_skip_if_tied'): reason = f'{len(top)} bidders share the highest first-round tariff {hi}'
        elif len(top) > 1: reason = 'the highest first-round tariff is tied and the rules do not say which bidder to eliminate'
        elif rules.get('elimination_requires_capacity_cover') and not D(str(factor)) * (S_T - top[0].capacity_mw) > cap:
            reason = f'after elimination {factor} × {S_T - top[0].capacity_mw} MW would not exceed the tendered {cap} MW'
        elif rules.get('elimination_min_remaining_bidders') and len(qualified) - 1 < int(rules['elimination_min_remaining_bidders']):
            reason = f'fewer than {rules["elimination_min_remaining_bidders"]} bidders would remain'
        if reason: log('elimination', f'No elimination: {reason}.')
        else:
            eliminated = top[0]; qualified = [b for b in qualified if b is not eliminated]
            log('elimination', f'{eliminated.label or eliminated.id} eliminated before the e-RA (highest first-round tariff {hi})', bid=eliminated.id)
    l1 = min(b.final_tariff for b in qualified)
    bound = band_bound(l1, rules)
    log('l1_and_range', f'L1 = {l1}; successful-bidder range up to {bound if bound is not None else "no limit"}' +
        (f' (L1 × (1 + {rules["price_band_pct"]}), rounding: {rules.get("price_band_rounding") or "none"})' if bound is not None else ''), L1=l1, bound=bound)
    in_range = [b for b in qualified if bound is None or b.final_tariff <= bound]
    for b in qualified:
        if b not in in_range: log('outside_range', f'{b.label or b.id} at {b.final_tariff} is above the range', bid=b.id)
    ordered, notes = _order(in_range, rules, ours_position)
    remaining = S_E
    step = rules.get('partial_award_step_mw')
    min_award = rules.get('min_award_mw'); incl = rules.get('min_award_inclusive', True)
    mand = rules.get('partial_mandatory_acceptance_pct')
    awards = {}; closed = False
    for b in ordered:
        if closed:
            awards[b.id] = {'mw': '0', 'status': 'not_reached'}; continue
        if remaining >= b.capacity_mw:
            awards[b.id] = {'mw': str(b.capacity_mw), 'status': 'full'}; remaining -= b.capacity_mw
            log('award', f'{b.label or b.id}: full {b.capacity_mw} MW at {b.final_tariff}; {remaining} MW left', bid=b.id, mw=b.capacity_mw); continue
        if not rules.get('partial_awards_allowed', True):
            awards[b.id] = {'mw': '0', 'status': 'no_partial'}; closed = True
            log('close', f'{b.label or b.id}: only {remaining} MW left and partial awards are not modelled; allocation closes', bid=b.id); continue
        a = remaining
        if step: a = (remaining / D(str(step))).to_integral_value(ROUND_FLOOR) * D(str(step))
        below_min = min_award is not None and (a < D(str(min_award)) if incl in (True, None) else a <= D(str(min_award)))
        if a <= 0 or below_min:
            awards[b.id] = {'mw': '0', 'status': 'below_minimum'}; closed = True
            log('close', f'{b.label or b.id}: balance {a} MW is {"below" if incl in (True, None) else "not above"} the minimum award {min_award} MW; allocation closes',
                bid=b.id); continue
        share = a / b.capacity_mw
        acc = 'mandatory' if mand is not None and share >= D(str(mand)) else 'optional' if mand is not None else 'unspecified'
        awards[b.id] = {'mw': str(a), 'status': 'partial', 'share': str(share.quantize(D('0.0001'))), 'acceptance': acc}
        remaining -= a; closed = True
        log('award', f'{b.label or b.id}: partial {a} of {b.capacity_mw} MW ({share:.0%}); acceptance {acc}' +
            (' (may be refused; refused capacity is not re-allocated in this simulation)' if acc == 'optional' else ''), bid=b.id, mw=a)
    for b in qualified:
        awards.setdefault(b.id, {'mw': '0', 'status': 'outside_range'})
    if eliminated is not None: awards[eliminated.id] = {'mw': '0', 'status': 'eliminated'}
    log('result', f'{S_E - remaining} MW awarded of S_E {S_E} MW; {remaining} MW unallocated', awarded=S_E - remaining, unallocated=remaining)
    return {'awards': awards, 'trace': trace, 'S_T': str(S_T), 'S_E': str(S_E), 'L1': str(l1), 'band_bound': str(bound) if bound is not None else None,
            'eliminated': eliminated.id if eliminated else None, 'order_notes': notes, 'unallocated_mw': str(remaining)}


def our_outcome(bids: list[Bid], rules: dict, tie_policy: str = 'conditional') -> dict:
    """Allocate with our bid placed last and first inside undetermined ties. tie_policy: conditional | lose | win."""
    worst = allocate(bids, rules, 'last')
    best = allocate(bids, rules, 'first') if tie_policy != 'lose' else worst
    if tie_policy == 'win': worst = best
    ours = next(b for b in bids if b.ours)
    w = D(worst['awards'].get(ours.id, {}).get('mw', '0')); bst = D(best['awards'].get(ours.id, {}).get('mw', '0'))
    conditional = w != bst
    kind = lambda mw: 'won_full' if mw >= ours.capacity_mw else 'won_partial' if mw > 0 else 'lost'
    res = {'mw_low': str(w), 'mw_high': str(bst), 'conditional': conditional, 'outcome': 'conditional' if conditional else kind(w),
           'outcome_low': kind(w), 'outcome_high': kind(bst), 'detail_low': worst['awards'].get(ours.id), 'detail_high': best['awards'].get(ours.id),
           'trace': worst['trace'] if not conditional else {'worst_case': worst['trace'], 'best_case': best['trace']},
           'S_T': worst['S_T'], 'S_E': worst['S_E'], 'L1': worst['L1'], 'band_bound': worst['band_bound'], 'eliminated': worst['eliminated'],
           'order_notes': worst['order_notes'] + [n for n in best['order_notes'] if n not in worst['order_notes']]}
    if conditional: res['conditional_reason'] = 'Our bid ties with other bids and the tie-break needs information that is not available ' \
                                                '(see order_notes); the award depends on it.'
    return res
