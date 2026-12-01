"""Builds the deterministic auction rule configuration from verified tender requirements and the user's recorded decisions.

A requirement feeds a rule only when it is explicit (quote-verified), or the user confirmed it (suggested/conflicting items).
A rule field that depends on an unconfirmed interpretation is listed in `unresolved`; one that the tender does not state is in
`missing`. The agent cannot record decisions; only the decision endpoint (an authenticated user action) can.
"""
from app.contracts.models import AuctionRuleConfig

FIELD_MAP = {   # rule field -> (requirement id, transform)
    'tender_capacity_mw': ('tender_capacity_mw', float), 'effective_capacity_factor': ('effective_capacity_factor', float),
    'min_bid_mw': ('min_bid_mw', float), 'max_bid_mw': ('max_bid_mw', float), 'capacity_step_mw': ('capacity_step_mw', float),
    'tariff_ceiling': ('tariff_ceiling', float), 'tariff_decimals': ('tariff_decimals', int), 'tariff_precision_mode': ('tariff_precision_mode', str),
    'price_band_pct': ('price_band_pct', lambda v: float(v) / 100), 'min_award_mw': ('min_award_mw', float),
    'partial_mandatory_acceptance_pct': ('partial_mandatory_acceptance_pct', lambda v: float(v) / 100),
    'eliminate_highest_before_auction': ('eliminate_highest_before_auction', bool), 'elimination_skip_if_tied': ('elimination_skip_if_tied', bool),
    'elimination_requires_capacity_cover': ('elimination_capacity_cover', bool), 'elimination_min_remaining_bidders': ('elimination_min_remaining_bidders', int),
    'tie_break': ('tie_break', list),
}
OPTIONAL_FALSE = {'eliminate_highest_before_auction', 'elimination_skip_if_tied', 'elimination_requires_capacity_cover'}   # not stated -> rule absent
TIE_NAMES = {'time_stamp': 'earlier_last_bid_time', 'financial_bid': 'lower_first_round_tariff', 'capacity': 'larger_capacity', 'lots': 'lots'}


def current(decisions: dict, fingerprint: str | None) -> dict:
    """Only decisions recorded against the current document versions (main tender + amendments) count. A decision taken on an
    earlier version is kept for reference but must be confirmed again."""
    return {k: v for k, v in (decisions or {}).items() if v.get('version') == fingerprint}


def effective_value(req: dict, decisions: dict):
    """(value, state) where state in usable|unresolved|missing|rejected. Decisions: {'requirement:<id>': {'option_id'}, '<id>': {'status'}}."""
    if req is None or req['kind'] == 'missing': return None, 'missing'
    d = decisions.get(f'requirement:{req["id"]}') or {}
    conf = decisions.get(req['id']) or {}
    if conf.get('status') == 'rejected': return None, 'rejected'
    if req['kind'] in ('conflicting',) or req.get('interpretation_status') == 'required':
        opt = d.get('option_id')
        if not opt: return req['value'].get('value'), 'unresolved'
        if opt.startswith('value:'):
            raw = opt[6:]
            try: return float(raw), 'usable'
            except ValueError: return raw, 'usable'
        return req['value'].get('value'), 'usable'          # e.g. inclusive/exclusive or figures/words keep the value
    if req['kind'] == 'suggested' and conf.get('status') != 'confirmed':
        return req['value'].get('value'), 'unresolved'
    return req['value'].get('value'), 'usable'


def build(reqs: list[dict], interps: list[dict], decisions: dict) -> dict:
    by = {r['id']: r for r in reqs}
    cfg, sources, unresolved, missing, notes = {}, {}, [], [], []
    for field, (rid, tf) in FIELD_MAP.items():
        v, state = effective_value(by.get(rid), decisions)
        sources[field] = [rid]
        if state == 'missing' or state == 'rejected':
            if field in OPTIONAL_FALSE: cfg[field] = False
            elif field not in ('tariff_decimals', 'tariff_precision_mode', 'tie_break', 'elimination_min_remaining_bidders'): missing.append(field)
            continue
        if state == 'unresolved': unresolved.append(field); continue
        try:
            val = tf(v)
        except (TypeError, ValueError):
            unresolved.append(field); continue
        if field == 'tie_break': val = [TIE_NAMES.get(x, x) for x in val]
        cfg[field] = val
    # decisions on rule interpretations
    ids = {i['id'] for i in interps}
    dec = lambda k: (decisions.get(k) or {}).get('option_id')
    if 'price_band_rounding' in ids:
        o = dec('price_band_rounding'); sources['price_band_rounding'] = ['interpretation:price_band_rounding']
        if o: cfg['price_band_rounding'] = {'truncate': 'truncate', 'round_half_up': 'round', 'exact': 'none'}[o]
        else: unresolved.append('price_band_rounding')
    elif cfg.get('price_band_pct') is not None:
        cfg['price_band_rounding'] = 'none'; notes.append('No rounding of the range bound is stated; the exact bound is used.')
    if 'partial_award_granularity' in ids:
        o = dec('partial_award_granularity'); sources['partial_award_step_mw'] = ['interpretation:partial_award_granularity']
        if o == 'capacity_step':
            if cfg.get('capacity_step_mw'): cfg['partial_award_step_mw'] = cfg['capacity_step_mw']
            else: unresolved.append('partial_award_step_mw')
        elif o == 'whole_mw': cfg['partial_award_step_mw'] = 1.0
        elif o == 'no_partial': cfg['partial_awards_allowed'] = False
        else: unresolved.append('partial_award_step_mw')
    mreq = by.get('min_award_mw')
    if mreq and mreq['kind'] != 'missing':
        incl = {x.get('inclusive_of_threshold') for x in [mreq.get('detail') or {}]}
        o = dec('requirement:min_award_mw')
        if o in ('inclusive', 'exclusive'): cfg['min_award_inclusive'] = o == 'inclusive'
        elif (mreq.get('conflict_detail') or {}).get('type') == 'threshold_inclusivity':
            if 'min_award_mw' not in unresolved: unresolved.append('min_award_mw')
        else: cfg['min_award_inclusive'] = (mreq.get('detail') or {}).get('inclusive_of_threshold', True)
    # material rules the tender does not state: the user's explicit choice replaces "missing"; without it they block
    assumptions = []
    for i in interps:
        if not i['id'].startswith('rule_absent:'): continue
        field = i['rule_field']; o = dec(i['id']); sources[field] = [i['id']]
        if field in missing: missing.remove(field)
        if not o: unresolved.append(field); continue
        label = next((x['text'] for x in i['options'] if x['option_id'] == o), o)
        assumptions.append({'field': field, 'choice': o, 'text': label})
        if field == 'min_award_mw' and o == 'use_min_bid': cfg['min_award_mw'] = cfg.get('min_bid_mw'); cfg['min_award_inclusive'] = True
        elif field == 'partial_mandatory_acceptance_pct': cfg[field] = 0.0 if o == 'all_mandatory' else None
        elif field == 'tie_break': cfg['tie_break'] = []
        elif field == 'tariff_decimals': cfg.update(tariff_decimals=2, tariff_precision_mode='truncate')
        else: cfg[field] = None
    if any(i['id'] == 'unsupported_mechanism' for i in interps):
        sources['auction_mechanism'] = ['interpretation:unsupported_mechanism']
        if dec('unsupported_mechanism') == 'simulate_without': assumptions.append({'field': 'auction_mechanism', 'choice': 'simulate_without',
                                                                                    'text': 'A mechanism described in the tender is not modelled'})
        else: unresolved.append('auction_mechanism')
    cfg.update(sources=sources, unresolved=sorted(set(unresolved)), missing=sorted(set(missing)))
    out = AuctionRuleConfig.model_validate(cfg).model_dump()
    out['notes'] = notes
    out['assumptions'] = assumptions
    out['conditional_labels'] = [a['text'] for a in assumptions if a['field'] in ('auction_mechanism', 'tie_break')]
    out['simulation_ready'] = not out['unresolved'] and out.get('tender_capacity_mw') is not None
    out['blocking_for_simulation'] = [f for f in out['unresolved'] if f in SIMULATION_CRITICAL]
    return out


SIMULATION_CRITICAL = {'auction_mechanism', 'tariff_ceiling', 'tie_break', 'tender_capacity_mw', 'effective_capacity_factor', 'price_band_pct', 'price_band_rounding', 'min_award_mw',
                       'partial_award_step_mw', 'partial_mandatory_acceptance_pct', 'tariff_decimals', 'tariff_precision_mode',
                       'eliminate_highest_before_auction', 'capacity_step_mw', 'min_bid_mw', 'max_bid_mw'}
