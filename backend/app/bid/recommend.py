"""Deterministic recommendation over a simulated frontier. Outcomes: BID_RANGE | NO_BID | INSUFFICIENT_EVIDENCE | BLOCKED.

- walk-away tariff: the lowest grid tariff (at the tender's precision) at which the financial targets are met at full capacity,
  with every higher tariff also meeting them (recalculated by LibreOffice, not interpolated);
- competitive ceiling: the highest tariff at which the bid received an allocation in at least the user's threshold share of
  comparable auctions (k_low / n, the conservative end when ties are conditional);
- BID_RANGE when walk-away <= competitive ceiling; NO_BID otherwise, with what would need to change.
Never a probability: competitiveness is "k of n comparable historical auctions".
"""
from app.contracts.models import Recommendation


def _pct(x):
    return None if x is None else f'{x * 100:.2f}%'


STATEMENT = 'Received an allocation in {k} of {n} comparable historical auctions under the stated replay assumptions.'


def apply_policy(points: list[dict], policy: dict, capacity: float) -> list[dict]:
    """Re-count competitiveness and financial acceptability under the user's allocation-acceptance policy (deterministic).
    allocation_counts_as: any | full | min_share (with min_allocation_share); optional_partial_policy: accept | refuse_if_below_target
    (a refusable partial award that misses the targets counts as no allocation); partial_feasibility_required: a tariff is financially
    acceptable only if every MANDATORY partial award at that tariff also meets the targets."""
    how = policy.get('allocation_counts_as', 'any'); share = float(policy.get('min_allocation_share') or 0.5)
    refuse = policy.get('optional_partial_policy', 'accept') == 'refuse_if_below_target'
    need_partial = bool(policy.get('partial_feasibility_required'))
    if how == 'any' and not refuse and not need_partial: return points
    out = []
    for p in points:
        if p.get('invalid') or 'per_auction' not in p: out.append(p); continue
        meets_mw = {pa['mw']: pa.get('meets_financial_targets') for pa in p.get('partial_awards', [])}
        def counts(mw, acc):
            if mw <= 0: return False
            if how == 'full' and mw < capacity - 1e-9: return False
            if how == 'min_share' and mw < share * capacity - 1e-9: return False
            if refuse and mw < capacity - 1e-9 and acc == 'optional' and meets_mw.get(mw) is False: return False
            return True
        lo = sum(1 for a in p['per_auction'] if counts(a['mw_low'], a.get('acceptance_low')))
        hi = sum(1 for a in p['per_auction'] if counts(a['mw_high'], a.get('acceptance_high') or a.get('acceptance_low')))
        q = dict(p, k_any_low=p['k_low'], k_any_high=p['k_high'], k_low=min(lo, hi), k_high=max(lo, hi))
        q['statement'] = STATEMENT.format(k=f'{q["k_low"]}' if q['k_low'] == q['k_high'] else f'{q["k_low"]} to {q["k_high"]}', n=p['n']) + \
            f' (counted under your policy: {_policy_text(policy)})'
        if need_partial and q.get('meets_financial_targets'):
            bad = [pa for pa in p.get('partial_awards', []) if 'mandatory' in (pa.get('acceptance') or []) and pa.get('meets_financial_targets') is not True]
            if bad: q['meets_financial_targets'] = False; q['partial_feasibility_failed'] = [pa['mw'] for pa in bad]
        out.append(q)
    return out


def _policy_text(policy):
    how = policy.get('allocation_counts_as', 'any')
    t = {'any': 'any allocation', 'full': 'full allocation only', 'min_share': f'allocation of at least {float(policy.get("min_allocation_share") or 0.5):.0%} of the bid'}[how]
    if policy.get('optional_partial_policy') == 'refuse_if_below_target': t += '; refusable partial awards that miss the targets are refused'
    if policy.get('partial_feasibility_required'): t += '; mandatory partial awards must meet the targets'
    return t


def recommend(points: list[dict], params: dict, capacity: float) -> dict:
    policy = params.get('policy') or {}
    points = apply_policy(points, policy, capacity)
    for p_ in points:                                             # every point carries its "k of n" statement
        if not p_.get('invalid') and not p_.get('statement') and 'k_low' in p_:
            p_['statement'] = STATEMENT.format(k=f"{p_['k_low']}" if p_['k_low'] == p_['k_high'] else f"{p_['k_low']} to {p_['k_high']}", n=p_['n'])
    targets = params['targets']; thr = float(targets.get('competitiveness_threshold', 0.5))
    min_n = int(targets.get('min_comparables', 5))
    pre = params.get('blockers') or []
    ev = {'capacity_mw': capacity, 'targets': targets, 'tie_policy': params.get('tie_policy'), 'capacity_mode': params.get('capacity_mode'),
          'market_shift_inr_kwh': params.get('market_shift') or 0.0, 'model_view': params.get('view'), 'corrections_applied': params.get('correction_ids', []),
          'disclosure': params.get('disclosure'), 'provenance': params.get('evidence'),
          'tender_compliance': (params.get('evidence') or {}).get('compliance'), 'data_quality_limitations': (params.get('evidence') or {}).get('data_quality'),
          'tender_interpretations': ((params.get('evidence') or {}).get('tender') or {}).get('decisions'),
          'model_verification': ((params.get('evidence') or {}).get('model') or {}).get('baseline'),
          'policy': policy, 'policy_note': 'Decision policies are your settings, not statistically validated probabilities.',
          'search_domain': {'tariffs': [points[0]['tariff'], points[-1]['tariff']] if points else None, 'step': (policy.get('tariff_grid') or {}).get('step')},
          'conditional_labels': (params.get('rules') or {}).get('conditional_labels') or []}
    ev['remaining_risks'] = _risks(params)
    valid = [p for p in points if not p.get('invalid')]
    if pre:
        return _out('BLOCKED', explanation='The simulation cannot produce a recommendation until these are resolved: ' + '; '.join(b['message'] for b in pre),
                    evidence={**ev, 'blockers': pre})
    if not valid:
        inv = next((p['invalid'] for p in points if p.get('invalid')), [])
        return _out('BLOCKED', explanation='The bid is not valid under the tender rules: ' + '; '.join(i['message'] for i in inv), evidence={**ev, 'blockers': inv})
    failed = [p for p in valid if p.get('financial_status') != 'ok' or p.get('equity_irr') is None]
    if len(failed) == len(valid):
        return _out('BLOCKED', explanation='The financial model could not be recalculated for the tariff grid (see errors).',
                    evidence={**ev, 'blockers': [{'code': 'ENGINE_FAILURE', 'message': failed[0].get('financial_error') or 'no equity IRR value'}]})
    n = valid[0]['n']
    ev.update(comparable_n=n, failed_financial_points=[p['tariff'] for p in failed])
    if n == 0 or n < min_n:
        return _out('INSUFFICIENT_EVIDENCE', explanation=f'Only {n} comparable auction(s) are available (minimum set: {min_n}); a competitive range cannot be supported.',
                    evidence={**ev, 'walk_away': _walk_away(valid)}, walk=_walk_away(valid).get('tariff'))
    wa = _walk_away(valid)
    comp = [p for p in valid if p['k_low'] / n >= thr - 1e-12]
    comp_high = max(comp, key=lambda p: p['tariff']) if comp else None
    comp_high_opt = max((p for p in valid if p['k_high'] / n >= thr - 1e-12), key=lambda p: p['tariff'], default=None)
    ev.update(walk_away=wa, competitive_ceiling=_pt(comp_high), competitive_ceiling_if_ties_won=_pt(comp_high_opt), threshold=thr)
    binding = [f'equity IRR ≥ {_pct(targets["target_equity_irr"])}'] + ([f'minimum DSCR ≥ {targets["min_dscr_covenant"]}'] if targets.get('min_dscr_covenant') else []) + \
              [f'allocation in ≥ {thr:.0%} of comparable auctions']
    if wa.get('tariff') is None:
        best = max((p for p in valid if p.get('equity_irr') is not None), key=lambda p: p['equity_irr'], default=None)
        return _out('NO_BID', explanation=f'No tariff in the simulated range ({valid[0]["tariff"]:.2f}–{valid[-1]["tariff"]:.2f} INR/kWh) meets the financial targets at {capacity:g} MW.',
                    evidence=ev, binding=binding,
                    change=[{'lever': 'target_equity_irr', 'description': f'The highest equity IRR in the range is {_pct(best and best["equity_irr"])} at {best and best["tariff"]:.2f}.',
                             'required': best and best['equity_irr']},
                            {'lever': 'tariff_grid', 'description': 'Extend the tariff grid upwards to find the walk-away tariff.'}])
    if comp_high is None:
        return _out('NO_BID', walk=wa['tariff'], explanation=f'At no simulated tariff did the bid receive an allocation in {thr:.0%} or more of the {n} comparable auctions.',
                    evidence=ev, binding=binding, change=[{'lever': 'competitiveness_threshold', 'description': 'Lower the competitiveness threshold or widen the comparable set.'}])
    partial_risks = [{'tariff': p['tariff'], 'mw': pa['mw'], 'auctions': pa.get('auctions', []), 'acceptance': pa.get('acceptance') or [], 'equity_irr': pa.get('equity_irr'), 'min_dscr': pa.get('min_dscr')}
                     for p in valid if wa['tariff'] - 1e-9 <= p['tariff'] <= comp_high['tariff'] + 1e-9
                     for pa in p.get('partial_awards', []) if pa.get('meets_financial_targets') is not True]
    ev['partial_award_risks'] = partial_risks
    if wa['tariff'] <= comp_high['tariff'] + 1e-9:
        lo, hi = wa['tariff'], comp_high['tariff']
        expl = (f'Bid between {lo:.2f} and {hi:.2f} INR/kWh at {capacity:g} MW. At {lo:.2f} the model returns equity IRR {_pct(wa["equity_irr"])}'
                + (f' and minimum DSCR {wa["min_dscr"]:.3f}' if wa.get('min_dscr') is not None else '') + f'; at {hi:.2f} the bid ' + comp_high['statement'][0].lower() + comp_high['statement'][1:])
        if partial_risks:
            mand = [r for r in partial_risks if 'mandatory' in r['acceptance']]
            expl += f' {len(partial_risks)} simulated partial award(s) in this range would miss the targets' + (f', {len(mand)} of them mandatory to accept.' if mand else '.')
        return _out('BID_RANGE', walk=lo, lo=lo, hi=hi, explanation=expl, evidence=ev, binding=binding)
    gap_irr = comp_high.get('equity_irr')
    change = [{'lever': 'target_equity_irr', 'description': f'At the competitive ceiling {comp_high["tariff"]:.2f} the model returns equity IRR {_pct(gap_irr)}; '
                                                        f'accepting that return would make it biddable.', 'required': gap_irr},
              {'lever': 'competitiveness_threshold', 'description': f'At the walk-away tariff {wa["tariff"]:.2f} the bid {wa["statement"][0].lower() + wa["statement"][1:]}',
               'required': wa['k_low'] / n if n else None},
              {'lever': 'returns', 'description': f'Costs, financing or energy yield would need to raise equity IRR at {comp_high["tariff"]:.2f} by '
                                                f'{(targets["target_equity_irr"] - (gap_irr or 0)) * 100:.2f} percentage points.', 'required_irr_increase': targets['target_equity_irr'] - (gap_irr or 0)},
              {'lever': 'market', 'description': f'Comparable auctions would need to clear at or above {wa["tariff"]:.2f}; an assumed premium for this product over the comparables can be tested with the market-shift setting (your assumption).'}]
    return _out('NO_BID', walk=wa['tariff'], explanation=f'The walk-away tariff {wa["tariff"]:.2f} INR/kWh is above the competitive ceiling {comp_high["tariff"]:.2f}: '
                f'no tariff meets both the financial targets and the competitiveness threshold.', evidence=ev, binding=binding, change=change)


def _risks(params):
    e = params.get('evidence') or {}; r = []
    d = params.get('disclosure') or {}
    if d.get('source_synthetic'): r.append('The auction history is synthetic: competitiveness describes that dataset, not the market.')
    # only when the comparables are NOT the tender's product (e.g. a C&I tender with no C&I auctions); not for every tender (Phase 6A)
    if d and d.get('like_for_like') is False: r.append('No comparable auctions for this product (e.g. C&I offtake): the comparables are a different product.')
    for u in (e.get('compliance') or {}).get('unknown', [])[:8]: r.append(f'Not verifiable from the uploaded files: {u}.')
    h = ((e.get('model') or {}).get('health') or {})
    if h.get('confirmed_defects'): r.append(f'The financial model has {h["confirmed_defects"]} confirmed structural defect(s); review them in Model health.')
    r.append('Historical final tariffs are held fixed; real competitors would respond to our bid.')
    return r


def _walk_away(valid):
    ok = sorted((p for p in valid if p.get('equity_irr') is not None), key=lambda p: p['tariff'])
    for i, p in enumerate(ok):
        if p.get('meets_financial_targets') and all(q.get('meets_financial_targets') for q in ok[i:]):
            return {'tariff': p['tariff'], 'equity_irr': p['equity_irr'], 'min_dscr': p.get('min_dscr'), 'statement': p['statement'], 'k_low': p['k_low'], 'k_high': p['k_high'],
                    'monotonic': all(q.get('meets_financial_targets') is False for q in ok[:i])}
    return {'tariff': None}


def _pt(p):
    return None if p is None else {'tariff': p['tariff'], 'k_low': p['k_low'], 'k_high': p['k_high'], 'n': p['n'], 'equity_irr': p.get('equity_irr'), 'min_dscr': p.get('min_dscr'),
                                   'statement': p['statement']}


def _out(outcome, explanation, evidence, walk=None, lo=None, hi=None, binding=None, change=None):
    dom = (evidence or {}).get('search_domain') or {}
    if outcome == 'NO_BID' and dom.get('tariffs'):
        explanation += (f' This conclusion is limited to the evaluated tariffs {dom["tariffs"][0]:.2f}–{dom["tariffs"][1]:.2f} INR/kWh'
                        + (f' (step {dom["step"]:g})' if dom.get('step') else '') + ' and to your decision policy.')
    if (evidence or {}).get('conditional_labels') and outcome in ('BID_RANGE', 'NO_BID'):
        explanation = 'CONDITIONAL (' + '; '.join(evidence['conditional_labels']) + '). ' + explanation
    return Recommendation(outcome=outcome, walk_away_tariff=walk, range_low=lo, range_high=hi, binding_constraints=binding or [], explanation=explanation,
                          what_would_need_to_change=change or [], evidence=evidence).model_dump(mode='json')
