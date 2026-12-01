"""Workbook intelligence API: analysis, structure inspection, dependencies, health, baseline, mappings, scenarios,
batch scenarios, goal seek, corrections and original-vs-corrected comparison. Every route is ownership-scoped through
the authenticated user and the exact source version. Calculations run as background runs; no paths or commands exposed."""
import math, uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.runs import out as run_out
from app.auth.deps import current_user
from app.calc.libreoffice import engine_state
from app.contracts.models import CONTRACT_VERSION, CorrectionPatch, ErrorCode, SourceReference
from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.db.models import Run, User
from app.db.session import get_db
from app.services.projects import owned_project
from app.workbook import kb, patching
from app.workbook.graph import Graph
from app.workbook.refs import key as mk, num2col, parse_key, parse_range_text

from app.workbook.service import (InputValue, _baseline_verification, _calc_gate, _canon, _common, _entry, _graph, _patches,
                                   _resolve, _same, _snapshot_extra, _source_snapshot, _structure, _submit, _timeout,
                                   _validate_inputs, _validate_outputs)

router = APIRouter(prefix='/projects/{project_id}/workbooks/{source_id}', tags=['workbooks'])


# ------------------------------------------------------------------ models
class ScenarioIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    inputs: dict[str, InputValue] = Field(max_length=50)
    outputs: list[str] = Field(min_length=1, max_length=50)
    view: Literal['original', 'corrected'] = 'original'
    timeout_s: float | None = Field(None, gt=0, le=600)


class BatchItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(min_length=1, max_length=40)
    inputs: dict[str, InputValue] = Field(max_length=50)


class BatchIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scenarios: list[BatchItem] = Field(min_length=1)
    outputs: list[str] = Field(min_length=1, max_length=50)
    view: Literal['original', 'corrected'] = 'original'
    timeout_s: float | None = Field(None, gt=0, le=600)


class GoalSeekIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    input: str
    output: str
    target: float
    lower: float
    upper: float
    tolerance: float = Field(1e-6, gt=0)
    max_iterations: int = Field(60, ge=5, le=200)
    timeout_s: float | None = Field(None, gt=0, le=600)
    view: Literal['original', 'corrected'] = 'original'


class MappingIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['input', 'output']
    cell: str
    label: str | None = Field(None, max_length=200)
    concept: str | None = Field(None, max_length=80)
    remove: bool = False


class CorrectionIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    cell: str
    kind: Literal['value', 'formula']
    proposed: float | str
    expected_original: float | str
    reason: str = Field(min_length=3, max_length=1000)
    issue_id: str | None = None


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decision: Literal['approve', 'reject', 'revert']


class CompareIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    outputs: list[str] = Field(min_length=1, max_length=50)
    inputs: dict[str, InputValue] = Field(default_factory=dict, max_length=50)
    timeout_s: float | None = Field(None, gt=0, le=600)


# ------------------------------------------------------------------ analysis & inspection
@router.post('/analysis', status_code=202)
def start_analysis(project_id: str, source_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id)
    s = get_settings()
    kb.update(p.id, sid, lambda w, _p: w.update(status='analyzing'))
    return _submit(db, request, p, 'workbook_analysis', {'source': _source_snapshot(e), 'params': {'limits': {
        'max_sheet_xml_bytes': s.wb_max_sheet_xml_mb * 1e6, 'max_sheets': s.wb_max_sheets, 'max_cells': s.wb_max_cells, 'max_formulas': s.wb_max_formulas}}})


@router.get('')
def summary(project_id: str, source_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id)
    w = kb.get(p, sid) or {'status': 'not_analyzed', 'source_id': sid}
    w = dict(w); w['issues_preview'] = (w.pop('issues', None) or [])[:20]
    if w.get('baseline'): w['baseline'] = {k: v for k, v in w['baseline'].items() if k != 'issues'} | {'display_verification': _baseline_verification(w)}
    w['calculation'] = {'eligible': e.get('calculation_eligible') is not False and 'baseline' not in (w.get('blocked_operations') or []),
                        'engine_available': bool(engine_state().get('available')), 'active_version': e['active']}
    return w


@router.get('/sheets')
def sheets(project_id: str, source_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id)
    return _entry(p, sid)['summary']['sheets']


@router.get('/cells')
def cells(project_id: str, source_id: str, sheet: str, range: str = Query('A1:L40', max_length=20),
          user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); _entry(p, sid)
    s = _structure(user, p, sid)
    if sheet not in {x['name'] for x in s['sheets']}: raise not_found('Sheet')
    try: r1, c1, r2, c2 = parse_range_text(range)
    except Exception: raise AppError(ErrorCode.INVALID_REQUEST, 'Invalid range.', 422)
    if (r2 - r1 + 1) * (c2 - c1 + 1) > 2500: raise AppError(ErrorCode.LIMIT_EXCEEDED, 'At most 2,500 cells per request.', 422)
    out = []
    for r in range_(r1, r2):
        for c in range_(c1, c2):
            k = mk(sheet, r, c); rec = s['cells'].get(k)
            if rec: out.append({'cell': f'{num2col(c)}{r}', **{x: rec[x] for x in ('v', 'f', 'c', 'nf', 'nk', 'cm') if x in rec}})
    return {'sheet': sheet, 'range': range, 'cells': out}


def range_(a, b):
    return range(a, b + 1)


@router.get('/dependencies')
def dependencies(project_id: str, source_id: str, cell: str, direction: Literal['precedents', 'dependents', 'leaf_inputs'] = 'precedents',
                 depth: int = Query(1, ge=1, le=20), user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); _entry(p, sid)
    s = _structure(user, p, sid); g = _graph(user, p, sid); k = _canon(cell, s)
    if direction == 'leaf_inputs': items = [{'cell': x, 'value': s['cells'][x].get('v')} for x in g.leaf_inputs(k)]
    else: items = (g.precedents if direction == 'precedents' else g.dependents)(k, depth)
    return {'cell': k, 'direction': direction, 'depth': depth, 'items': items[:2000], 'truncated': len(items) > 2000, 'coverage': g.coverage}


@router.get('/dependencies/path')
def dep_path(project_id: str, source_id: str, source_cell: str = Query(..., alias='from'), target_cell: str = Query(..., alias='to'),
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); _entry(p, sid)
    s = _structure(user, p, sid); g = _graph(user, p, sid)
    return {'path': g.path(_canon(source_cell, s), _canon(target_cell, s)), 'coverage': g.coverage}


@router.get('/issues')
def issues(project_id: str, source_id: str, severity: str | None = None, offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); w = _entry(p, sid)
    sem = w.get('semantic') or {}
    all_ = (list(w.get('issues', [])) + list((w.get('baseline') or {}).get('issues', [])) + list(sem.get('note_findings', []))
            + list(sem.get('methodology_findings', [])))
    if severity: all_ = [i for i in all_ if i['severity'] == severity]
    return {'total': len(all_), 'offset': offset, 'items': all_[offset:offset + limit]}


# ------------------------------------------------------------------ baseline & mappings
@router.post('/baseline', status_code=202)
def start_baseline(project_id: str, source_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); w = _entry(p, sid)
    _calc_gate(p, e, w, need_baseline=False)
    return _submit(db, request, p, 'baseline', {'source': _source_snapshot(e), 'params': {
        'timeout_s': _timeout(None), 'engine_version': engine_state().get('version')}})


@router.get('/baseline/values')
def baseline_values(project_id: str, source_id: str, cells: str = Query(..., max_length=8000), user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    """Fresh (recalculated) vs saved value and verification status for up to 200 cells, with provenance."""
    p, e, sid = _resolve(db, user, project_id, source_id); w = _entry(p, sid)
    if not w.get('baseline'): raise AppError(ErrorCode.CONFLICT, 'Run a baseline recalculation first.', 409)
    s = _structure(user, p, sid)
    ks = [_canon(x, s) for x in cells.split(',') if x.strip()][:200]
    d = kb.analysis_dir(user.id, p.id, sid) / 'baseline.json'
    import json as _json
    data = _json.loads(d.read_text())
    ack = w['baseline'].get('acknowledged')
    out = []
    for k in ks:
        v = data['verification'].get(k)
        out.append({'cell': k, 'fresh': data['fresh'].get(k), 'saved': s['cells'].get(k, {}).get('c'), 'formula': s['cells'].get(k, {}).get('f'),
                    'verification': ('acknowledged_unverified' if v == 'recalculated_cache_mismatch' and ack else v),
                    'engine': w['baseline'].get('engine'), 'baseline_run_id': w['baseline']['run_id']})
    return {'values': out}


@router.post('/baseline/acknowledge')
def acknowledge(project_id: str, source_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); w = _entry(p, sid)
    if not w.get('baseline'): raise AppError(ErrorCode.CONFLICT, 'No baseline to acknowledge.', 409)
    def fn(x, _p):
        x['baseline']['acknowledged'] = True; x['baseline']['acknowledged_by'] = user.id
        x['baseline']['acknowledged_at'] = datetime.now(timezone.utc).isoformat()
    w = kb.update(p.id, sid, fn)
    return {'verification': w['baseline']['verification'], 'display_verification': _baseline_verification(w),
            'note': 'Acknowledged discrepancies remain unverified; acknowledgement is not verification.'}


@router.post('/mappings')
def mapping(project_id: str, source_id: str, body: MappingIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); _entry(p, sid)
    s = _structure(user, p, sid); g = _graph(user, p, sid); k = _canon(body.cell, s)
    rec = s['cells'].get(k)
    if not body.remove:
        if rec is None: raise AppError(ErrorCode.INVALID_REQUEST, f'{k} is empty.', 422)
        if body.kind == 'input' and ('f' in rec or 'v' not in rec):
            raise AppError(ErrorCode.INPUT_NOT_EDITABLE, f'{k} is a formula, not an input.', 422)
        if body.kind == 'output' and not rec.get('f'):
            raise AppError(ErrorCode.INVALID_REQUEST, f'{k} is not a formula cell.', 422)
    def fn(w, _p):
        bucket = w.setdefault('mappings', {'inputs': {}, 'outputs': {}})[body.kind + 's']
        if body.remove: bucket.pop(k, None); return
        bucket[k] = {'cell': k, 'label': body.label, 'concept': body.concept, 'status': 'confirmed', 'confirmed_by': user.id,
                     'confirmed_at': datetime.now(timezone.utc).isoformat(), 'dependents': len(g.dep.get(k, ())),
                     **({'stored_value': rec.get('v')} if rec and 'v' in rec else {})}
    return kb.update(p.id, sid, fn)['mappings']


# ------------------------------------------------------------------ scenarios & goal seek
@router.post('/scenarios', status_code=202)
def scenario(project_id: str, source_id: str, body: ScenarioIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return batch(project_id, source_id, BatchIn(scenarios=[BatchItem(id='scenario', inputs=body.inputs)], outputs=body.outputs, view=body.view,
                                                timeout_s=body.timeout_s), request, user, db)


@router.post('/scenarios/batch', status_code=202)
def batch(project_id: str, source_id: str, body: BatchIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if len(body.scenarios) > get_settings().scenario_max_batch:
        raise AppError(ErrorCode.LIMIT_EXCEEDED, f'At most {get_settings().scenario_max_batch} scenarios per batch.', 422)
    if len({x.id for x in body.scenarios}) != len(body.scenarios): raise AppError(ErrorCode.INVALID_REQUEST, 'Scenario ids must be unique.', 422)
    p, e, sid, w, s, pv, pf, ids = _common(db, user, project_id, source_id, body.view)
    outs = _validate_outputs(body.outputs, s)
    scs = []
    for it in body.scenarios:
        ins = _validate_inputs(it.inputs, s, w)
        clash = set(ins) & (set(pv) | set(pf))
        if clash: raise AppError(ErrorCode.CONFLICT, f'{sorted(clash)[0]} is both a scenario input and a correction target.', 409)
        scs.append({'id': it.id, 'inputs': ins})
    return _submit(db, request, p, 'scenario_batch', {'source': _source_snapshot(e), 'params': {
        'scenarios': scs, 'outputs': outs, 'timeout_s': _timeout(body.timeout_s), **_snapshot_extra(user, p, sid, w, outs, pv, pf, ids, body.view)}})


@router.post('/goal-seek', status_code=202)
def goal_seek(project_id: str, source_id: str, body: GoalSeekIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not (math.isfinite(body.lower) and math.isfinite(body.upper) and body.lower < body.upper and math.isfinite(body.target)):
        raise AppError(ErrorCode.INVALID_REQUEST, 'Bounds must be finite with lower < upper.', 422)
    p, e, sid, w, s, pv, pf, ids = _common(db, user, project_id, source_id, body.view)
    k_in = list(_validate_inputs({body.input: InputValue(value=body.lower)}, s, w))[0]
    k_out = _validate_outputs([body.output], s)[0]
    if k_in in pv or k_in in pf: raise AppError(ErrorCode.CONFLICT, 'The goal-seek input is a correction target.', 409)
    return _submit(db, request, p, 'goal_seek', {'source': _source_snapshot(e), 'params': {
        'input': k_in, 'output': k_out, 'target': body.target, 'lower': body.lower, 'upper': body.upper, 'tolerance': body.tolerance,
        'max_iterations': body.max_iterations, 'timeout_s': _timeout(body.timeout_s), **_snapshot_extra(user, p, sid, w, [k_out], pv, pf, ids, body.view)}})


# ------------------------------------------------------------------ corrections
@router.post('/corrections', status_code=201)
def propose(project_id: str, source_id: str, body: CorrectionIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); w = _entry(p, sid)
    s = _structure(user, p, sid); k = _canon(body.cell, s)
    rec = s['cells'].get(k)
    if rec is None: raise AppError(ErrorCode.INVALID_REQUEST, f'{k} is empty; corrections can only replace existing cells.', 422)
    current = rec.get('f') if rec.get('f') else rec.get('v')
    if not _same(current, body.expected_original):
        raise AppError(ErrorCode.CONFLICT, f'{k} no longer matches the expected original content.', 409, {'current': current})
    proposed = body.proposed
    if body.kind == 'formula':
        if not isinstance(proposed, str): raise AppError(ErrorCode.INVALID_REQUEST, 'A formula correction needs formula text.', 422)
        names = {n['name'].upper() for n in s.get('defined_names', [])}
        try: proposed = patching.validate_formula(proposed, {x['name'] for x in s['sheets']}, names)
        except patching.PatchError as ex: raise AppError(ErrorCode.INVALID_REQUEST, f'Unsafe or invalid formula: {ex}.', 422)
    elif isinstance(proposed, str) and proposed.startswith('='):
        raise AppError(ErrorCode.INVALID_REQUEST, 'Use kind="formula" for formulas.', 422)
    sh, r, c = parse_key(k)
    patch = CorrectionPatch(id=uuid.uuid4(), project_id=uuid.UUID(p.id),
                            issue_id=uuid.UUID(body.issue_id) if body.issue_id else None,
                            reference=SourceReference(source_id=uuid.UUID(sid), ref_type='cell', sheet=sh, cell=f'{num2col(c)}{r}',
                                                      excerpt=str(current)[:300], extractor='user-correction@1'),
                            kind=body.kind, original=current, proposed=proposed, reason=body.reason, status='proposed', applied=False,
                            created_by=uuid.UUID(user.id), created_at=datetime.now(timezone.utc))
    item = {'patch': patch.model_dump(mode='json'), 'precondition': current, 'source_sha256': e['document']['sha256']}
    kb.update(p.id, sid, lambda x, _p: x.setdefault('corrections', []).append(item))
    _audit(db, p, 'proposed', item)
    return item


TRANSITIONS = {'approve': ('proposed', 'approved', True), 'reject': ('proposed', 'rejected', False), 'revert': ('approved', 'reverted', False)}


@router.post('/corrections/{correction_id}/decision')
def decide(project_id: str, source_id: str, correction_id: str, body: DecisionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); _entry(p, sid)
    frm, to, applied = TRANSITIONS[body.decision]
    result = {}
    def fn(w, _p):
        it = next((c for c in w.get('corrections', []) if c['patch']['id'] == correction_id), None)
        if it is None: raise not_found('Correction')
        if it['patch']['status'] != frm:
            raise AppError(ErrorCode.CONFLICT, f'Cannot {body.decision} a correction that is {it["patch"]["status"]}.', 409)
        now = datetime.now(timezone.utc).isoformat()
        it['patch'].update(status=to, applied=applied, decided_by=user.id, decided_at=now, **({'reverted_at': now} if to == 'reverted' else {}))
        CorrectionPatch.model_validate(it['patch'])
        result.update(it)
    kb.update(p.id, sid, fn)
    _audit(db, p, body.decision, result)
    return result


def _audit(db, p, action, item):
    db.add(Run(project_id=p.id, type='correction_event', status='succeeded', execution_metadata={},
               input_snapshot={'action': action, 'correction_id': item['patch']['id'], 'cell': item['patch']['reference'],
                               'proposed': item['patch']['proposed'], 'contract_version': CONTRACT_VERSION}, results={'status': item['patch']['status']}))
    db.commit()


@router.post('/compare', status_code=202)
def compare(project_id: str, source_id: str, body: CompareIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid, w, s, pv, pf, ids = _common(db, user, project_id, source_id, 'corrected')
    outs = _validate_outputs(body.outputs, s); ins = _validate_inputs(body.inputs, s, w)
    patched = set(pv) | set(pf)
    remaining = [{'id': i['id'], 'category': i['category'], 'description': i['description']} for i in w.get('issues', [])
                 if not any(f"{r['sheet']}!{r['cell']}" in patched for r in i['references'])][:50]
    return _submit(db, request, p, 'correction_compare', {'source': _source_snapshot(e), 'params': {
        'inputs': ins, 'outputs': outs, 'timeout_s': _timeout(body.timeout_s), 'remaining_warnings': remaining,
        **_snapshot_extra(user, p, sid, w, outs, pv, pf, ids, 'corrected')}})


# ------------------------------------------------------------------ semantic analysis
class SemanticIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    force: bool = False
    use_ai: bool = True


@router.post('/semantic', status_code=202)
def start_semantic(project_id: str, source_id: str, request: Request, body: SemanticIn | None = None, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    body = body or SemanticIn()
    p, e, sid = _resolve(db, user, project_id, source_id); w = _entry(p, sid)
    sem = w.get('semantic') or {}
    if sem.get('status') == 'analyzed' and not body.force:
        return {'cached': True, 'semantic_run_id': sem.get('run_id'), 'note': 'Semantic analysis already exists for this source version; pass force=true to rerun.'}
    s = get_settings()
    secrets, llm_meta = None, None
    if body.use_ai and s.semantic_use_llm:
        from app.llm import LLMError
        from app.llm.settings_store import server_config
        try:
            cfg = server_config()
        except LLMError:
            cfg = None
        if cfg is not None:
            secrets = {'llm_config': dict(cfg.__dict__), 'llm_caps': None, 'llm_pricing': None}
            llm_meta = cfg.public()
    gs = [h for h in w.get('scenario_history', []) if h.get('type') == 'goal_seek']
    return _submit(db, request, p, 'semantic_analysis', {'source': _source_snapshot(e), 'params': {
        'decisions': sem.get('decisions', {}), 'goal_seek_history': gs, 'use_llm': secrets is not None, 'llm': llm_meta}}, secrets)


@router.get('/semantic')
def get_semantic(project_id: str, source_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); w = kb.get(p, sid) or {}
    sem = w.get('semantic')
    if not sem: return {'status': 'not_analyzed'}
    return {k: v for k, v in sem.items() if k != 'note_claims'} | {'mappings': w.get('mappings', {})}


class ConceptDecisionIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['confirm', 'reject', 'not_present', 'reset']
    cell: str | None = None


@router.post('/semantic/concepts/{concept_id}')
def decide_concept(project_id: str, source_id: str, concept_id: str, body: ConceptDecisionIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    from app.semantic.catalog import BY_ID
    from app.semantic.discovery import Discovery
    p, e, sid = _resolve(db, user, project_id, source_id); w = _entry(p, sid)
    if not (w.get('semantic') or {}).get('concepts'): raise AppError(ErrorCode.MAPPING_MISSING, 'Run semantic analysis first.', 409)
    if concept_id not in BY_ID: raise not_found('Concept')
    s = _structure(user, p, sid); g = _graph(user, p, sid); concept = BY_ID[concept_id]
    sel = None
    if body.action == 'confirm':
        if not body.cell: raise AppError(ErrorCode.INVALID_REQUEST, 'Choose a cell to confirm.', 422)
        k = _canon(body.cell, s); rec = s['cells'].get(k)
        if rec is None: raise AppError(ErrorCode.INVALID_REQUEST, f'{k} is empty.', 422)
        if concept.role == 'output' and not rec.get('f'):
            raise AppError(ErrorCode.INVALID_REQUEST, f'{concept.name} is a calculated result: {k} must be a formula (a constant could be a target).', 422)
        if concept.role == 'input' and 'v' in rec and not isinstance(rec['v'], (int, float)):
            raise AppError(ErrorCode.INVALID_REQUEST, f'{k} is not numeric.', 422)
        cands = w['semantic']['concepts'][concept_id].get('alternatives', [])
        sel = next((c for c in cands if c['cell'] == k), None)
        if sel is None:
            d = Discovery(s, g, w.get('issues', []), kb.baseline_values(user.id, p.id, sid), sid)
            sel = d.score(concept, k, d.context(k)) or {}
            if 'reject' in sel: raise AppError(ErrorCode.INVALID_REQUEST, sel['reject'], 422)
            sel = sel or {'cell': k, 'value': rec.get('v', rec.get('c')), 'formula': rec.get('f'), 'evidence': ['selected by user'], 'flags': [],
                          'classification': d.classify(k), 'normalized': {'value': None, 'status': 'not_needed'}}
            sel['evidence'] = list(sel.get('evidence', [])) + ['selected by user (not among discovered candidates)']
    def fn(x, _p):
        sem = x['semantic']; c = sem['concepts'][concept_id]; dec = sem.setdefault('decisions', {})
        if body.action == 'reset':
            dec.pop(concept_id, None); c['status'] = 'needs_confirmation'; c['selected'] = None
            c['reasons'] = ['decision reset by user']
        else:
            status = {'confirm': 'confirmed', 'reject': 'rejected', 'not_present': 'not_present'}[body.action]
            dec[concept_id] = {'status': status, 'cell': sel['cell'] if sel else None, 'selected': sel, 'decided_by': user.id,
                               'decided_at': datetime.now(timezone.utc).isoformat()}
            c.update(status=status, selected=sel if status == 'confirmed' else None, decided_by=user.id, reasons=['user decision'])
        dd = Discovery(s, g, [], None, sid); dd._relationships(sem['concepts'])
        kb.sync_semantic_mappings(x)
    w = kb.update(p.id, sid, fn)
    return {'concept': w['semantic']['concepts'][concept_id], 'mappings': w['mappings']}


# ------------------------------------------------------------------ grouped corrections
class GroupPatchIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    cell: str
    kind: Literal['value', 'formula']
    proposed: float | str
    expected_original: float | str


class GroupIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=3, max_length=200)
    explanation: str = Field(min_length=3, max_length=4000)
    patches: list[GroupPatchIn] = Field(min_length=1, max_length=500)
    issue_ids: list[str] = Field(default_factory=list, max_length=50)


def build_group(user_id, p, e, sid, s, body: GroupIn, proposed_via: dict) -> dict:
    """Validate every patch; any failure rejects the whole group (nothing stored)."""
    seen, items, errors = set(), [], []
    names = {n['name'].upper() for n in s.get('defined_names', [])}; sheets = {x['name'] for x in s['sheets']}
    for i, ptc in enumerate(body.patches):
        try:
            k = _canon(ptc.cell, s)
        except AppError as ex:
            errors.append({'index': i, 'cell': ptc.cell, 'error': ex.message}); continue
        if k in seen: errors.append({'index': i, 'cell': k, 'error': 'conflicting patches: the same cell appears twice in the group'}); continue
        seen.add(k)
        rec = s['cells'].get(k)
        if rec is None: errors.append({'index': i, 'cell': k, 'error': 'cell is empty; corrections can only replace existing cells'}); continue
        current = rec.get('f') if rec.get('f') else rec.get('v')
        if not _same(current, ptc.expected_original):
            errors.append({'index': i, 'cell': k, 'error': 'precondition failed: cell no longer matches the expected original', 'current': current}); continue
        proposed = ptc.proposed
        if ptc.kind == 'formula':
            if not isinstance(proposed, str): errors.append({'index': i, 'cell': k, 'error': 'formula text required'}); continue
            try: proposed = patching.validate_formula(proposed, sheets, names)
            except patching.PatchError as ex: errors.append({'index': i, 'cell': k, 'error': f'unsafe or invalid formula: {ex}'}); continue
        elif isinstance(proposed, str) and proposed.startswith('='):
            errors.append({'index': i, 'cell': k, 'error': 'use kind="formula" for formulas'}); continue
        sh, r, c = parse_key(k)
        patch = CorrectionPatch(id=uuid.uuid4(), project_id=uuid.UUID(p.id), reference=SourceReference(
            source_id=uuid.UUID(sid), ref_type='cell', sheet=sh, cell=f'{num2col(c)}{r}', excerpt=str(current)[:300], extractor='correction-group@1'),
            kind=ptc.kind, original=current, proposed=proposed, reason=body.title, status='proposed', applied=False,
            created_by=uuid.UUID(user_id), created_at=datetime.now(timezone.utc))
        items.append({'patch': patch.model_dump(mode='json'), 'precondition': current, 'source_sha256': e['document']['sha256']})
    if errors:
        raise AppError(ErrorCode.INVALID_REQUEST, f'The correction group was rejected: {len(errors)} patch(es) failed validation. Nothing was stored.', 422,
                       {'errors': errors[:50]})
    return {'group_id': uuid.uuid4().hex, 'title': body.title, 'explanation': body.explanation, 'issue_ids': body.issue_ids, 'status': 'proposed',
            'proposed_via': proposed_via, 'created_at': datetime.now(timezone.utc).isoformat(), 'source_sha256': e['document']['sha256'], 'patches': items}


@router.post('/correction-groups', status_code=201)
def propose_group(project_id: str, source_id: str, body: GroupIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); w = _entry(p, sid)
    g = build_group(user.id, p, e, sid, _structure(user, p, sid), body, {'kind': 'user', 'user_id': user.id})
    kb.update(p.id, sid, lambda x, _p: x.setdefault('correction_groups', []).append(g))
    _group_audit(db, p, 'group_proposed', g)
    return g


GROUP_TRANSITIONS = {'approve': ('proposed', 'approved'), 'reject': ('proposed', 'rejected'), 'revoke': ('approved', 'revoked')}


class GroupDecisionIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decision: Literal['approve', 'reject', 'revoke']


@router.post('/correction-groups/{group_id}/decision')
def decide_group(project_id: str, source_id: str, group_id: str, body: GroupDecisionIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """Human decision on the WHOLE group (atomic). The agent has no access to this endpoint's operation."""
    from app.workbook.service import approved_patch_items
    p, e, sid = _resolve(db, user, project_id, source_id); _entry(p, sid)
    frm, to = GROUP_TRANSITIONS[body.decision]; out = {}
    def fn(w, _p):
        g = next((g for g in w.get('correction_groups', []) if g['group_id'] == group_id), None)
        if g is None: raise not_found('Correction group')
        if g['status'] != frm: raise AppError(ErrorCode.CONFLICT, f'Cannot {body.decision} a group that is {g["status"]}.', 409)
        if g['source_sha256'] != e['document']['sha256']: raise AppError(ErrorCode.CONFLICT, 'The group was proposed for another source version.', 409)
        if to == 'approved':
            taken = {cell for cell, _, owner in approved_patch_items(w) if owner != group_id}
            mine = {f"{it['patch']['reference']['sheet']}!{it['patch']['reference']['cell']}" for it in g['patches']}
            clash = sorted(mine & taken)
            if clash: raise AppError(ErrorCode.CONFLICT, f'Conflicts with an already approved correction at {clash[0]}.', 409, {'cells': clash[:20]})
        now = datetime.now(timezone.utc).isoformat()
        g.update(status=to, decided_by=user.id, decided_at=now)
        for it in g['patches']:
            it['patch'].update(status={'approved': 'approved', 'rejected': 'rejected', 'revoked': 'reverted'}[to], applied=to == 'approved',
                               decided_by=user.id, decided_at=now, **({'reverted_at': now} if to == 'revoked' else {}))
            CorrectionPatch.model_validate(it['patch'])
        out.update(g)
    kb.update(p.id, sid, fn)
    _group_audit(db, p, f'group_{to}', out)
    return out


@router.post('/correction-groups/{group_id}/preview', status_code=202)
def preview_group(project_id: str, source_id: str, group_id: str, body: CompareIn, request: Request, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    """Impact of a group WITHOUT approving it: original vs (original + this group's patches), on isolated copies."""
    p, e, sid, w, s, pv, pf, ids = _common(db, user, project_id, source_id, 'preview', preview_group=group_id)
    outs = _validate_outputs(body.outputs, s); ins = _validate_inputs(body.inputs, s, w)
    return _submit(db, request, p, 'correction_compare', {'source': _source_snapshot(e), 'params': {
        'inputs': ins, 'outputs': outs, 'timeout_s': _timeout(body.timeout_s), 'remaining_warnings': [], 'preview_of_unapproved_group': group_id,
        **_snapshot_extra(user, p, sid, w, outs, pv, pf, ids, 'preview')}})


def _group_audit(db, p, action, g):
    db.add(Run(project_id=p.id, type='correction_event', status='succeeded', execution_metadata={},
               input_snapshot={'action': action, 'group_id': g['group_id'], 'patch_count': len(g['patches']),
                               'patch_ids': [it['patch']['id'] for it in g['patches']], 'proposed_via': g.get('proposed_via'),
                               'contract_version': CONTRACT_VERSION}, results={'status': g['status']}))
    db.commit()
