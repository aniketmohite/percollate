"""Phase 5 service layer shared by the HTTP API and the agent tools: active tender/market/workbook resolution, decisions,
comparables, compliance, simulation preflight and submission. Controls (ownership, staleness, required confirmations,
blocking) are enforced here, in application code, for both callers.
"""
import json, math
from decimal import Decimal

from app.contracts.models import CONTRACT_VERSION, ErrorCode
from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.workbook import kb

DEFAULT_SETTINGS = {'capacity_mw': None, 'target_equity_irr': None, 'min_dscr_covenant': None, 'competitiveness_threshold': 0.5, 'min_comparables': 5,
                    'tie_policy': 'conditional', 'capacity_mode': 'historical', 'market_shift': 0.0, 'grid': None, 'view': 'original',
                    'alternative_capacities': [], 'allocation_counts_as': 'any', 'min_allocation_share': 0.5, 'optional_partial_policy': 'accept',
                    'partial_feasibility_required': False, 'breakeven_search': True}
POLICY_KEYS = ('competitiveness_threshold', 'min_comparables', 'target_equity_irr', 'min_dscr_covenant', 'allocation_counts_as', 'min_allocation_share',
               'optional_partial_policy', 'partial_feasibility_required', 'tie_policy', 'capacity_mode', 'market_shift', 'view')


def active(p, category):
    return next((e for e in (p.file_manifest or {}).get('sources', []) if e['category'] == category and e.get('active')), None)


def snapshot_of(e):
    d = e['document']
    return {'source_id': d['id'], 'sha256': d['sha256'], 'storage_ref': d['storage_ref'], 'version': e['version'], 'category': e['category']}


# ------------------------------------------------------------------ tender
def tender_state(p) -> tuple[dict | None, dict | None]:
    e = active(p, 'tender_document')
    if not e: return None, None
    return e, kb.get_section(p, 'tenders', e['document']['id'])


def require_tender(p) -> tuple[dict, dict]:
    e, t = tender_state(p)
    if not e: raise AppError(ErrorCode.MAPPING_MISSING, 'No tender document has been uploaded.', 409)
    if not t or t.get('status') not in ('analyzed', 'stale'):
        raise AppError(ErrorCode.MAPPING_MISSING, 'Run the tender analysis first.', 409)
    return e, t


def amendments(p):
    return [e for e in (p.file_manifest or {}).get('sources', []) if e['category'] == 'tender_amendment' and e.get('active')]


def tender_doc(user, p, sid) -> dict:
    f = kb.analysis_dir(user.id, p.id, sid) / 'tender_doc.json'
    if not f.exists(): raise AppError(ErrorCode.MAPPING_MISSING, 'Run the tender analysis first.', 409)
    return _cached_json(str(f), f.stat().st_mtime)


from functools import lru_cache


def _cached_json(path, mtime):
    from app.core import artefacts
    return artefacts.get(('json', path, mtime), artefacts.file_weight(path), lambda: json.loads(open(path).read()))


def decisions_now(t) -> dict:
    from app.tender.rules import current
    return current(t.get('decisions') or {}, t.get('version_fingerprint'))


def interpretation_ids(t) -> set:
    ids = {i['id'] for i in t.get('interpretations', [])}
    ids |= {r['id'] for r in t.get('requirements', []) if r.get('kind') == 'suggested'}
    return ids


def record_tender_decision(p, user, decision_id: str, option_id: str | None, status: str | None, note: str | None) -> dict:
    """User-only action (the agent has no route to this function)."""
    from app.tender.rules import build, current
    e, t = require_tender(p)
    interps = {i['id']: i for i in t.get('interpretations', [])}
    reqs = {r['id']: r for r in t.get('requirements', [])}
    if decision_id in interps:
        opts = {o['option_id'] for o in interps[decision_id]['options']}
        if option_id not in opts: raise AppError(ErrorCode.INVALID_REQUEST, f'Choose one of: {", ".join(sorted(opts))}.', 422)
        rec = {'option_id': option_id}
    elif decision_id in reqs and reqs[decision_id].get('kind') == 'suggested':
        if status not in ('confirmed', 'rejected'): raise AppError(ErrorCode.INVALID_REQUEST, 'status must be confirmed or rejected.', 422)
        rec = {'status': status}
    else:
        raise not_found('Interpretation')
    if t.get('status') != 'analyzed':
        raise AppError(ErrorCode.CONFLICT, 'The tender documents changed; re-run the tender analysis before recording decisions.', 409)
    rec.update(decided_by=user.id, decided_at=kb.now(), note=(note or '')[:500] or None, version=t.get('version_fingerprint'),
               source_sha256=(t.get('source') or {}).get('sha256'), amendment_sources=t.get('amendment_sources', []))
    def fn(entry, _p):
        entry.setdefault('decisions', {})[decision_id] = rec
        entry['rules'] = build(entry['requirements'], entry['interpretations'], current(entry['decisions'], entry.get('version_fingerprint')))
    return kb.update_section(p.id, 'tenders', e['document']['id'], fn)


def clear_tender_decision(p, decision_id: str) -> dict:
    from app.tender.rules import build, current
    e, t = require_tender(p)
    def fn(entry, _p):
        entry.setdefault('decisions', {}).pop(decision_id, None)
        entry['rules'] = build(entry['requirements'], entry['interpretations'], current(entry['decisions'], entry.get('version_fingerprint')))
    return kb.update_section(p.id, 'tenders', e['document']['id'], fn)


# ------------------------------------------------------------------ market
def market_state(p):
    e = active(p, 'auction_data')
    if not e: return None, None
    return e, kb.get_section(p, 'markets', e['document']['id'])


def require_market(user, p) -> tuple[dict, dict, dict]:
    e, m = market_state(p)
    if not e: raise AppError(ErrorCode.MAPPING_MISSING, 'No auction dataset has been uploaded.', 409)
    if not m or m.get('status') != 'analyzed': raise AppError(ErrorCode.MAPPING_MISSING, 'Run the market data analysis first.', 409)
    f = kb.analysis_dir(user.id, p.id, e['document']['id']) / 'market_dataset.json'
    if not f.exists(): raise AppError(ErrorCode.MAPPING_MISSING, 'Run the market data analysis first.', 409)
    return e, m, _cached_json(str(f), f.stat().st_mtime)


def comparables(user, p) -> tuple[dict, dict, dict]:
    from app.market.comparables import select, tender_profile
    e, m, ds = require_market(user, p)
    _, t = tender_state(p)
    prof = tender_profile(t)
    flt = (kb.get_section(p, 'bid') or {}).get('comparable_filter') or {}
    sel = select(ds, prof, flt)
    pending = sorted({pid for pid, d in (m.get('decisions') or {}).items()} - set((m.get('decisions_applied') or {}).keys()))
    if pending: sel['notes'] = sel['notes'] + ['Recorded data decisions are still being applied (analysis re-run in progress).']
    sel['analysis_in_progress'] = bool(pending)
    return sel, ds, prof


# ------------------------------------------------------------------ financial model
MODEL_CONCEPTS = ('tariff', 'capacity_ac_mw', 'equity_irr', 'min_dscr', 'project_irr', 'npv', 'cuf', 'ppa_term', 'target_return', 'capex_total', 'capex_per_mw',
                  'interest_rate', 'opex_year1')


def model_unit_blockers(concepts: dict) -> list[dict]:
    """The simulation writes tariffs in INR/kWh and capacities in MW straight into the mapped cells; it never converts units.
    A mapped cell whose own unit evidence (unit text, label, detected units) or value says otherwise blocks the simulation with
    the reason, instead of silently writing values in the wrong unit (Phase 6A: kW capacity and USD tariff cells were accepted)."""
    import re as _re
    out = []
    t = concepts.get('tariff') or {}
    if t.get('cell'):
        tu = t.get('units') or {}; txt = f"{t.get('unit_text') or ''} {t.get('label') or ''}"; tv = t.get('value')
        why = None
        if tu.get('currency') and tu['currency'] != 'INR': why = f"is in {tu['currency']}"
        elif tu.get('unit') == 'per MWh' or _re.search(r'/\s*mwh|per\s+mwh', txt, _re.I): why = 'is per MWh'
        elif _re.search(r'\bpaise\b|\bps\.?\s*/\s*kwh', txt, _re.I): why = 'is in paise'
        elif tv is not None and tv > 20: why = f'({tv}) looks like INR/MWh or paise/kWh'
        if why: out.append({'code': 'UNIT_AMBIGUOUS', 'concept': 'tariff', 'message': f"The model tariff cell {t['cell']} {why}; the simulation writes INR/kWh into that cell "
                            'and does not convert units. Map a tariff cell held in INR/kWh (or adapt the model) before simulating.'})
    k = concepts.get('capacity_ac_mw') or {}
    if k.get('cell'):
        ku = k.get('units') or {}; txt = f"{k.get('unit_text') or ''} {k.get('label') or ''}"; kv = k.get('value')
        why = None
        if ku.get('unit') in ('kW', 'GW') or _re.search(r'\b(?:kwp?|gwp?)\b', txt, _re.I): why = f"is in {ku.get('unit') or 'a unit other than MW'}"
        elif kv is not None and not (0.1 <= kv <= 50_000): why = f'({kv}) is outside the plausible range for MW'
        if why: out.append({'code': 'UNIT_AMBIGUOUS', 'concept': 'capacity_ac_mw', 'message': f"The model capacity cell {k['cell']} {why}; the simulation writes the bid "
                            'capacity in MW into that cell and does not convert units. Map a capacity cell held in MW (or adapt the model) before simulating.'})
    return out


def model_state(user, p) -> dict:
    e = active(p, 'financial_workbook')
    if not e: return {'available': False, 'reason': 'No financial model has been uploaded.'}
    sid = e['document']['id']; w = kb.get(p, sid) or {}
    sem = (w.get('semantic') or {}).get('concepts') or {}
    fresh = kb.baseline_values(user.id, p.id, sid)
    concepts = {}
    for c in MODEL_CONCEPTS:
        x = sem.get(c) or {}
        sel = x.get('selected') or {}
        if x.get('status') in ('auto_resolved', 'confirmed') and sel.get('cell'):
            v = fresh.get(sel['cell'], sel.get('value'))
            concepts[c] = {'cell': sel['cell'], 'status': x['status'], 'value': v if isinstance(v, (int, float)) and not isinstance(v, bool) else None,
                           'label': sel.get('label'), 'unit_text': sel.get('unit_text'), 'units': sel.get('units') or {}}
        elif x:
            concepts[c] = {'cell': None, 'status': x.get('status'), 'value': None, 'candidates': [a.get('cell') for a in (x.get('alternatives') or [])[:3]]}
    b = w.get('baseline') or {}
    health = w.get('issues') or []
    return {'available': True, 'source': snapshot_of(e), 'entry': w, 'status': w.get('status'), 'concepts': concepts,
            'baseline': {'verification': b.get('verification'), 'acknowledged': b.get('acknowledged'), 'run_id': b.get('run_id')} if b else None,
            'calculation_blocked': e.get('calculation_eligible') is False or 'baseline' in (w.get('blocked_operations') or []),
            'health': {'confirmed_defects': sum(1 for i in health if i.get('issue_class') == 'confirmed_defect'),
                       'suspected': sum(1 for i in health if i.get('issue_class') != 'confirmed_defect'),
                       'hardcoded_in_formula_rows': [i.get('description', '')[:200] for i in health if 'hardcode' in (i.get('category') or '') or 'pattern' in (i.get('category') or '')][:5]},
            'approved_corrections': _approved_ids(w)}


def _approved_ids(w):
    from app.workbook.service import approved_patch_items
    try: return sorted({o for _, _, o in approved_patch_items(w)})
    except Exception: return []


# ------------------------------------------------------------------ settings
def settings(p) -> dict:
    s = dict(DEFAULT_SETTINGS); s.update((kb.get_section(p, 'bid') or {}).get('settings') or {})
    return s


def profile(p) -> dict:
    return (kb.get_section(p, 'bid') or {}).get('profile') or {}


# ------------------------------------------------------------------ compliance
def compliance(user, p, capacity: float | None = None, tariff: float | None = None) -> dict:
    from app.tender.compliance import check
    e, t = require_tender(p)
    st = settings(p); ms = model_state(user, p)
    cap = capacity if capacity is not None else st.get('capacity_mw')
    src = 'requested' if capacity is not None else 'bid settings'
    if cap is None and (ms.get('concepts') or {}).get('capacity_ac_mw', {}).get('value') is not None:
        cap = ms['concepts']['capacity_ac_mw']['value']; src = f"financial model {ms['concepts']['capacity_ac_mw']['cell']}"
    model = (ms.get('concepts') or {}) if ms.get('available') else {}
    reqs = t.get('requirements', []) + [x for x in t.get('structural', []) if x['id'].startswith('referenced_document:')]
    checks = check(reqs, decisions_now(t), {'capacity_mw': cap, 'tariff': tariff, 'capacity_source': src}, model, profile(p), t.get('rules') or {})
    counts = {k: sum(1 for c in checks if c['status'] == k) for k in ('passed', 'failed', 'unknown', 'not_applicable', 'blocked')}
    return {'capacity_mw': cap, 'capacity_source': src, 'tariff': tariff, 'checks': checks, 'counts': counts,
            'note': 'Unknown means the information is missing; it is never treated as passed.'}


# ------------------------------------------------------------------ simulation preflight + submission
def _grid(st, sel_stats, rules):
    dec = int(rules.get('tariff_decimals', 2)); step = 10 ** -dec
    g = st.get('grid') or {}
    if g.get('from') is not None and g.get('to') is not None:
        lo, hi, stp = float(g['from']), float(g['to']), float(g.get('step') or step)
    else:
        cl = [x['clearing'] for x in sel_stats['per_auction'] if x['clearing'] is not None]
        if not cl: return []
        lo, hi, stp = min(cl) - 0.08, max(cl) + 0.08, step
    stp = max(stp, step)
    n = int(math.floor((hi - lo) / stp + 1e-9)) + 1
    if n > 41: stp = (hi - lo) / 40; n = 41
    q = Decimal(1).scaleb(-dec)
    return sorted({float(Decimal(str(lo + i * stp)).quantize(q)) for i in range(n)})


def preflight(user, p, overrides: dict | None = None) -> dict:
    """Returns {'blockers': [...], 'params': {...} | None, 'evidence': {...}}. Never raises for business blockers."""
    from app.calc.libreoffice import engine_state
    from app.market.comparables import market_stats
    from app.auction.replay import historical_rule_differences, disclosure
    st = settings(p); st.update({k: v for k, v in (overrides or {}).items() if v is not None})
    blockers, ev = [], {}
    te, t = tender_state(p)
    rules = None
    if not te: blockers.append({'code': 'TENDER_MISSING', 'message': 'Upload and analyse the tender document.'})
    elif not t or t.get('status') != 'analyzed':
        blockers.append({'code': 'TENDER_NOT_ANALYSED', 'message': 'Run the tender analysis (the tender documents changed or were never analysed).'})
    else:
        rules = t['rules']
        crit = rules.get('blocking_for_simulation') or []
        if crit:
            now = decisions_now(t)
            pend = [i['id'] for i in t['interpretations'] if not now.get(i['id']) and (i.get('rule_field') in crit or
                    i.get('requirement_id') in crit or i['id'] in ('price_band_rounding', 'partial_award_granularity'))]
            pend += [r['id'] for r in t['requirements'] if r.get('kind') == 'suggested' and r.get('rule_field') in crit and not now.get(r['id'])]
            blockers.append({'code': 'INTERPRETATION_REQUIRED', 'message': f'Confirm the tender interpretations for: {", ".join(crit)}.',
                             'fields': crit, 'interpretations': sorted(set(pend))})
        if rules.get('tender_capacity_mw') is None: blockers.append({'code': 'TENDER_CAPACITY_MISSING', 'message': 'The tendered capacity is not known.'})
        ev['tender'] = {'source': t.get('source'), 'amendments': t.get('amendment_sources', []), 'rule_sources': rules.get('sources'),
                        'decisions': {k: v.get('option_id') or v.get('status') for k, v in decisions_now(t).items()}, 'version': t.get('version_fingerprint')}
    sel = ds = stats = None
    try:
        sel, ds, prof = comparables(user, p)
        if sel['blocking_decisions']:
            blockers.append({'code': 'DATA_DECISION_REQUIRED', 'message': 'Decide the proposed data transformations that affect comparable auctions: ' +
                             ', '.join(sel['blocking_decisions']) + '.', 'proposals': sel['blocking_decisions']})
        if sel.get('analysis_in_progress'): blockers.append({'code': 'MARKET_ANALYSIS_PENDING', 'message': 'The market analysis is re-running with your decisions.'})
        stats = market_stats(ds, sel)
        me, mk = market_state(p)
        ev['market'] = {'source': mk.get('source'), 'n': sel['n'], 'criteria': sel['criteria'], 'notes': sel['notes'], 'synthetic': ds.get('synthetic_declared'),
                        'decisions': {k: v.get('decision') for k, v in (mk.get('decisions') or {}).items()}}
    except AppError as ex:
        blockers.append({'code': 'MARKET_MISSING', 'message': ex.message})
    ms = model_state(user, p)
    model = None
    if not ms['available']: blockers.append({'code': 'MODEL_MISSING', 'message': ms['reason']})
    else:
        c = ms['concepts']
        for need in ('tariff', 'capacity_ac_mw', 'equity_irr'):
            if not (c.get(need) or {}).get('cell'):
                blockers.append({'code': 'MAPPING_MISSING' if not c.get(need) else 'MAPPING_AMBIGUOUS',
                                 'message': f'Confirm the financial model\'s {need.replace("_", " ")} cell (Model workbench).', 'concept': need})
        b = ms.get('baseline')
        if not b: blockers.append({'code': 'BASELINE_REQUIRED', 'message': 'Run the baseline recalculation of the financial model.'})
        elif b['verification'] == 'recalculated_cache_mismatch' and not b.get('acknowledged'):
            blockers.append({'code': 'CACHE_MISMATCH', 'message': 'Acknowledge the baseline recalculation differences first.'})
        if ms['calculation_blocked']: blockers.append({'code': 'EXTERNAL_REFERENCE', 'message': 'Calculation is blocked for this workbook.'})
        if not engine_state().get('available'): blockers.append({'code': 'ENGINE_UNAVAILABLE', 'message': 'The LibreOffice calculation engine is unavailable.'})
        blockers += model_unit_blockers(c)
        if st.get('view') == 'corrected' and not ms['approved_corrections']:
            blockers.append({'code': 'CONFLICT', 'message': 'The corrected view was requested but no corrections are approved.'})
        model = {'tariff': (c.get('tariff') or {}).get('cell'), 'capacity': (c.get('capacity_ac_mw') or {}).get('cell'),
                 'equity_irr': (c.get('equity_irr') or {}).get('cell'), 'min_dscr': (c.get('min_dscr') or {}).get('cell'),
                 'project_irr': (c.get('project_irr') or {}).get('cell'), 'npv': (c.get('npv') or {}).get('cell')}
        ev['model'] = {'source': ms['source'], 'cells': model, 'baseline': ms.get('baseline'), 'health': ms['health'], 'view': st.get('view'),
                       'approved_corrections': ms['approved_corrections']}
        if st.get('target_equity_irr') is None and (c.get('target_return') or {}).get('value') is not None:
            st['target_equity_irr'] = c['target_return']['value']; st['target_source'] = f"financial model {c['target_return']['cell']} ({c['target_return']['status']})"
    if st.get('target_equity_irr') is None:
        blockers.append({'code': 'TARGET_REQUIRED', 'message': 'Set the target equity IRR (Bid settings).'})
    cap = st.get('capacity_mw')
    if cap is None and ms.get('available') and (ms['concepts'].get('capacity_ac_mw') or {}).get('value') is not None:
        cap = ms['concepts']['capacity_ac_mw']['value']; st['capacity_source'] = 'financial model'
    if cap is None: blockers.append({'code': 'CAPACITY_REQUIRED', 'message': 'Set the bid capacity.'})
    # tender compliance at the bid capacity: failed eligibility blocks; unknowns are carried as risks
    if rules is not None and cap is not None:
        try:
            cp = compliance(user, p, float(cap))
            ev['compliance'] = {'counts': cp['counts'], 'failed': [c for c in cp['checks'] if c['status'] == 'failed'],
                                'unknown': [c['title'] for c in cp['checks'] if c['status'] == 'unknown']}
            fail = [c for c in cp['checks'] if c['status'] == 'failed' and c['affects'] in ('eligibility', 'both') and not c['id'].startswith('model_')]
            if fail: blockers.append({'code': 'ELIGIBILITY_FAILED', 'message': 'The bid fails tender requirements: ' + '; '.join(f"{c['title']} ({c['explanation']})" for c in fail)})
        except AppError:
            pass
    if sel is not None and ds is not None:
        ev['data_quality'] = [{'check': q['check'], 'kind': q.get('kind'), 'count': q.get('count'), 'message': q['message'][:240]} for q in ds['quality']
                              if q.get('kind') in ('structural', 'suspected')][:15]
    if blockers or rules is None or sel is None:
        return {'blockers': blockers, 'params': None, 'evidence': ev, 'settings': st}
    from app.market.comparables import stacks as all_stacks
    stk = {a: all_stacks(ds)[a] for a in sel['included']}
    caps = dict(sel['capacities'])
    grid = _grid(st, stats, rules)
    if not grid: blockers.append({'code': 'GRID_EMPTY', 'message': 'No tariff grid could be derived; set it in Bid settings.'})
    rd = historical_rule_differences(stk, caps, rules) if stk else {'statement': 'no comparables', 'auctions_with_differences': 0, 'n': 0, 'details': []}
    dec_used = (ev.get('tender') or {}).get('decisions') or {}
    disc = disclosure(ds, sel, rules, dec_used, st['tie_policy'], rd, st['capacity_mode'])
    pv, pf, ids = {}, {}, []
    if st.get('view') == 'corrected':
        from app.workbook.service import _patches
        pv, pf, ids = _patches(ms['entry'], 'corrected')
    targets = {'target_equity_irr': float(st['target_equity_irr']), 'min_dscr_covenant': st.get('min_dscr_covenant'),
               'competitiveness_threshold': float(st['competitiveness_threshold']), 'min_comparables': int(st.get('min_comparables') or 5),
               'target_source': st.get('target_source', 'bid settings')}
    levers = []
    if ms.get('available'):
        s_struct, _ = kb.structure_for(user.id, p.id, ms['source']['source_id'])
        for cid in ('capex_total', 'capex_per_mw', 'opex_year1', 'interest_rate', 'cuf'):
            c = (ms['concepts'].get(cid) or {})
            if not c.get('cell') or c.get('value') in (None, 0): continue
            if cid == 'capex_per_mw' and any(l['concept'] == 'capex_total' for l in levers): continue
            rec_ = (s_struct or {}).get('cells', {}).get(c['cell'], {})
            if rec_.get('f'): continue                                         # derived: changing it would break the model's own formula
            levers.append({'concept': cid, 'cell': c['cell'], 'base_value': c['value']})
    flt = (kb.get_section(p, 'bid') or {}).get('comparable_filter') or {}
    policy = {k: st.get(k) for k in POLICY_KEYS} | {'tariff_grid': {'from': grid[0] if grid else None, 'to': grid[-1] if grid else None,
                                                                    'step': round(grid[1] - grid[0], 6) if len(grid) > 1 else None, 'points': len(grid)},
                                                     'comparable_filter': flt, 'comparable_auctions': sel['included'], 'target_source': st.get('target_source', 'bid settings')}
    params = {'rules': rules, 'stacks': stk, 'levers': levers, 'policy': policy, 'breakeven_search': bool(st.get('breakeven_search', True)), 'capacities': caps, 'grid': grid, 'bid_capacity_mw': float(cap), 'tie_policy': st['tie_policy'],
              'capacity_mode': st['capacity_mode'], 'market_shift': float(st.get('market_shift') or 0.0), 'model': model, 'targets': targets,
              'alternative_capacities': [float(x) for x in (st.get('alternative_capacities') or [])][:3], 'patch_values': pv, 'patch_formulas': pf,
              'correction_ids': ids, 'view': st.get('view'), 'disclosure': disc, 'evidence': ev, 'blockers': [],
              'max_scenarios': get_settings().bid_max_scenarios, 'engine_budget_s': get_settings().long_run_timeout_seconds - 30,
              'rule_differences': rd}
    params['fingerprint'] = _fp({k: params[k] for k in ('grid', 'bid_capacity_mw', 'targets', 'tie_policy', 'capacity_mode', 'market_shift', 'view', 'policy')} |
                                {'rules': {k: v for k, v in rules.items() if k != 'sources'}, 'n': sel['n'], 'model': ms['source']['sha256']})
    return {'blockers': blockers, 'params': params if not blockers else None, 'evidence': ev, 'settings': st, 'comparable_n': sel['n'], 'grid': grid}


def _fp(obj) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


CONSTRAINT_FIELDS = ('target_equity_irr', 'min_dscr_covenant', 'competitiveness_threshold', 'min_comparables', 'capacity_mw', 'tie_policy', 'market_shift', 'view',
                     'allocation_counts_as', 'min_allocation_share', 'optional_partial_policy', 'partial_feasibility_required', 'grid')


def submit_simulation(db, runs, user, p, overrides: dict | None = None, requested_by_agent: str | None = None) -> dict:
    """An agent may run what-ifs with different constraints, but they are labelled as such and never replace the user's saved
    settings or the latest recommendation shown in the workbench (enforced here and in the post-run hook)."""
    from app.contracts.models import Recommendation
    from app.workbook.service import submit_run
    saved = settings(p)
    what_if = {k: {'saved': saved.get(k), 'used': v} for k, v in (overrides or {}).items()
               if requested_by_agent and k in CONSTRAINT_FIELDS and v is not None and v != saved.get(k)}
    pf = preflight(user, p, overrides)
    if pf['blockers']:
        rec = Recommendation(outcome='BLOCKED', explanation='The simulation cannot run until these are resolved: ' + '; '.join(b['message'] for b in pf['blockers']),
                             evidence={'blockers': pf['blockers'], 'provenance': pf['evidence']}).model_dump(mode='json')
        return {'blocked': True, 'recommendation': rec, 'blockers': pf['blockers']}
    ms = model_state(user, p)
    snap = {'source': ms['source'], 'params': {**pf['params'], 'what_if': what_if or None}}
    if requested_by_agent: snap['requested_by_agent_run'] = requested_by_agent
    r = submit_run(db, runs, p, 'bid_simulation', snap)
    return {'blocked': False, 'run': r if isinstance(r, dict) else r.model_dump(mode='json'), 'grid': pf['grid'], 'comparable_n': pf['comparable_n'],
            'what_if': what_if or None}
