"""Bid simulation job: historical replay under the current tender rules + financial frontier recalculated by LibreOffice (the only
production calculation engine), partial-award feasibility, recommendation and alternative strategies.

Runs in a run child process. All inputs come from the immutable run snapshot (rules, comparable stacks, mappings, approved
corrections, targets); nothing is read from the client at execution time.
"""
import time
from decimal import Decimal
from pathlib import Path

from app.auction.replay import replay_point
from app.bid.recommend import recommend
from app.calc import engine
from app.workbook.xmlread import is_error


def _shift(stacks: dict, shift: float) -> dict:
    if not shift: return stacks
    out = {}
    for aid, bs in stacks.items():
        nb = []
        for b in bs:
            b2 = dict(b)
            for f in ('final_tariff', 'first_round_tariff'):
                if (b.get(f) or {}).get('value') is not None: b2[f] = {**b[f], 'value': round(b[f]['value'] + shift, 6)}
            nb.append(b2)
        out[aid] = nb
    return out


def _fin_scenarios(points_by_cap: dict, tariff_cell: str, cap_cell: str, base_values: dict) -> list[dict]:
    scs, seen = [], set()
    for cap, tariffs in points_by_cap.items():
        for t, sizes in tariffs.items():
            for s in sizes:
                sid = f'{t:.4f}|{s:g}'
                if sid in seen: continue
                seen.add(sid)
                scs.append({'id': sid, 'values': {**base_values, tariff_cell: t, cap_cell: s}})
    return scs


def _progress(workdir, stage, done=None, total=None):
    import json as _j
    try: (Path(workdir) / 'progress.json').write_text(_j.dumps({'stage': stage, 'done': done, 'total': total, 'at': time.time()}))
    except OSError: pass


def lever_steps(lv):
    v = lv['base_value']; frac = abs(v) <= 1.5
    if lv['concept'] in ('capex_total', 'capex_per_mw'): return [(f'-{x}%', v * (1 - x / 100)) for x in (5, 10, 15, 20)]
    if lv['concept'] == 'opex_year1': return [(f'-{x}%', v * (1 - x / 100)) for x in (10, 20, 30)]   # labels carry the change; 'step' is an identifier
    if lv['concept'] == 'interest_rate': return [(f'-{x:g} pp', v - (x / 100 if frac else x)) for x in (0.5, 1.0, 1.5, 2.0)]
    if lv['concept'] == 'cuf': return [(f'+{x:g} pp', v + (x / 100 if frac else x)) for x in (1, 2, 3)]
    return []


def bid_simulation(params, ctx, workdir):
    from app.workbook.ops import _verify_source
    _verify_source(ctx)
    t0 = time.perf_counter()
    _progress(workdir, 'replaying comparable auctions')
    rules, stacks, caps = params['rules'], params['stacks'], params['capacities']
    stacks = _shift(stacks, params.get('market_shift') or 0.0)
    grid = [round(float(x), 6) for x in params['grid']]
    tie = params.get('tie_policy', 'conditional'); mode = params.get('capacity_mode', 'historical')
    capacities = [params['bid_capacity_mw']] + [c for c in (params.get('alternative_capacities') or []) if c != params['bid_capacity_mw']]
    replays = {}
    sizes_needed = {}
    for cap in capacities:
        rows = []
        for t in grid:
            r = replay_point(stacks, caps, rules, t, cap, mode, tie, keep_trace=False)
            rows.append(r)
            if r.get('invalid'): continue
            sz = {cap}
            for pa in r['per_auction']:
                for k in ('mw_low', 'mw_high'):
                    if 0 < pa[k] < cap: sz.add(pa[k])
            sizes_needed.setdefault(cap, {})[r['tariff']] = sorted(sz)
        replays[cap] = rows
    t_replay = time.perf_counter()
    m = params['model']
    outputs = [c for c in (m.get('equity_irr'), m.get('min_dscr'), m.get('project_irr'), m.get('npv')) if c]
    scs = _fin_scenarios(sizes_needed, m['tariff'], m['capacity'], params.get('patch_values') or {})
    # financial levers (actual scenarios) at the competitive tariff: what would make the model meet the target where it is competitive
    thr = params['targets']['competitiveness_threshold']; main_cap = params['bid_capacity_mw']
    comp = [r for r in replays[main_cap] if not r.get('invalid') and r['n'] and r['k_low'] / r['n'] >= thr - 1e-12]
    lever_tariff = max((r['tariff'] for r in comp), default=None)
    lever_ids = []
    if lever_tariff is not None:
        for lv in params.get('levers') or []:
            for label, val in lever_steps(lv):
                sid = f'lever|{lv["concept"]}|{label}'
                scs.append({'id': sid, 'values': {**(params.get('patch_values') or {}), m['tariff']: lever_tariff, m['capacity']: main_cap, lv['cell']: val}})
                lever_ids.append((lv, label, val, sid))
    _progress(workdir, 'recalculating the financial model (LibreOffice)', 0, len(scs))
    max_s = int(params.get('max_scenarios', 220))
    truncated = len(scs) > max_s
    scs = scs[:max_s]
    for sc in scs: sc['formulas'] = params.get('patch_formulas') or {}
    deadline = time.time() + float(params.get('engine_budget_s', 500))
    fin = {}
    if scs:
        res = engine.recalc(Path(ctx['source_path']), scs, outputs, workdir, deadline)
        for sc, r in zip(scs, res):
            if r['status'] != 'ok':
                fin[sc['id']] = {'status': 'failed', 'error': r.get('error')}; continue
            v = r['values']
            g = lambda k: (None if (k is None or is_error(v.get(k)) or not isinstance(v.get(k), (int, float))) else float(v[k]))
            fin[sc['id']] = {'status': 'ok', 'equity_irr': g(m.get('equity_irr')), 'min_dscr': g(m.get('min_dscr')), 'project_irr': g(m.get('project_irr')),
                             'npv': g(m.get('npv')), 'errors': {k: str(v.get(k)) for k in outputs if is_error(v.get(k))}}
    t_fin = time.perf_counter()
    targets = params['targets']
    levers = []
    for lv, label, val, sid in lever_ids:
        f = _fin_view(fin.get(sid) or {'status': 'not_run'}, targets)
        levers.append({'concept': lv['concept'], 'cell': lv['cell'], 'step': label, 'value': val, 'base_value': lv['base_value'], 'tariff': lever_tariff, **f})
    lever_summary = []
    for c in sorted({x['concept'] for x in levers}):
        xs = [x for x in levers if x['concept'] == c]
        first = next((x for x in xs if x.get('meets_financial_targets')), None)
        lever_summary.append({'concept': c, 'cell': xs[0]['cell'], 'tariff': lever_tariff, 'base_value': xs[0]['base_value'],
                              'first_step_meeting_target': first['step'] if first else None, 'steps': xs,
                              'statement': (f'At {lever_tariff:.2f} INR/kWh, {c.replace("_", " ")} {first["step"]} gives equity IRR {first["equity_irr"] * 100:.2f}% (meets the target).' if first else
                                            f'At {lever_tariff:.2f} INR/kWh, none of the tested {c.replace("_", " ")} steps meets the target (best {max((x["equity_irr"] or -9) for x in xs) * 100:.2f}%).')
                              if any(x.get('equity_irr') is not None for x in xs) else f'{c.replace("_", " ")}: scenarios could not be evaluated.'})
    _progress(workdir, 'building recommendation')
    frontiers = {}
    for cap in capacities:
        pts = []
        for r in replays[cap]:
            if r.get('invalid'):
                pts.append({'tariff': r['tariff'], 'invalid': r['invalid']}); continue
            f = fin.get(f'{r["tariff"]:.4f}|{cap:g}') or {'status': 'not_run'}
            partials = []
            for s in sizes_needed.get(cap, {}).get(r['tariff'], []):
                if s == cap: continue
                pf = fin.get(f'{r["tariff"]:.4f}|{s:g}') or {'status': 'not_run'}
                auctions = [pa['auction_id'] for pa in r['per_auction'] if s in (pa['mw_low'], pa['mw_high'])]
                acc = sorted({pa[a] for pa in r['per_auction'] if s in (pa['mw_low'], pa['mw_high']) for a in ('acceptance_low', 'acceptance_high') if pa[a]})
                partials.append({'mw': s, 'auctions': auctions, 'acceptance': acc, **_fin_view(pf, targets)})
            pts.append({'tariff': r['tariff'], 'k_low': r['k_low'], 'k_high': r['k_high'], 'n': r['n'], 'full_low': r['full_low'], 'full_high': r['full_high'],
                        'expected_mw_low': r['expected_mw_low'], 'expected_mw_high': r['expected_mw_high'], 'statement': r['statement'],
                        'conditional_auctions': r['conditional_auctions'], 'per_auction': r['per_auction'], 'partial_low': r['partial_low'],
                        'partial_high': r['partial_high'], 'none_low': r['none_low'], 'none_high': r['none_high'], 'allocated_mw_distribution': r['allocated_mw_distribution'], **_fin_view(f, targets), 'partial_awards': partials})
        frontiers[cap] = pts
    main = frontiers[params['bid_capacity_mw']]
    scaling = _scaling(main, params['bid_capacity_mw'])
    rec = recommend(main, {**params, 'policy': params.get('policy') or {}}, capacity=params['bid_capacity_mw'])
    be = None
    if params.get('breakeven_search', True) and rec.get('walk_away_tariff') is not None:
        be = _breakeven(main, rec['walk_away_tariff'], params, ctx, workdir, m, outputs, targets)
        if be:
            rec['evidence']['continuous_breakeven'] = be
            rec['explanation'] += (f' The walk-away {rec["walk_away_tariff"]:.2f} is the lowest EVALUATED tariff on the grid that meets the targets; the continuous '
                                   f'break-even for the equity IRR target, found by recalculation, is {be["tariff"]:.4f} INR/kWh.')
    ok_pts = [p for p in main if not p.get('invalid') and p.get('equity_irr') is not None]
    slopes = [(b['equity_irr'] - a['equity_irr']) / (b['tariff'] - a['tariff']) * 0.01 for a, b in zip(ok_pts, ok_pts[1:]) if b['tariff'] > a['tariff']]
    levers_note = None
    if rec['outcome'] == 'INSUFFICIENT_EVIDENCE' and lever_summary:
        # no competitive ceiling is supported: levers "at the competitive ceiling" would contradict the recommendation (Phase 6A)
        levers, lever_summary = [], []
        levers_note = 'Not shown: with too few comparable auctions there is no supported competitive ceiling to test levers at.'
    rec['evidence']['sensitivity'] = {'equity_irr_change_per_0_01_tariff': (sum(slopes) / len(slopes)) if slopes else None,
                                      'basis': 'average difference between consecutive recalculated grid points', 'financial_levers': lever_summary}
    if params.get('what_if'): rec['evidence']['what_if'] = params['what_if']; rec['explanation'] = 'WHAT-IF (not your saved settings: ' + \
        ', '.join(f'{k} {v["saved"]} -> {v["used"]}' for k, v in params['what_if'].items()) + '). ' + rec['explanation']
    strategies = [_strategy(cap, frontiers[cap], params) for cap in capacities]
    return {'status': 'succeeded', 'results': {
        'frontier': main, 'recommendation': rec, 'strategies': strategies, 'alternative_frontiers': {str(k): [{x: pt[x] for x in pt if x != 'per_auction'} for pt in v] for k, v in frontiers.items() if k != params['bid_capacity_mw']},
        'disclosure': params.get('disclosure'), 'targets': targets, 'grid': grid, 'tie_policy': tie, 'capacity_mode': mode, 'market_shift': params.get('market_shift') or 0.0,
        'rules_used': {k: v for k, v in rules.items() if k not in ('sources',)}, 'view': params.get('view'), 'correction_ids': params.get('correction_ids', []),
        'engine': {'name': 'LibreOffice', 'scenarios': len(scs), 'failed': sum(1 for v in fin.values() if v['status'] != 'ok'), 'truncated': truncated},
        'financial_levers': levers, 'lever_summary': lever_summary, 'levers_note': levers_note, 'what_if': params.get('what_if'), 'policy': params.get('policy'),
        'continuous_breakeven': be, 'partial_scaling': scaling,
        'evidence': params.get('evidence'), 'timings_ms': {'replay': int((t_replay - t0) * 1000), 'financial': int((t_fin - t_replay) * 1000), 'total': int((time.perf_counter() - t0) * 1000)},
        'verification': 'recalculated_no_cache'}}


def _breakeven(points, walk, params, ctx, workdir, m, outputs, targets, tol=0.0002, max_iter=10):
    """Bisection between the last evaluated tariff below the walk-away and the walk-away, each step an actual LibreOffice recalculation
    at full capacity (equity IRR target only; the discrete grid result stays the decision value)."""
    below = [p for p in points if not p.get('invalid') and p.get('equity_irr') is not None and p['tariff'] < walk - 1e-12]
    if not below or not m.get('equity_irr'): return None
    lo = max(below, key=lambda p: p['tariff'])['tariff']; hi = walk; it = 0; last = None
    deadline = time.time() + 60
    while hi - lo > tol and it < max_iter and time.time() < deadline:
        mid = round((lo + hi) / 2, 6); it += 1
        r = engine.recalc(Path(ctx['source_path']), [{'id': 'be', 'values': {**(params.get('patch_values') or {}), m['tariff']: mid, m['capacity']: params['bid_capacity_mw']},
                                                        'formulas': params.get('patch_formulas') or {}}], [m['equity_irr']], workdir, deadline)[0]
        v = r.get('values', {}).get(m['equity_irr']) if r['status'] == 'ok' else None
        if not isinstance(v, (int, float)): return None
        last = (mid, float(v))
        if v >= targets['target_equity_irr']: hi = mid
        else: lo = mid
    return {'tariff': round(hi, 4), 'bracket': [round(lo, 6), round(hi, 6)], 'iterations': it, 'equity_irr_at_last_probe': last[1] if last else None,
            'target': targets['target_equity_irr'], 'method': 'bisection with LibreOffice recalculation (equity IRR target only)'}


def _scaling(points, cap):
    """How the model's returns respond to the awarded capacity (partial awards are recalculated at their own MW, never inferred)."""
    pairs, unevaluated = [], []
    for p in points:
        if p.get('invalid') or p.get('equity_irr') is None: continue
        for pa in p.get('partial_awards', []):
            if pa.get('equity_irr') is None: unevaluated.append({'tariff': p['tariff'], 'mw': pa['mw'], 'reason': pa.get('financial_error') or pa.get('financial_status')}); continue
            pairs.append({'tariff': p['tariff'], 'mw': pa['mw'], 'irr_full': p['equity_irr'], 'irr_partial': pa['equity_irr'], 'gap_pp': (pa['equity_irr'] - p['equity_irr']) * 100,
                          'npv_full': p.get('npv'), 'npv_partial': pa.get('npv')})
    if not pairs and not unevaluated: return {'evaluated': 0, 'note': 'No partial awards occurred in the replay.'}
    gaps = [abs(x['gap_pp']) for x in pairs]
    npv_flat = [x for x in pairs if x['npv_full'] is not None and x['npv_partial'] is not None and abs(x['npv_full'] - x['npv_partial']) < 1e-9 * max(1, abs(x['npv_full']))]
    out = {'evaluated': len(pairs), 'unevaluated': unevaluated[:20], 'max_irr_gap_pp': round(max(gaps), 4) if gaps else None, 'examples': pairs[:6]}
    if npv_flat:
        out.update(capacity_supported=False, note='Model outputs do not change with capacity (NPV identical at different MW): partial-award results are not supported by this model.')
    elif gaps and max(gaps) > 0.01:
        out.update(capacity_supported=True, fixed_or_non_scaling_items=True,
                   note=f'Equity IRR changes by up to {max(gaps):.2f} pp at partial capacity: the model has costs or items that do not scale with MW (see Model health).')
    elif gaps:
        out.update(capacity_supported=True, fixed_or_non_scaling_items=False, note='Equity IRR is unchanged at partial capacity: costs scale with MW in this model.')
    if unevaluated: out['note'] = (out.get('note', '') + f' {len(unevaluated)} partial award(s) could not be recalculated and are treated as not financially verified.').strip()
    return out


def _fin_view(f, targets):
    if f.get('status') != 'ok':
        return {'financial_status': f.get('status'), 'financial_error': (f.get('error') or {}).get('message') if f.get('error') else None,
                'equity_irr': None, 'min_dscr': None, 'meets_financial_targets': None}
    irr, dscr = f.get('equity_irr'), f.get('min_dscr')
    meets = None
    if irr is not None:
        meets = irr >= targets['target_equity_irr'] - 1e-12
        if targets.get('min_dscr_covenant') is not None:
            meets = meets and dscr is not None and dscr >= targets['min_dscr_covenant'] - 1e-12
    return {'financial_status': 'ok', 'equity_irr': irr, 'min_dscr': dscr, 'project_irr': f.get('project_irr'), 'npv': f.get('npv'),
            'meets_financial_targets': meets, 'output_errors': f.get('errors') or None}


def _strategy(cap, pts, params):
    rec = recommend(pts, {**params, 'policy': params.get('policy') or {}}, capacity=cap)
    ok = [p for p in pts if not p.get('invalid') and p.get('meets_financial_targets')]
    best_k = max(ok, key=lambda p: (p['k_low'], -p['tariff']), default=None)
    return {'capacity_mw': cap, 'outcome': rec['outcome'], 'walk_away_tariff': rec.get('walk_away_tariff'), 'range_low': rec.get('range_low'), 'range_high': rec.get('range_high'),
            'invalid': next((p['invalid'] for p in pts if p.get('invalid')), None),
            'at_walk_away': next(({'k_low': p['k_low'], 'k_high': p['k_high'], 'n': p['n'], 'equity_irr': p['equity_irr'], 'expected_mw_low': p['expected_mw_low']}
                                  for p in pts if rec.get('walk_away_tariff') is not None and abs(p['tariff'] - rec['walk_away_tariff']) < 1e-9), None),
            'most_competitive_meeting_targets': ({'tariff': best_k['tariff'], 'k_low': best_k['k_low'], 'k_high': best_k['k_high'], 'n': best_k['n'],
                                                  'equity_irr': best_k['equity_irr']} if best_k else None),
            'explanation': rec['explanation']}
