"""Tender, market and bid-simulation API (Phase 5). Ownership-scoped; heavy work runs as background runs; decisions on tender
interpretations and data transformations are recorded only through these authenticated user endpoints (never by the agent)."""
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.bid import service as B
from app.contracts.models import ErrorCode
from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.db.models import Run, User
from app.db.session import get_db
from app.services.projects import owned_project, owned_run
from app.workbook import kb
from app.workbook.service import submit_run

tender = APIRouter(prefix='/projects/{project_id}/tender', tags=['tender'])
market = APIRouter(prefix='/projects/{project_id}/market', tags=['market'])
bid = APIRouter(prefix='/projects/{project_id}/bid', tags=['bid'])


def _llm_secrets(use_ai: bool):
    if not use_ai: return None, None
    from app.llm import LLMError
    from app.llm.settings_store import server_config
    try: cfg = server_config()
    except LLMError: return None, None
    if cfg is None: return None, None                     # no AI configured: deterministic extraction only
    return {'llm_config': dict(cfg.__dict__), 'llm_caps': None, 'llm_pricing': None}, cfg.public()


# ============================================================ tender
class TenderRunIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    use_ai: bool = True


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(min_length=2, max_length=120)
    option_id: str | None = Field(None, max_length=200)
    status: Literal['confirmed', 'rejected'] | None = None
    note: str | None = Field(None, max_length=500)


@tender.post('/analysis', status_code=202)
def start_tender(project_id: str, request: Request, body: TenderRunIn | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    body = body or TenderRunIn()
    p = owned_project(db, user, project_id)
    e = B.active(p, 'tender_document')
    if not e: raise AppError(ErrorCode.MAPPING_MISSING, 'Upload a tender document first.', 409)
    secrets, llm = _llm_secrets(body.use_ai)
    s = get_settings()
    snap = {'source': B.snapshot_of(e), 'extra_sources': [{**B.snapshot_of(a), 'role': 'amendment'} for a in B.amendments(p)],
            'params': {'use_llm': secrets is not None, 'llm': llm, 'max_pages': s.tender_max_pages}}
    kb.update_section(p.id, 'tenders', e['document']['id'], lambda t, _p: t.update(status=t.get('status') if t.get('status') == 'analyzed' else 'analyzing'))
    return submit_run(db, request.app.state.runs, p, 'tender_analysis', snap, secrets)


def _tender_view(t: dict) -> dict:
    dec = B.decisions_now(t)
    old = {k: v for k, v in (t.get('decisions') or {}).items() if k not in dec}
    interps = []
    for i in t.get('interpretations', []):
        interps.append({**i, 'decision': dec.get(i['id']), 'previous_decision': old.get(i['id'])})
    reqs = [{**r, 'decision': dec.get(r['id']) or dec.get(f'requirement:{r["id"]}')} for r in t.get('requirements', [])]
    counts = {}
    for r in reqs: counts[r['kind']] = counts.get(r['kind'], 0) + 1
    return {**{k: v for k, v in t.items() if k not in ('requirements', 'interpretations')}, 'requirements': reqs, 'interpretations': interps,
            'counts': counts, 'open_interpretations': [i['id'] for i in interps if not i['decision']]}


@tender.get('')
def get_tender(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    e, t = B.tender_state(p)
    if not e: return {'status': 'no_document'}
    if not t: return {'status': 'not_analyzed', 'source_id': e['document']['id'], 'amendments': [a['document']['id'] for a in B.amendments(p)]}
    return _tender_view(t) | {'amendments_uploaded': [{'source_id': a['document']['id'], 'filename': a['document']['original_filename']} for a in B.amendments(p)]}


@tender.get('/pages/{page}')
def tender_page(project_id: str, page: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    e, t = B.require_tender(p)
    doc = B.tender_doc(user, p, e['document']['id'])
    pg = next((x for x in doc['pages'] if x['page'] == page), None)
    if pg is None: raise not_found('Page')
    return {'page': page, 'printed': pg.get('printed'), 'status': pg['status'], 'page_count': doc['page_count'],
            'lines': [{'text': l['text'], 'clause': l.get('clause'), 'header_footer': bool(l.get('hf')), 'ocr': bool(l.get('ocr')), 'conf': l.get('conf'),
                       'suspect': l.get('suspect'), 'footnote': bool(l.get('footnote')), 'uncertain_order': bool(l.get('uncertain_order')), 'column': l.get('col')}
                      for l in pg['lines']],
            'ocr': pg.get('ocr'), 'layout_uncertain': pg.get('layout_uncertain', False), 'layout_reason': pg.get('layout_reason'), 'two_column': pg.get('two_column'),
            'note': 'Text could not be read from this page; it is not reconstructed.' if pg['status'] in ('scanned', 'unreadable') else None}


@tender.get('/pages/{page}/image')
def tender_page_image(project_id: str, page: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The page as an image (rendered from the stored original), so OCR readings can be checked against what is printed.
    Rendered in a separate, memory- and time-bounded process (app.tender.render): never inside the API process."""
    from fastapi.responses import Response
    from app.tender.render import RenderFailed, render_page
    p = owned_project(db, user, project_id)
    e, t = B.require_tender(p)
    path = kb.source_path(user.id, p.id, e)
    pages = (t.get('document') or {}).get('page_count') if isinstance(t, dict) else None
    if page < 1 or (pages and page > pages): raise not_found('Page')
    try:
        png = render_page(path, page, 110)
    except RenderFailed as ex:
        raise AppError(ErrorCode.LIMIT_EXCEEDED, str(ex), 422)
    if not png: raise not_found('Page')
    return Response(png, media_type='image/png', headers={'Cache-Control': 'private, max-age=300'})


@tender.get('/search')
def tender_search(project_id: str, q: str = Query(min_length=2, max_length=200), user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    e, t = B.require_tender(p)
    return {'query': q, 'matches': search(B.tender_doc(user, p, e['document']['id']), q)}


def search(doc, q, limit=20):
    import re
    from app.tender.extract import sentences
    rx = re.compile(re.escape(q), re.I)
    out = []
    for s in sentences(doc):
        if rx.search(s['text']):
            out.append({'page': s['page'], 'clause': s.get('clause'), 'text': s['text'][:500]})
            if len(out) >= limit: break
    return out


@tender.post('/decisions')
def tender_decision(project_id: str, body: DecisionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    return _tender_view(B.record_tender_decision(p, user, body.id, body.option_id, body.status, body.note))


@tender.delete('/decisions/{decision_id}')
def tender_decision_clear(project_id: str, decision_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    return _tender_view(B.clear_tender_decision(p, decision_id))


@tender.get('/compliance')
def tender_compliance(project_id: str, capacity_mw: float | None = Query(None, gt=0, le=100000), tariff: float | None = Query(None, gt=0, le=100),
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    return B.compliance(user, p, capacity_mw, tariff)


# ============================================================ market
class ProposalDecisionIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    proposal_id: str = Field(min_length=3, max_length=200)
    decision: Literal['accept', 'reject', 'undecided']


class FilterIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    categories: list[str] | None = Field(None, max_length=50)
    date_from: str | None = Field(None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    date_to: str | None = Field(None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    exclude_undersubscribed: bool = False
    exclude_ids: list[str] = Field(default_factory=list, max_length=200)


def _submit_market(db, request, p, e, decisions):
    snap = {'source': B.snapshot_of(e), 'params': {'decisions': decisions, 'max_rows': get_settings().market_max_rows}}
    return submit_run(db, request.app.state.runs, p, 'market_analysis', snap)


@market.post('/analysis', status_code=202)
def start_market(project_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    e, m = B.market_state(p)
    if not e: raise AppError(ErrorCode.MAPPING_MISSING, 'Upload an auction dataset first.', 409)
    return _submit_market(db, request, p, e, (m or {}).get('decisions') or {})


@market.get('')
def get_market(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from app.market.comparables import market_stats
    p = owned_project(db, user, project_id)
    e, m = B.market_state(p)
    if not e: return {'status': 'no_dataset'}
    if not m or m.get('status') != 'analyzed': return {'status': (m or {}).get('status', 'not_analyzed'), 'source_id': e['document']['id']}
    out = {k: v for k, v in m.items()}
    dec = m.get('decisions') or {}
    out['proposals'] = [{**pr, 'decision': (dec.get(pr['id']) or {}).get('decision')} for pr in m.get('proposals', [])]
    try:
        sel, ds, prof = B.comparables(user, p)
        from app.market.comparables import dataset_summary
        out['comparables'] = sel; out['statistics'] = market_stats(ds, sel); out['tender_profile'] = prof; out['summary'] = dataset_summary(ds)
        out['filter'] = (kb.get_section(p, 'bid') or {}).get('comparable_filter') or {}
    except AppError as ex:
        out['comparables_error'] = ex.message
    return out


@market.post('/decisions', status_code=202)
def market_decision(project_id: str, body: ProposalDecisionIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Record the user's decision on a proposed data transformation and re-run the (fast) normalisation with all decisions."""
    p = owned_project(db, user, project_id)
    e, m = B.market_state(p)
    if not m or m.get('status') != 'analyzed': raise AppError(ErrorCode.MAPPING_MISSING, 'Run the market data analysis first.', 409)
    if body.proposal_id not in {x['id'] for x in m.get('proposals', [])}: raise not_found('Proposal')
    def fn(entry, _p):
        d = entry.setdefault('decisions', {})
        if body.decision == 'undecided': d.pop(body.proposal_id, None)
        else: d[body.proposal_id] = {'decision': body.decision, 'decided_by': user.id, 'decided_at': kb.now()}
    m2 = kb.update_section(p.id, 'markets', e['document']['id'], fn)
    return _submit_market(db, request, p, e, m2.get('decisions') or {})


@market.put('/comparables')
def market_filter(project_id: str, body: FilterIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    kb.update_section(p.id, 'bid', None, lambda b, _p: b.update(comparable_filter=body.model_dump()))
    return get_market(project_id, user, db)


@market.get('/records')
def market_records(project_id: str, level: Literal['bid', 'auction'] = 'bid', offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500),
                   auction_id: str | None = Query(None, max_length=80), bidder: str | None = Query(None, max_length=120),
                   flagged_only: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Paginated raw-vs-normalised records with source location and transformation status."""
    p = owned_project(db, user, project_id)
    e, m, ds = B.require_market(user, p)
    recs = ds['bids'] if level == 'bid' else ds['auctions']
    if auction_id: recs = [r for r in recs if str((r.get('auction_id') or {}).get('original')) == auction_id]
    if bidder: recs = [r for r in recs if bidder.lower() in str((r.get('bidder') or {}).get('original') or '').lower()]
    def flags(r):
        f = [k for k, v in r.items() if isinstance(v, dict) and (v.get('transformation') or v.get('pending') or v.get('implausible') or v.get('ambiguous') or v.get('foreign_currency'))]
        if r.get('_dropped'): f.append('dropped_duplicate')
        if r.get('_pending_duplicate'): f.append('duplicate_pending')
        return f
    if flagged_only: recs = [r for r in recs if flags(r)]
    page = recs[offset:offset + limit]
    out = []
    for r in page:
        fields = {k: {'original': v.get('original'), 'value': v.get('value'), 'transformation': v.get('transformation'), 'pending': v.get('pending'),
                      'implausible': v.get('implausible'), 'ambiguous': v.get('ambiguous'), 'display': v.get('display')}
                  for k, v in r.items() if isinstance(v, dict) and k != '_ref'}
        out.append({'source': r['_ref'], 'fields': fields, 'flags': flags(r)})
    return {'level': level, 'total': len(recs), 'offset': offset, 'limit': limit, 'records': out}


@market.get('/auctions/{auction_id}')
def market_auction(project_id: str, auction_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from app.market.comparables import stacks
    p = owned_project(db, user, project_id)
    e, m, ds = B.require_market(user, p)
    st = stacks(ds).get(auction_id)
    a = next((x for x in ds['auctions'] if str(x['auction_id']['original']) == auction_id), None)
    if st is None and a is None: raise not_found('Auction')
    return {'auction': a, 'bids': st or []}


# ============================================================ bid
class SettingsIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    capacity_mw: float | None = Field(None, gt=0, le=100000)
    target_equity_irr: float | None = Field(None, gt=-1, lt=1)
    min_dscr_covenant: float | None = Field(None, gt=0, le=10)
    competitiveness_threshold: float | None = Field(None, gt=0, le=1)
    min_comparables: int | None = Field(None, ge=1, le=500)
    tie_policy: Literal['conditional', 'lose', 'win'] | None = None
    capacity_mode: Literal['historical', 'current'] | None = None
    market_shift: float | None = Field(None, ge=-2, le=2)
    grid: dict | None = None
    view: Literal['original', 'corrected'] | None = None
    alternative_capacities: list[float] | None = Field(None, max_length=3)
    allocation_counts_as: Literal['any', 'full', 'min_share'] | None = None
    min_allocation_share: float | None = Field(None, gt=0, le=1)
    optional_partial_policy: Literal['accept', 'refuse_if_below_target'] | None = None
    partial_feasibility_required: bool | None = None
    breakeven_search: bool | None = None


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    net_worth_inr: float | None = Field(None, ge=0)


class AuctionBidIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(min_length=1, max_length=40)
    final_tariff: float = Field(gt=0, le=100)
    capacity_mw: float = Field(gt=0, le=100000)
    first_round_tariff: float | None = Field(None, gt=0, le=100)
    timestamp: float | None = None
    ours: bool = False


class AuctionCheckIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    bids: list[AuctionBidIn] = Field(min_length=1, max_length=200)
    tender_capacity_mw: float | None = Field(None, gt=0, le=100000)
    tie_policy: Literal['conditional', 'lose', 'win'] = 'conditional'


@bid.get('/settings')
def get_settings_(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    return {'settings': B.settings(p), 'profile': B.profile(p)}


@bid.put('/settings')
def put_settings(project_id: str, body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    if body.grid is not None:
        g = body.grid
        try:
            lo, hi = float(g['from']), float(g['to']); stp = float(g.get('step') or 0.01)
        except (KeyError, TypeError, ValueError):
            raise AppError(ErrorCode.INVALID_REQUEST, 'grid needs numeric from, to and optional step.', 422)
        if not (0 < lo < hi <= 100) or stp < 0.0001 or (hi - lo) / stp > 400: raise AppError(ErrorCode.INVALID_REQUEST, 'Invalid tariff grid.', 422)
    upd = {k: v for k, v in body.model_dump().items() if v is not None or k in body.model_fields_set}
    kb.update_section(p.id, 'bid', None, lambda b, _p: b.setdefault('settings', {}).update(upd))
    return get_settings_(project_id, user, db)


@bid.put('/profile')
def put_profile(project_id: str, body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    kb.update_section(p.id, 'bid', None, lambda b, _p: b.setdefault('profile', {}).update(body.model_dump()))
    return get_settings_(project_id, user, db)


@bid.get('/readiness')
def readiness(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    pf = B.preflight(user, p)
    return {'ready': not pf['blockers'], 'blockers': pf['blockers'], 'settings': pf['settings'], 'evidence': pf['evidence'], 'grid': pf.get('grid'),
            'comparable_n': pf.get('comparable_n')}


@bid.post('/simulations', status_code=202)
def simulate(project_id: str, request: Request, body: SettingsIn | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    out = B.submit_simulation(db, request.app.state.runs, user, p, body.model_dump(exclude_none=True) if body else None)
    if out['blocked']:
        raise AppError(ErrorCode.INTERPRETATION_REQUIRED if any(b['code'] == 'INTERPRETATION_REQUIRED' for b in out['blockers']) else ErrorCode.CONFLICT,
                       'The bid simulation is blocked.', 409, {'recommendation': out['recommendation'], 'blockers': out['blockers']})
    return out['run']


@bid.get('/simulations/latest')
def latest(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    b = kb.get_section(p, 'bid') or {}
    rid = b.get('latest_run_id')
    if not rid: return {'status': 'none', 'history': []}
    r = owned_run(db, user, project_id, rid)
    pf = B.preflight(user, p)
    fresh = bool(pf['params']) and pf['params']['fingerprint'] == (r.input_snapshot.get('params') or {}).get('fingerprint')
    return {'status': r.status, 'run_id': r.id, 'results': r.results, 'error': r.error, 'created_at': r.created_at.isoformat(),
            'up_to_date': fresh, 'history': [{k: h[k] for k in ('run_id', 'at', 'capacity_mw', 'tie_policy')} | {'outcome': h['recommendation']['outcome']}
                                             for h in b.get('simulations', [])][-10:]}


@bid.post('/auction-check')
def auction_check(project_id: str, body: AuctionCheckIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Run the deterministic auction engine on an explicit set of bids under the current tender rules (with execution trace)."""
    from decimal import Decimal
    from app.auction.engine import Bid, allocate, our_outcome
    p = owned_project(db, user, project_id)
    e, t = B.require_tender(p)
    rules = dict(t['rules'])
    if body.tender_capacity_mw: rules['tender_capacity_mw'] = body.tender_capacity_mw
    crit = [f for f in rules.get('unresolved', []) if f in ('price_band_rounding', 'partial_award_step_mw', 'min_award_mw', 'price_band_pct', 'effective_capacity_factor')]
    if crit: raise AppError(ErrorCode.INTERPRETATION_REQUIRED, f'Confirm the tender interpretations for: {", ".join(crit)}.', 409, {'unresolved': crit})
    if rules.get('tender_capacity_mw') is None: raise AppError(ErrorCode.MAPPING_MISSING, 'The tendered capacity is unknown.', 409)
    bids = [Bid(id=b.id, final_tariff=Decimal(str(b.final_tariff)), capacity_mw=Decimal(str(b.capacity_mw)),
                first_round_tariff=Decimal(str(b.first_round_tariff)) if b.first_round_tariff else None, timestamp=b.timestamp, ours=b.ours, label=b.id) for b in body.bids]
    if len({b.id for b in bids}) != len(bids): raise AppError(ErrorCode.INVALID_REQUEST, 'Bid ids must be unique.', 422)
    ours = [b for b in bids if b.ours]
    if len(ours) > 1: raise AppError(ErrorCode.INVALID_REQUEST, 'At most one bid can be marked as ours.', 422)
    res = our_outcome(bids, rules, body.tie_policy) if ours else allocate(bids, rules, 'last')
    return {'rules_used': {k: v for k, v in rules.items() if k != 'sources'}, 'result': res}
