"""Shared workbook service layer used by the HTTP API and the agent tools: ownership resolution, calculation gates,
input/output validation, correction patch collection and run submission. Raises AppError (structured, user-facing)."""
import math
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.api.runs import out as run_out
from app.calc.libreoffice import engine_state
from app.contracts.models import CONTRACT_VERSION, ErrorCode
from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.db.models import Run
from app.services.projects import owned_project
from app.workbook import kb
from app.workbook.graph import Graph
from app.workbook.refs import key as mk, parse_key


class InputValue(BaseModel):
    model_config = ConfigDict(extra='forbid')
    value: float | str
    representation: Literal['as_stored', 'percent_points'] = 'as_stored'


def _resolve(db, user, project_id, source_id):
    p = owned_project(db, user, project_id)
    e = kb.source_entry(p, source_id)
    if e is None: raise not_found('Source')
    if e['document']['detected_format'] not in ('xlsx', 'xlsm'):
        raise AppError(ErrorCode.UNSUPPORTED_FORMAT, 'This source is not an Excel workbook.', 422)
    return p, e, e['document']['id']


def _entry(p, sid, need_analysis=True):
    w = kb.get(p, sid)
    if need_analysis and (not w or w.get('status') not in ('analyzed',)):
        if w and w.get('status') == 'stale':
            raise AppError(ErrorCode.CONFLICT, 'This workbook version has been replaced. Analyse the current version.', 409)
        raise AppError(ErrorCode.MAPPING_MISSING, 'Run workbook analysis first.', 409)
    return w


def _structure(user, p, sid):
    s, g = kb.structure_for(user.id, p.id, sid)
    if s is None: raise AppError(ErrorCode.MAPPING_MISSING, 'Run workbook analysis first.', 409)
    return s


def _graph_cached(path_key: str, mtime: float):
    from app.core import artefacts
    from pathlib import Path
    w = artefacts.file_weight(Path(path_key) / 'structure.json', kind='graph')
    return artefacts.get(('graph', path_key, mtime), w, lambda: Graph(kb.load_structure(path_key, mtime)[0]))


def _graph(user, p, sid) -> Graph:
    d = kb.analysis_dir(user.id, p.id, sid)
    return _graph_cached(str(d), (d / 'structure.json').stat().st_mtime)


def _canon(cell: str, s: dict) -> str:
    try:
        sh, r, c = parse_key(cell.strip())
    except Exception:
        raise AppError(ErrorCode.INVALID_REQUEST, f'"{cell}" is not a valid Sheet!A1 reference.', 422)
    if sh not in {x['name'] for x in s['sheets']}:
        raise AppError(ErrorCode.INVALID_REQUEST, f'Sheet "{sh}" does not exist in this workbook.', 422)
    return mk(sh, r, c)


def _submit(db, request, p, run_type, snapshot, secrets: dict | None = None) -> dict:
    return submit_run(db, request.app.state.runs, p, run_type, snapshot, secrets)


def submit_run(db, runs, p, run_type, snapshot, secrets: dict | None = None) -> dict:
    r = Run(project_id=p.id, type=run_type, status='pending', input_snapshot={**snapshot, 'contract_version': CONTRACT_VERSION},
            execution_metadata={})
    db.add(r); db.commit()
    runs.submit(r.id, secrets) if secrets else runs.submit(r.id)
    return run_out(r)


def _source_snapshot(e):
    d = e['document']
    return {'source_id': d['id'], 'sha256': d['sha256'], 'storage_ref': d['storage_ref'], 'version': e['version'], 'category': e['category']}


def _calc_gate(p, e, w, need_baseline=True):
    if e.get('calculation_eligible') is False or 'baseline' in (w.get('blocked_operations') or []):
        raise AppError(ErrorCode.EXTERNAL_REFERENCE, 'Calculation is blocked for this workbook (see blocking issues).', 409,
                       {'blocked_operations': w.get('blocked_operations')})
    if not e['active']:
        raise AppError(ErrorCode.CONFLICT, 'This workbook version has been replaced.', 409)
    if not engine_state().get('available'):
        raise AppError(ErrorCode.ENGINE_UNAVAILABLE, 'The calculation engine is unavailable; structural analysis still works.', 503,
                       {'engine': engine_state()})
    if need_baseline:
        b = w.get('baseline')
        if not b: raise AppError(ErrorCode.CONFLICT, 'Run a baseline recalculation first.', 409)
        if b['verification'] == 'recalculated_cache_mismatch' and not b.get('acknowledged'):
            raise AppError(ErrorCode.CACHE_MISMATCH, 'Recalculated values differ from the saved values. Review and acknowledge first.', 409,
                           {'mismatch_count': b['mismatch_count']})


def _baseline_verification(w):
    b = w.get('baseline') or {}
    if b.get('verification') == 'recalculated_cache_mismatch' and b.get('acknowledged'): return 'acknowledged_unverified'
    return b.get('verification')


def _validate_inputs(inputs: dict, s: dict, w: dict) -> dict:
    confirmed = w.get('mappings', {}).get('inputs', {})
    out = {}
    for cell, spec in inputs.items():
        k = _canon(cell, s)
        if k not in confirmed:
            raise AppError(ErrorCode.MAPPING_MISSING, f'{k} is not a confirmed input. Confirm it first.', 409)
        if confirmed[k].get('status') not in ('confirmed', 'auto_resolved'):
            raise AppError(ErrorCode.MAPPING_AMBIGUOUS, f'{k} needs confirmation before it can be edited.', 409)
        rec = s['cells'].get(k)
        if rec is None or 'f' in rec or 'v' not in rec:
            raise AppError(ErrorCode.INPUT_NOT_EDITABLE, f'{k} is not an editable constant cell.', 422)
        val, rep = (spec.value, spec.representation)
        cur = rec['v']
        if isinstance(cur, (int, float)) and not isinstance(cur, bool):
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
                raise AppError(ErrorCode.INVALID_REQUEST, f'{k} needs a finite number.', 422)
            if rep == 'percent_points':
                if rec.get('nk') == 'percent' and abs(cur) <= 1: val = val / 100.0
                elif any(i['category'] == 'model_health.units_percent' and any(f"{r['sheet']}!{r['cell']}" == k for r in i['references'])
                         for i in w.get('issues', [])): pass        # stored as whole-number percent: keep as entered
                else:
                    raise AppError(ErrorCode.UNIT_AMBIGUOUS, f'The percentage convention of {k} is ambiguous; enter the value as stored.', 422)
        elif not isinstance(val, str):
            raise AppError(ErrorCode.INVALID_REQUEST, f'{k} holds text; provide a text value.', 422)
        out[k] = val
    return out


def _validate_outputs(outputs: list[str], s: dict) -> list[str]:
    ks = []
    for o in outputs:
        k = _canon(o, s)
        if not s['cells'].get(k, {}).get('f'):
            raise AppError(ErrorCode.INVALID_REQUEST, f'{k} is not a formula cell.', 422)
        ks.append(k)
    return ks


def approved_patch_items(w) -> list[tuple[str, dict, str]]:
    """(cell, patch, owner) for every approved & applied patch: single corrections and approved correction groups."""
    out = []
    for c in w.get('corrections', []):
        pt = c['patch']
        if pt['status'] == 'approved' and pt['applied']: out.append((f"{pt['reference']['sheet']}!{pt['reference']['cell']}", pt, pt['id']))
    for g in w.get('correction_groups', []):
        if g['status'] != 'approved': continue
        for it in g['patches']:
            pt = it['patch']; out.append((f"{pt['reference']['sheet']}!{pt['reference']['cell']}", pt, g['group_id']))
    return out


def group_patch_items(w, group_id) -> list[tuple[str, dict, str]]:
    g = next((g for g in w.get('correction_groups', []) if g['group_id'] == group_id), None)
    if g is None: raise not_found('Correction group')
    return [(f"{it['patch']['reference']['sheet']}!{it['patch']['reference']['cell']}", it['patch'], group_id) for it in g['patches']]


def _patches(w, view, preview_group: str | None = None):
    if view == 'original': return {}, {}, []
    items = group_patch_items(w, preview_group) if view == 'preview' else approved_patch_items(w)
    pv, pf, ids = {}, {}, []
    for cell, pt, owner in items:
        if cell in pv or cell in pf:
            raise AppError(ErrorCode.CONFLICT, f'Two approved corrections target {cell}.', 409)
        (pf if pt['kind'] == 'formula' else pv)[cell] = pt['proposed']
        if owner not in ids: ids.append(owner)
    if not ids: raise AppError(ErrorCode.CONFLICT, 'No approved corrections to apply.', 409)
    return pv, pf, ids


def _timeout(req_s: float | None) -> float:
    rt = get_settings().run_timeout_seconds
    return max(5.0, min(req_s or rt - 5, rt - 5))


def _common(db, user, project_id, source_id, view, preview_group=None):
    p, e, sid = _resolve(db, user, project_id, source_id); w = _entry(p, sid)
    _calc_gate(p, e, w)
    s = _structure(user, p, sid)
    pv, pf, ids = _patches(w, view, preview_group)
    return p, e, sid, w, s, pv, pf, ids


def _snapshot_extra(user, p, sid, w, outputs, pv, pf, ids, view):
    base = kb.baseline_values(user.id, p.id, sid)
    return {'baseline_outputs': {k: base.get(k) for k in outputs}, 'baseline_run_id': w['baseline']['run_id'],
            'baseline_verification': _baseline_verification(w), 'patch_values': pv, 'patch_formulas': pf, 'correction_ids': ids, 'view': view}


def _same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)): return abs(float(a) - float(b)) <= 1e-12 * max(1, abs(float(b)))
    na = str(a).strip().lstrip('=').replace(' ', '') if a is not None else ''
    nb = str(b).strip().lstrip('=').replace(' ', '') if b is not None else ''
    return na.upper() == nb.upper()


