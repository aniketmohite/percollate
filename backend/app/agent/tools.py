"""Typed, restricted agent tools. Each tool validates its input (pydantic) and runs through the same service layer as the
HTTP API, so ownership, source-version pinning, calculation eligibility, mapping status and approval rules are enforced
by the application - never by the LLM. No filesystem, shell, database, code execution or approval capability exists.
"""
import json, math, re, time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.contracts.models import ErrorCode
from app.core.errors import AppError
from app.db.models import Project, Run, User
from app.db.session import get_sessionmaker
from app.semantic.catalog import BY_ID
from app.workbook import kb, service as svc
from app.workbook.refs import key as mk, num2col, parse_key, parse_range_text
from app.workbook.xmlread import is_error

MAX_RESULT_CHARS = 12_000


class ToolError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message); self.code, self.message, self.details = code, message, details or {}


class ToolContext:
    """Per agent run: the authenticated user, the project and the exact source version pinned at the start."""

    def __init__(self, user_id: str, project_id: str, source_id: str | None, sha256: str | None, runs, deadline: float, agent_run_id: str,
                 pins: dict | None = None):
        self.user_id, self.project_id, self.source_id, self.sha256 = user_id, project_id, source_id, sha256
        self.runs, self.deadline, self.agent_run_id = runs, deadline, agent_run_id
        self.pins = pins or {}                  # tender / market source versions pinned when the question was asked
        self.child_runs: list[str] = []; self.proposals: list[str] = []; self.withheld: list[str] = []

    def load_project(self):
        """Ownership-checked project view for tender/market/bid tools; refuses if a pinned source was replaced mid-run."""
        from app.services.projects import owned_project
        db = get_sessionmaker()()
        try:
            user = db.get(User, self.user_id)
            p = owned_project(db, user, self.project_id)
            for cat, pin in self.pins.items():
                e = next((x for x in (p.file_manifest or {}).get('sources', []) if x['category'] == cat and x.get('active')), None)
                if pin and (not e or e['document']['sha256'] != pin):
                    raise ToolError('CONFLICT', f'The {cat.replace("_", " ")} was replaced during this request. Ask the user to re-run the question.')
            return db, user, p
        except AppError as ex:
            db.close(); raise ToolError(ex.code.value if hasattr(ex.code, 'value') else str(ex.code), ex.message, ex.details)
        except Exception:
            db.close(); raise

    def load(self):
        """Fresh, ownership-checked view of the project + source; refuses if the source was replaced mid-run."""
        if not self.source_id:
            raise ToolError('MODEL_MISSING', 'No analysed financial model is part of this project; workbook tools are unavailable.')
        db = get_sessionmaker()()
        try:
            user = db.get(User, self.user_id)
            p, e, sid = svc._resolve(db, user, self.project_id, self.source_id)
            if e['document']['sha256'] != self.sha256 or not e['active']:
                raise ToolError('CONFLICT', 'The workbook was replaced during this request. Ask the user to re-run the question on the new version.')
            w = kb.get(p, sid) or {}
            return db, user, p, e, sid, w
        except AppError as ex:
            db.close(); raise ToolError(ex.code.value if hasattr(ex.code, 'value') else str(ex.code), ex.message, ex.details)
        except Exception:
            db.close(); raise

    def structure(self, user, p, sid):
        s, _ = kb.structure_for(user.id, p.id, sid)
        if s is None: raise ToolError('MAPPING_MISSING', 'The workbook has not been analysed yet.')
        return s


# ------------------------------------------------------------------ helpers
def _cell(s, ref: str) -> str:
    try:
        sh, r, c = parse_key(ref.strip())
    except Exception:
        raise ToolError('INVALID_REQUEST', f'"{ref}" is not a Sheet!A1 reference or a known concept id.')
    if sh not in {x['name'] for x in s['sheets']}:
        raise ToolError('INVALID_REQUEST', f'Worksheet "{sh}" does not exist. Use list_worksheets.')
    return mk(sh, r, c)


def resolve(w, s, ref: str, role: str | None = None) -> tuple[str, str | None]:
    """Concept id or cell -> (cell, concept). Ambiguous/missing concepts are refused with alternatives."""
    concepts = (w.get('semantic') or {}).get('concepts', {})
    if ref in BY_ID or ref in concepts:
        e = concepts.get(ref)
        if not e: raise ToolError('MAPPING_MISSING', f'Semantic analysis has not been run, so "{ref}" is unknown.')
        if e['status'] in ('auto_resolved', 'confirmed') and e.get('selected'):
            return e['selected']['cell'], ref
        alts = [{'cell': a['cell'], 'label': a['label'], 'value': a['value']} for a in e.get('alternatives', [])[:4]]
        if e['status'] == 'needs_confirmation':
            raise ToolError('MAPPING_AMBIGUOUS', f'{BY_ID[ref].name} needs user confirmation before use ({", ".join(e.get("reasons", []))}).', {'candidates': alts})
        raise ToolError('MAPPING_MISSING', f'No {BY_ID[ref].name} was identified in this workbook (status {e["status"]}). Do not substitute another number.',
                        {'candidates': alts})
    k = _cell(s, ref)
    if k not in s['cells']: raise ToolError('INVALID_REQUEST', f'{k} is empty.')
    return k, None


def _label(s, w, k):
    for e in ((w.get('semantic') or {}).get('concepts') or {}).values():
        sel = e.get('selected') or {}
        if sel.get('cell') == k: return sel.get('label') or BY_ID[e['concept']].name
    return None


def _wait(ctx: ToolContext, run_id: str) -> dict:
    ctx.child_runs.append(run_id)
    while time.time() < ctx.deadline:
        db = get_sessionmaker()()
        try:
            r = db.get(Run, run_id)
            if r.status not in ('pending', 'running'):
                return {'run_id': r.id, 'status': r.status, 'results': r.results, 'error': r.error}
        finally:
            db.close()
        time.sleep(0.3)
    raise ToolError('ENGINE_TIMEOUT', 'The calculation did not finish within the agent time limit.', {'run_id': run_id})


def _submit(ctx, db, p, run_type, snapshot):
    r = svc.submit_run(db, ctx.runs, p, run_type, {**snapshot, 'requested_by_agent_run': ctx.agent_run_id})
    return _wait(ctx, r.id)


def _inputs(ctx, s, w, spec: dict) -> dict:
    """Validate agent-supplied inputs incl. a units guard against percent/fraction confusion."""
    out = {}
    for ref, iv in spec.items():
        k, concept = resolve(w, s, ref, 'input')
        m = (w.get('mappings') or {}).get('inputs', {}).get(k)
        rep = (m or {}).get('representation')
        if isinstance(iv.value, (int, float)) and iv.representation == 'as_stored':
            if rep == 'percent_points' and abs(iv.value) < 1 and iv.value != 0:
                raise ToolError('UNIT_AMBIGUOUS', f'{k} stores percentages as whole numbers (e.g. 9.25 for 9.25%). '
                                f'{iv.value} would mean {iv.value}%. Pass the whole-number value or representation="percent_points".')
            if rep == 'fraction' and abs(iv.value) > 1:
                raise ToolError('UNIT_AMBIGUOUS', f'{k} stores percentages as fractions (e.g. 0.0925 for 9.25%). {iv.value} would mean {iv.value * 100}%.')
        out[k] = svc.InputValue(value=iv.value, representation=iv.representation)
    try:
        return svc._validate_inputs(out, s, w)
    except AppError as ex:
        raise ToolError(ex.code.value, ex.message, ex.details)


def _outputs(s, w, refs: list[str]) -> list[str]:
    ks = [resolve(w, s, r, 'output')[0] for r in refs]
    try:
        return svc._validate_outputs(ks, s)
    except AppError as ex:
        raise ToolError(ex.code.value, ex.message)


def _calc_prep(ctx, view: str, preview_group: str | None = None):
    db, user, p, e, sid, w = ctx.load()
    try:
        svc._calc_gate(p, e, w)
        pv, pf, ids = svc._patches(w, view, preview_group)
    except AppError as ex:
        db.close(); raise ToolError(ex.code.value, ex.message, ex.details)
    return db, user, p, e, sid, w, ctx.structure(user, p, sid), pv, pf, ids


def _fmt_issue(i):
    return {'id': i['id'], 'severity': i['severity'], 'category': i['category'], 'class': i['issue_class'], 'description': i['description'],
            'cells': [f"{r['sheet']}!{r['cell']}" for r in i['references'] if r.get('sheet')][:5],
            'evidence': {k: v for k, v in i.get('evidence', {}).items() if k in ('expected_formula', 'found_value', 'formula', 'omitted_cells',
                         'dependency_path', 'note_text', 'claimed_values', 'current_value', 'financial_reasoning', 'status', 'consumers_dividing_by_100',
                         'pattern_cells', 'series', 'value', 'unit')}}


# ------------------------------------------------------------------ argument models
class NoArgs(BaseModel):
    model_config = ConfigDict(extra='forbid')


class CellArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    cell: str = Field(description='Sheet!A1 reference or a concept id such as "equity_irr"')


class RangeArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    sheet: str
    range: str = Field(description='A1:H20 style; at most 200 cells')


class SearchArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    query: str = Field(min_length=2, max_length=60)
    limit: int = Field(20, ge=1, le=40)


class DepArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    cell: str
    depth: int = Field(1, ge=1, le=3)


class PathArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    from_cell: str
    to_cell: str


class ConceptArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    concept: str


class ProposeMappingArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    concept: str
    cell: str
    reason: str = Field(min_length=3, max_length=500)


class FindingsArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    severity: Literal['critical', 'high', 'medium', 'low', 'info'] | None = None
    category_contains: str | None = Field(None, max_length=40)


class InputSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    value: float | str
    representation: Literal['as_stored', 'percent_points'] = 'as_stored'


class ScenarioArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    inputs: dict[str, InputSpec] = Field(description='concept id or Sheet!A1 -> {value, representation}', max_length=20)
    outputs: list[str] = Field(min_length=1, max_length=10)
    view: Literal['original', 'corrected'] = 'original'


class BatchItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(min_length=1, max_length=40)
    inputs: dict[str, InputSpec] = Field(max_length=20)


class BatchArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scenarios: list[BatchItem] = Field(min_length=1, max_length=25)
    outputs: list[str] = Field(min_length=1, max_length=10)
    view: Literal['original', 'corrected'] = 'original'


class TargetArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    input: str
    output: str
    target: float
    lower: float
    upper: float
    tolerance: float = Field(1e-6, gt=0)
    view: Literal['original', 'corrected'] = 'original'


class SensitivityArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    inputs: list[str] = Field(min_length=1, max_length=20)
    output: str
    variation_pct: float = Field(10.0, gt=0, le=50)
    view: Literal['original', 'corrected'] = 'original'


class CompareArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    outputs: list[str] = Field(min_length=1, max_length=10)


class PatchSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    cell: str = Field(description='The exact Sheet!A1 cell to change (usually the FORMULA cell that should change, not the input it should use).')
    kind: Literal['value', 'formula']
    proposed: float | str = Field(description='Concrete new content: a formula starting with "=" or a number. No placeholders or prose.')
    expected_original: float | str = Field(description="The cell's CURRENT content exactly as returned by inspect_cell (its formula, or its value).")


class ProposeCorrectionArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=3, max_length=200)
    explanation: str = Field(min_length=3, max_length=4000)
    patches: list[PatchSpec] = Field(min_length=1, max_length=200)
    issue_ids: list[str] = Field(default_factory=list, max_length=20)


class ImpactArg(BaseModel):
    model_config = ConfigDict(extra='forbid')
    group_id: str
    outputs: list[str] = Field(min_length=1, max_length=10)


# ------------------------------------------------------------------ handlers
def get_workbook_summary(ctx, a):
    db, user, p, e, sid, w = ctx.load(); db.close()
    sem = w.get('semantic') or {}
    return {'status': w.get('status'), 'totals': (w.get('summary') or {}).get('totals'), 'coverage': (w.get('summary') or {}).get('coverage'),
            'overview': sem.get('overview'), 'overview_ai': sem.get('overview_ai'), 'sheet_roles': sem.get('sheet_roles'),
            'calculation_eligible': e.get('calculation_eligible') is not False and 'baseline' not in (w.get('blocked_operations') or []),
            'baseline_verification': svc._baseline_verification(w) if w.get('baseline') else 'no baseline yet',
            'unresolved_concepts': [c for c, x in sem.get('concepts', {}).items() if x['status'] == 'needs_confirmation'],
            'semantic_status': sem.get('status', 'not_analyzed')}


def list_worksheets(ctx, a):
    db, user, p, e, sid, w = ctx.load(); db.close()
    roles = {r['sheet']: r['role'] for r in (w.get('semantic') or {}).get('sheet_roles', [])}
    return {'worksheets': [{**x, 'role': roles.get(x['name'])} for x in (w.get('summary') or {}).get('sheets', [])]}


def inspect_cell(ctx, a: CellArg):
    db, user, p, e, sid, w = ctx.load(); db.close()
    s = ctx.structure(user, p, sid); k, concept = resolve(w, s, a.cell)
    rec = s['cells'].get(k, {})
    fresh = kb.baseline_values(user.id, p.id, sid).get(k)
    issues = [i['id'] for i in w.get('issues', []) if any(f"{r['sheet']}!{r['cell']}" == k for r in i['references'])]
    from app.workbook.health import Ctx
    sh, r, c = parse_key(k)
    g = svc._graph(user, p, sid); hx = Ctx(s, g, sid)
    return {'cell': k, 'concept': concept, 'label': hx.label(sh, r, c), 'unit': hx.unit(sh, r, c), 'workbook_value': rec.get('v'),
            'formula': rec.get('f'), 'saved_value': rec.get('c'), 'fresh_value': fresh,
            'value_provenance': 'workbook constant' if 'v' in rec else ('fresh recalculation' if fresh is not None else 'saved in file (unverified)'),
            'number_format': rec.get('nf'), 'comment': rec.get('cm'), 'precedents': len(g.prec.get(k, ())), 'dependents': len(g.dep.get(k, ())),
            'health_issue_ids': issues[:10]}


def inspect_range(ctx, a: RangeArg):
    db, user, p, e, sid, w = ctx.load(); db.close()
    s = ctx.structure(user, p, sid)
    if a.sheet not in {x['name'] for x in s['sheets']}: raise ToolError('INVALID_REQUEST', f'Worksheet "{a.sheet}" does not exist.')
    try: r1, c1, r2, c2 = parse_range_text(a.range)
    except Exception: raise ToolError('INVALID_REQUEST', f'Invalid range "{a.range}".')
    if (r2 - r1 + 1) * (c2 - c1 + 1) > 200: raise ToolError('LIMIT_EXCEEDED', 'At most 200 cells per inspect_range call.')
    cells = []
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            rec = s['cells'].get(mk(a.sheet, r, c))
            if rec: cells.append({'cell': f'{num2col(c)}{r}', **{x: rec[x] for x in ('v', 'f', 'c') if x in rec}})
    return {'sheet': a.sheet, 'range': a.range, 'cells': cells, 'note': 'v = workbook constant, f = formula, c = value saved in the file'}


def search_workbook_labels(ctx, a: SearchArg):
    """Text search over labels, widened with the concept catalogue's synonyms (e.g. "opex" also finds "O&M expense")."""
    db, user, p, e, sid, w = ctx.load(); db.close()
    s = ctx.structure(user, p, sid); q = a.query.lower(); out = []
    synonyms = [c for c in BY_ID.values() if q in c.id.replace('_', ' ') or q in c.name.lower() or any(pt.search(q) for pt in c.patterns)]
    for k, rec in s['cells'].items():
        v = rec.get('v')
        if not isinstance(v, str): continue
        via = 'text' if q in v.lower() else next((f'synonym:{c.id}' for c in synonyms if any(pt.search(v.lower()) for pt in c.patterns)), None)
        if via is None: continue
        sh, r, c = parse_key(k)
        right = [(mk(sh, r, cc), s['cells'][mk(sh, r, cc)]) for cc in range(c + 1, c + 4) if mk(sh, r, cc) in s['cells']]
        val = next(((kk, x) for kk, x in right if 'f' in x or not isinstance(x.get('v'), str)), (None, None))
        out.append({'label_cell': k, 'label': v[:120], 'matched_via': via, 'value_cell': val[0],
                    'value': (val[1] or {}).get('v', (val[1] or {}).get('c')), 'formula': (val[1] or {}).get('f')})
        if len(out) >= a.limit: break
    return {'matches': out, 'synonym_concepts': [c.id for c in synonyms]}


def inspect_named_ranges(ctx, a):
    db, user, p, e, sid, w = ctx.load(); db.close()
    return {'named_ranges': (w.get('defined_names') or [])[:100]}


def _dep(ctx, a: DepArg, direction):
    db, user, p, e, sid, w = ctx.load(); db.close()
    s = ctx.structure(user, p, sid); k, _ = resolve(w, s, a.cell); g = svc._graph(user, p, sid)
    items = (g.precedents if direction == 'up' else g.dependents)(k, a.depth)
    return {'cell': k, 'items': items[:80], 'truncated': len(items) > 80, 'coverage': g.coverage,
            'note': 'Dependencies are structural facts; they do not say how much each input matters (use run_sensitivity).'}


def get_dependencies(ctx, a): return _dep(ctx, a, 'up')
def get_dependents(ctx, a): return _dep(ctx, a, 'down')


def trace_dependency_path(ctx, a: PathArg):
    from app.semantic.discovery import path_labels
    db, user, p, e, sid, w = ctx.load(); db.close()
    s = ctx.structure(user, p, sid); src, _ = resolve(w, s, a.from_cell); dst, _ = resolve(w, s, a.to_cell)
    path = path_labels(svc._graph(user, p, sid), s, src, dst)
    return {'from': src, 'to': dst, 'path': path, 'connected': path is not None}


def find_original_inputs(ctx, a: CellArg):
    db, user, p, e, sid, w = ctx.load(); db.close()
    s = ctx.structure(user, p, sid); k, _ = resolve(w, s, a.cell); g = svc._graph(user, p, sid)
    from app.workbook.health import Ctx
    hx = Ctx(s, g, sid); leaves = g.leaf_inputs(k)
    rows = []
    for x in leaves:
        sh, r, c = parse_key(x)
        rows.append({'cell': x, 'label': hx.label(sh, r, c), 'value': s['cells'][x].get('v'), 'concept': _concept_of(w, x)})
    # Most informative first: mapped concepts, then labelled inputs, then unlabelled constants (e.g. period indices).
    rows.sort(key=lambda d: (d['concept'] is None, d['label'] is None))
    return {'cell': k, 'leaf_inputs': rows[:60], 'total': len(leaves), 'mapped_concepts': sum(1 for d in rows if d['concept']),
            'unlabelled_constants': sum(1 for d in rows if not d['label'] and not d['concept']), 'truncated': len(rows) > 60}


def _concept_of(w, k):
    for cid, e in ((w.get('semantic') or {}).get('concepts') or {}).items():
        if (e.get('selected') or {}).get('cell') == k and e['status'] in ('auto_resolved', 'confirmed'): return cid
    return None


def _concept_rows(w, role, fresh):
    out = []
    for cid, e in ((w.get('semantic') or {}).get('concepts') or {}).items():
        if BY_ID[cid].role != role or e['status'] in ('not_found', 'rejected', 'not_present'): continue
        if e['status'] not in ('auto_resolved', 'confirmed'):
            # Never expose an unconfirmed recommendation as if it were the concept's value (a model would report it as fact).
            out.append({'concept': cid, 'name': BY_ID[cid].name, 'status': e['status'], 'cell': None, 'workbook_value': None,
                        **({'fresh_value': None} if role == 'output' else {}), 'reasons': e.get('reasons'),
                        'candidates': [{'cell': a.get('cell'), 'label': a.get('label'), 'formula': a.get('formula')} for a in e.get('alternatives', [])[:5]],
                        'instruction': 'Ambiguous mapping: do not report a value for this concept. Begin the answer with "CLARIFICATION NEEDED:" '
                                       'and ask the user to confirm one of the candidate cells.'})
            continue
        sel = e.get('selected') or {}
        row = {'concept': cid, 'name': BY_ID[cid].name, 'status': e['status'], 'cell': sel.get('cell'), 'label': sel.get('label'),
               'unit': sel.get('unit_text'), 'workbook_value': sel.get('value'), 'normalized': (sel.get('normalized') or {}).get('value'),
               'representation': (sel.get('normalized') or {}).get('representation'), 'reasons': e.get('reasons')}
        if role == 'output' and sel.get('cell'):
            row['fresh_value'] = fresh.get(sel['cell'])
        out.append(row)
    return out


def get_financial_assumptions(ctx, a):
    db, user, p, e, sid, w = ctx.load(); db.close()
    if not w.get('semantic'): raise ToolError('MAPPING_MISSING', 'Semantic analysis has not been run yet.')
    return {'assumptions': _concept_rows(w, 'input', {}), 'custom_inputs': (w['semantic'].get('custom_concepts') or [])[:25]}


def get_financial_metrics(ctx, a):
    db, user, p, e, sid, w = ctx.load(); db.close()
    if not w.get('semantic'): raise ToolError('MAPPING_MISSING', 'Semantic analysis has not been run yet.')
    fresh = kb.baseline_values(user.id, p.id, sid)
    derived = [r for r in _concept_rows(w, 'input', fresh) if BY_ID[r['concept']].derived_ok]      # calculated amounts (total capex, debt raised)
    return {'metrics': _concept_rows(w, 'output', fresh) + _concept_rows(w, 'series', fresh), 'derived_amounts': derived,
            'baseline_verification': svc._baseline_verification(w) if w.get('baseline') else 'no baseline yet (values shown are saved in the file)'}


def get_mapping_candidates(ctx, a: ConceptArg):
    db, user, p, e, sid, w = ctx.load(); db.close()
    c = ((w.get('semantic') or {}).get('concepts') or {}).get(a.concept)
    if not c: raise ToolError('INVALID_REQUEST', f'Unknown concept "{a.concept}". Known: {", ".join(sorted(BY_ID))}.')
    return {'concept': a.concept, 'status': c['status'], 'reasons': c.get('reasons'), 'selected': (c.get('selected') or {}).get('cell'),
            'candidates': [{k: x.get(k) for k in ('cell', 'label', 'unit_text', 'value', 'classification', 'score', 'evidence', 'flags')}
                           for x in c.get('alternatives', [])[:5]]}


def propose_mapping(ctx, a: ProposeMappingArg):
    db, user, p, e, sid, w = ctx.load(); db.close()
    if a.concept not in BY_ID: raise ToolError('INVALID_REQUEST', f'Unknown concept "{a.concept}".')
    s = ctx.structure(user, p, sid); k = _cell(s, a.cell)
    if k not in s['cells']: raise ToolError('INVALID_REQUEST', f'{k} is empty.')
    if BY_ID[a.concept].role == 'output' and not s['cells'][k].get('f'):
        raise ToolError('INVALID_REQUEST', f'{k} is a constant; {BY_ID[a.concept].name} must be a calculated formula (a constant may be a target).')
    def fn(x, _p):
        c = x['semantic']['concepts'][a.concept]
        c.setdefault('agent_suggestions', []).append({'cell': k, 'reason': a.reason, 'agent_run_id': ctx.agent_run_id, 'source': 'ai_interpretation'})
    kb.update(p.id, sid, fn)
    return {'recorded': True, 'status': 'awaiting user confirmation', 'note': 'Suggestions never change a mapping; the user must confirm it.'}


def get_model_health_findings(ctx, a: FindingsArg):
    db, user, p, e, sid, w = ctx.load(); db.close()
    sem = w.get('semantic') or {}
    items = list(w.get('issues', [])) + list((w.get('baseline') or {}).get('issues', [])) + list(sem.get('note_findings', [])) + list(sem.get('methodology_findings', []))
    all_items = items
    if a.severity: items = [i for i in items if i['severity'] == a.severity]
    if a.category_contains: items = [i for i in items if a.category_contains.lower() in i['category'].lower()]
    count = lambda xs, f: {k: sum(1 for i in xs if f(i) == k) for k in sorted({f(i) for i in xs})}
    out = {'total': len(items), 'confirmed_structural_defects': [_fmt_issue(i) for i in items if i['issue_class'] == 'confirmed_defect'][:20],
           'suspected_issues_requiring_review': [_fmt_issue(i) for i in items if i['issue_class'] != 'confirmed_defect'][:25],
           'all_findings_totals': {'total': len(all_items), 'by_class': count(all_items, lambda i: i['issue_class']),
                                   'by_severity': count(all_items, lambda i: i['severity'])}}
    hidden = [i for i in all_items if i not in items]
    if hidden:
        hd = sum(1 for i in hidden if i['issue_class'] == 'confirmed_defect')
        out['filter_note'] = (f'Filtered view: {len(hidden)} other finding(s) are not shown, including {hd} confirmed structural defect(s). '
                              'Call without filters before summarising overall model health.')
    return out


def recalculate_baseline(ctx, a):
    db, user, p, e, sid, w = ctx.load()
    try:
        try: svc._calc_gate(p, e, w, need_baseline=False)
        except AppError as ex: raise ToolError(ex.code.value, ex.message)
        from app.calc.libreoffice import engine_state
        res = _submit(ctx, db, p, 'baseline', {'source': svc._source_snapshot(e), 'params': {'timeout_s': svc._timeout(None),
                                                                                            'engine_version': engine_state().get('version')}})
    finally:
        db.close()
    r = res.get('results') or {}
    return {'run_id': res['run_id'], 'status': res['status'], 'verification': r.get('verification'), 'counts': r.get('counts'),
            'mismatch_count': r.get('mismatch_count'), 'error': res.get('error')}


def _snapshot(ctx, user, p, sid, w, outs, pv, pf, ids, view):
    return svc._snapshot_extra(user, p, sid, w, outs, pv, pf, ids, view)


def run_financial_scenario(ctx, a: ScenarioArg):
    return run_batch_scenarios(ctx, BatchArg(scenarios=[BatchItem(id='scenario', inputs=a.inputs)], outputs=a.outputs, view=a.view))


def run_batch_scenarios(ctx, a: BatchArg):
    db, user, p, e, sid, w, s, pv, pf, ids = _calc_prep(ctx, a.view)
    try:
        outs = _outputs(s, w, a.outputs)
        scs = [{'id': it.id, 'inputs': _inputs(ctx, s, w, it.inputs)} for it in a.scenarios]
        res = _submit(ctx, db, p, 'scenario_batch', {'source': svc._source_snapshot(e), 'params': {
            'scenarios': scs, 'outputs': outs, 'timeout_s': svc._timeout(None), **_snapshot(ctx, user, p, sid, w, outs, pv, pf, ids, a.view)}})
    finally:
        db.close()
    r = res.get('results') or {}
    return {'run_id': res['run_id'], 'status': res['status'], 'error': res.get('error'), 'view': a.view, 'applied_corrections': r.get('applied_corrections'),
            'baseline_outputs': r.get('baseline_outputs'), 'baseline_verification': svc._baseline_verification(w),
            'scenarios': [{k: x.get(k) for k in ('id', 'inputs', 'status', 'outputs', 'deltas', 'errors', 'error')} for x in r.get('scenarios', [])],
            'value_provenance': 'fresh LibreOffice recalculation of an isolated copy (scenario values have no saved reference to verify against)'}


def find_target_value(ctx, a: TargetArg):
    if not (math.isfinite(a.lower) and math.isfinite(a.upper) and a.lower < a.upper):
        raise ToolError('INVALID_REQUEST', 'Bounds must be finite with lower < upper.')
    db, user, p, e, sid, w, s, pv, pf, ids = _calc_prep(ctx, a.view)
    try:
        k_in = list(_inputs(ctx, s, w, {a.input: InputSpec(value=a.lower)}).keys())[0]
        k_out = _outputs(s, w, [a.output])[0]
        target = _target_as_stored(ctx, user, p, sid, w, k_out, a.target)
        res = _submit(ctx, db, p, 'goal_seek', {'source': svc._source_snapshot(e), 'params': {
            'input': k_in, 'output': k_out, 'target': target, 'lower': a.lower, 'upper': a.upper, 'tolerance': a.tolerance, 'max_iterations': 60,
            'timeout_s': svc._timeout(None), **_snapshot(ctx, user, p, sid, w, [k_out], pv, pf, ids, a.view)}})
    finally:
        db.close()
    r = res.get('results') or {}
    return {'run_id': res['run_id'], 'status': res['status'], 'error': res.get('error'), **{k: r.get(k) for k in (
        'outcome', 'input', 'output', 'target', 'solution', 'achieved', 'residual', 'lowest_solution', 'solutions', 'search_domain', 'tolerance',
        'iterations', 'monotonic_on_grid', 'discontinuities', 'achieved_range', 'limitations', 'note', 'view', 'applied_corrections')}}


def _target_as_stored(ctx, user, p, sid, w, k_out, target):
    """Units guard for goal-seek targets. Targets are always given as stored; a percent output stored as a fraction
    (e.g. IRR 0.14) must not be sought at 14. One representation only - an extra units switch invites new mistakes."""
    cid = _concept_of(w, k_out)
    fresh = kb.baseline_values(user.id, p.id, sid).get(k_out)
    is_percent = bool(cid and BY_ID[cid].kind == 'percent')
    fraction = (isinstance(fresh, (int, float)) and abs(fresh) <= 1.5) if fresh is not None else is_percent
    if fraction and abs(target) > 1.5:
        raise ToolError('UNIT_AMBIGUOUS', f'{k_out} is stored as a fraction (current value {fresh if fresh is not None else "a fraction"}): '
                        f'a target of {target} would mean {target * 100:g}%. Give the target as stored, e.g. target={target / 100:g} for {target:g}%.')
    return target


def run_sensitivity(ctx, a: SensitivityArg):
    db, user, p, e, sid, w, s, pv, pf, ids = _calc_prep(ctx, a.view)
    try:
        k_out = _outputs(s, w, [a.output])[0]
        scs, base_vals, skipped = [], {}, []
        for ref in a.inputs:
            try:
                k, concept = resolve(w, s, ref, 'input')
                rec = s['cells'].get(k, {}); v = rec.get('v')
                if rec.get('f'): raise ToolError('INPUT_NOT_EDITABLE', f'{k} is a formula (derived value), not an input that can be varied.')
                if not isinstance(v, (int, float)) or isinstance(v, bool) or v == 0:
                    raise ToolError('INVALID_REQUEST', f'{k} has no non-zero numeric value to vary.')
                pair = [{'id': f'{k}|{tag}', 'inputs': _inputs(ctx, s, w, {k: InputSpec(value=v * (1 + sign * a.variation_pct / 100))})}
                        for sign, tag in ((-1, 'down'), (1, 'up'))]
            except ToolError as ex:
                skipped.append({'input': ref, 'code': ex.code, 'reason': ex.message}); continue
            base_vals[k] = v; scs += pair
        if not scs:
            raise ToolError('INVALID_REQUEST', 'None of the requested inputs can be varied.', {'skipped_inputs': skipped})
        res = _submit(ctx, db, p, 'scenario_batch', {'source': svc._source_snapshot(e), 'params': {
            'scenarios': scs, 'outputs': [k_out], 'timeout_s': svc._timeout(None), **_snapshot(ctx, user, p, sid, w, [k_out], pv, pf, ids, a.view)}})
    finally:
        db.close()
    r = res.get('results') or {}; base = (r.get('baseline_outputs') or {}).get(k_out)
    rows = {}
    for sc in r.get('scenarios', []):
        k, tag = sc['id'].split('|')
        rows.setdefault(k, {'input': k, 'base_value': base_vals[k], 'concept': _concept_of(w, k)})[tag] = (sc.get('outputs') or {}).get(k_out)
    ranking = []
    for k, row in rows.items():
        lo_, hi_ = row.get('down'), row.get('up')
        if isinstance(lo_, (int, float)) and isinstance(hi_, (int, float)) and isinstance(base, (int, float)):
            row.update(delta_down=lo_ - base, delta_up=hi_ - base, swing=abs(hi_ - lo_))
        ranking.append(row)
    ranking.sort(key=lambda x: -(x.get('swing') or 0))
    return {'run_id': res['run_id'], 'status': res['status'], 'output': k_out, 'baseline_output': base, 'variation': f'±{a.variation_pct}% of each input, one at a time',
            'variation_pct': a.variation_pct, 'down_pct': -a.variation_pct, 'up_pct': a.variation_pct,
            'ranking': ranking, 'covered_inputs': [r['input'] for r in ranking], 'skipped_inputs': skipped,
            'coverage_note': (f'Ranking covers only the {len(ranking)} inputs above; {len(skipped)} requested input(s) were skipped (see skipped_inputs).'
                              if skipped else 'All requested inputs are covered.'), 'disclosure': 'Ranking reflects equal percentage changes around the current values only; it is not a universal measure '
                                              'of importance (realistic ranges differ by assumption and effects can be non-linear or interact).'}


def compare_approved_corrections(ctx, a: CompareArg):
    db, user, p, e, sid, w, s, pv, pf, ids = _calc_prep(ctx, 'corrected')
    try:
        outs = _outputs(s, w, a.outputs)
        res = _submit(ctx, db, p, 'correction_compare', {'source': svc._source_snapshot(e), 'params': {
            'inputs': {}, 'outputs': outs, 'timeout_s': svc._timeout(None), 'remaining_warnings': [],
            **_snapshot(ctx, user, p, sid, w, outs, pv, pf, ids, 'corrected')}})
    finally:
        db.close()
    r = res.get('results') or {}
    return {'run_id': res['run_id'], 'status': res['status'], 'impact': r.get('impact'), 'applied_corrections': r.get('applied_corrections'), 'error': res.get('error')}


def compare_scenarios(ctx, a: BatchArg):
    return run_batch_scenarios(ctx, a)


def _concrete_patch_problems(s, patches) -> list[dict]:
    out = []
    for i, pt in enumerate(patches):
        problems = []
        for f in ('proposed', 'expected_original'):
            v = getattr(pt, f)
            if isinstance(v, str) and (re.search(r'<[^>]{3,}>', v) or (f == 'proposed' and pt.kind == 'formula' and not v.strip().startswith('='))):
                problems.append(f'{f} must be concrete (a formula starting with "=" or a number), not a placeholder or description')
        if problems:
            try: k = _cell(s, pt.cell)
            except ToolError: k = None
            rec = s['cells'].get(k, {}) if k else {}
            out.append({'index': i, 'cell': pt.cell, 'problems': problems, 'current_content': rec.get('f') or rec.get('v'),
                        'hint': 'Inspect the cell you will change (inspect_cell / get_dependents of the input) and copy its current content into '
                                'expected_original; write the full replacement formula in proposed.'})
    return out


def propose_correction(ctx, a: ProposeCorrectionArg):
    from app.api.workbooks import GroupIn, build_group
    if any('!' not in pt.cell for pt in a.patches):
        raise ToolError('NOT_A_WORKBOOK_CELL', 'Corrections apply only to workbook cells (Sheet!A1). Tender interpretations and data decisions cannot be made or '
                        'changed by the assistant: tell the user to decide them in the Tender or Market tab. Nothing was stored.')
    db, user, p, e, sid, w = ctx.load()
    try:
        s = ctx.structure(user, p, sid)
        bad = _concrete_patch_problems(s, a.patches)
        if bad:
            raise ToolError('INVALID_ARGUMENTS', 'Patches must be concrete before they can be proposed; nothing was stored.', {'patches': bad})
        try:
            g = build_group(user.id, p, e, sid, s, GroupIn(**a.model_dump()), {'kind': 'agent', 'agent_run_id': ctx.agent_run_id, 'on_behalf_of': user.id})
        except AppError as ex:
            raise ToolError(ex.code.value, ex.message, ex.details)
        kb.update(p.id, sid, lambda x, _p: x.setdefault('correction_groups', []).append(g))
        from app.api.workbooks import _group_audit
        _group_audit(db, p, 'group_proposed', g)
    finally:
        db.close()
    ctx.proposals.append(g['group_id'])
    return {'group_id': g['group_id'], 'status': 'proposed', 'patches': len(g['patches']),
            'note': 'The proposal is NOT applied. The user must review and approve the whole group in the workbench.'}


def inspect_correction_impact(ctx, a: ImpactArg):
    db, user, p, e, sid, w, s, pv, pf, ids = _calc_prep(ctx, 'preview', a.group_id)
    try:
        outs = _outputs(s, w, a.outputs)
        res = _submit(ctx, db, p, 'correction_compare', {'source': svc._source_snapshot(e), 'params': {
            'inputs': {}, 'outputs': outs, 'timeout_s': svc._timeout(None), 'remaining_warnings': [], 'preview_of_unapproved_group': a.group_id,
            **_snapshot(ctx, user, p, sid, w, outs, pv, pf, ids, 'preview')}})
    finally:
        db.close()
    r = res.get('results') or {}
    return {'run_id': res['run_id'], 'status': res['status'], 'impact': r.get('impact'), 'preview_of_unapproved_group': a.group_id,
            'note': 'Preview on an isolated copy; nothing has been applied or approved.', 'error': res.get('error')}


TOOLS: dict[str, tuple[type[BaseModel], Any, str]] = {
    'get_workbook_summary': (NoArgs, get_workbook_summary, 'Workbook overview: totals, sheet roles, semantic status, unresolved concepts, verification.'),
    'list_worksheets': (NoArgs, list_worksheets, 'List worksheets with visibility, size and detected role.'),
    'inspect_cell': (CellArg, inspect_cell, 'Inspect one cell (Sheet!A1 or concept id): label, unit, workbook/saved/fresh values, formula, dependencies.'),
    'inspect_range': (RangeArg, inspect_range, 'Inspect up to 200 cells of a worksheet range.'),
    'search_workbook_labels': (SearchArg, search_workbook_labels, 'Find text labels containing a phrase and the value cell next to each.'),
    'inspect_named_ranges': (NoArgs, inspect_named_ranges, 'List defined names (workbook and sheet scoped).'),
    'get_dependencies': (DepArg, get_dependencies, 'Cells a cell depends on (upstream), up to depth 3.'),
    'get_dependents': (DepArg, get_dependents, 'Cells that depend on a cell (downstream), up to depth 3.'),
    'trace_dependency_path': (PathArg, trace_dependency_path, 'Shortest dependency path from an input to an output, with row labels.'),
    'find_original_inputs': (CellArg, find_original_inputs, 'All constant inputs that ultimately feed a cell.'),
    'get_financial_assumptions': (NoArgs, get_financial_assumptions, 'Mapped input concepts (tariff, capacity, CUF, ...) with status, cell, value and units.'),
    'get_financial_metrics': (NoArgs, get_financial_metrics, 'Mapped outputs (equity/project IRR, DSCR, NPV), series, and calculated amounts (total project cost, debt amount), with freshly recalculated values.'),
    'get_mapping_candidates': (ConceptArg, get_mapping_candidates, 'Candidate cells and evidence for one concept.'),
    'propose_mapping': (ProposeMappingArg, propose_mapping, 'Record a mapping SUGGESTION for user confirmation (never changes the mapping).'),
    'get_model_health_findings': (FindingsArg, get_model_health_findings, 'Deterministic health findings, notes and methodology findings (confirmed vs suspected).'),
    'recalculate_baseline': (NoArgs, recalculate_baseline, 'Recalculate the workbook with LibreOffice and compare with saved values.'),
    'run_financial_scenario': (ScenarioArg, run_financial_scenario, 'What-if: set confirmed inputs to given values and read outputs, e.g. "equity IRR if tariff = 2.5" (actual recalculation).'),
    'run_batch_scenarios': (BatchArg, run_batch_scenarios, 'Run several independent scenarios in one batch.'),
    'find_target_value': (TargetArg, find_target_value, 'Goal seek (inverse question only): the input value that makes an output reach a target, e.g. "tariff for 14% equity IRR". Not for what-if questions.'),
    'run_sensitivity': (SensitivityArg, run_sensitivity, 'One-at-a-time ±x% sensitivity of an output to several inputs (discloses the variation).'),
    'compare_scenarios': (BatchArg, compare_scenarios, 'Compare named input sets on the same model (alias of run_batch_scenarios).'),
    'compare_approved_corrections': (CompareArg, compare_approved_corrections, 'Original vs model with user-APPROVED corrections.'),
    'propose_correction': (ProposeCorrectionArg, propose_correction, 'Propose a grouped correction of WORKBOOK cells (Sheet!A1) for human approval (never applied by the agent). Not for tender interpretations or data decisions: those are made only by the user in the Tender and Market tabs.'),
    'inspect_correction_impact': (ImpactArg, inspect_correction_impact, 'Preview the impact of a proposed (unapproved) correction group on a copy.'),
}


from app.agent.bid_tools import BID_TOOLS, BID_CALC_TOOLS  # noqa: E402

TOOLS.update(BID_TOOLS)


def tool_specs() -> list:
    """Provider-neutral tool definitions (name, description, JSON Schema of the validated input contract)."""
    from app.llm.types import ToolSpec
    out = []
    for name, (model, _, desc) in TOOLS.items():
        sch = model.model_json_schema(); sch.pop('title', None)
        out.append(ToolSpec(name=name, description=desc, parameters=sch))
    return out


CALC_TOOLS = {'recalculate_baseline', 'run_financial_scenario', 'run_batch_scenarios', 'find_target_value', 'run_sensitivity',
              'compare_scenarios', 'compare_approved_corrections', 'inspect_correction_impact'} | BID_CALC_TOOLS


def _finite(obj, path, bad):
    if isinstance(obj, float) and not math.isfinite(obj):
        bad.append(path or '$'); return None
    if isinstance(obj, dict): return {k: _finite(v, f'{path}.{k}', bad) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)): return [_finite(v, f'{path}[{i}]', bad) for i, v in enumerate(obj)]
    return obj


def _longest_list(obj, best=None):
    if isinstance(obj, list):
        if best is None or len(obj) > len(best): best = obj
        for v in obj: best = _longest_list(v, best)
    elif isinstance(obj, dict):
        for v in obj.values(): best = _longest_list(v, best)
    return best


def validate_output(name: str, res) -> dict:
    """Output contract shared by every tool: a JSON object, finite numbers only, bounded size (lists trimmed structurally so
    typed values survive), and calculation results always traceable to the run that produced them."""
    if not isinstance(res, dict):
        raise ToolError('TOOL_OUTPUT_INVALID', 'The tool returned an invalid result; nothing is reported.')
    if name in CALC_TOOLS and not res.get('run_id') and res.get('status') != 'blocked':
        raise ToolError('TOOL_OUTPUT_INVALID', 'A calculation result without a run reference cannot be reported.')
    if name == 'propose_correction' and res.get('status') != 'proposed':
        raise ToolError('TOOL_OUTPUT_INVALID', 'Agent proposals can only be in the proposed state.')
    bad: list[str] = []
    res = _finite(json.loads(json.dumps(res, default=str)), '', bad)
    if bad: res['non_finite_values_removed'] = bad[:20]
    for _ in range(40):
        if len(json.dumps(res, allow_nan=False)) <= MAX_RESULT_CHARS: return res
        lst = _longest_list(res)
        if not lst or len(lst) <= 1: break
        omitted = len(lst) - len(lst) // 2; del lst[len(lst) // 2:]
        res['truncated'] = True; res['items_omitted'] = res.get('items_omitted', 0) + omitted
    text = json.dumps(res, allow_nan=False)
    return res if len(text) <= MAX_RESULT_CHARS else {'truncated': True, 'partial_text_not_evidence': text[:MAX_RESULT_CHARS]}


def execute(ctx: ToolContext, name: str, raw_args: dict) -> tuple[str, dict, dict | None]:
    """Returns (status, validated_args, result_or_error). status: ok | rejected | error."""
    if name not in TOOLS:
        return 'rejected', raw_args, {'code': 'UNKNOWN_TOOL', 'message': f'No tool named {name}. Available: {", ".join(TOOLS)}'}
    model, fn, _ = TOOLS[name]
    try:
        args = model.model_validate(raw_args or {})
    except ValidationError as e:
        return 'rejected', raw_args, {'code': 'INVALID_ARGUMENTS', 'message': 'Arguments failed validation.',
                                      'details': [{'loc': list(x['loc']), 'msg': x['msg']} for x in e.errors()][:10]}
    if time.time() > ctx.deadline:
        return 'rejected', args.model_dump(), {'code': 'AGENT_TIME_LIMIT', 'message': 'Agent time limit reached.'}
    try:
        res = validate_output(name, fn(ctx, args))
        return 'ok', args.model_dump(), res
    except ToolError as e:
        return 'error', args.model_dump(), {'code': e.code, 'message': e.message, 'details': e.details}
