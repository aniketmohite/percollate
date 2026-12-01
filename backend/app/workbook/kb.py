"""Workbook knowledge base, stored per exact source version in projects.knowledge_base['workbooks'][source_id].
Large artefacts (structure, graph, issues, baseline values) live on disk in the project's analysis/<source_id>/ dir.
Updates run in the API process (post-run hooks / endpoints) under the per-project lock."""
import json
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from app.db.models import Project
from app.db.session import session_scope
from app.services.uploads import project_lock
from app.storage.paths import ensure_within, project_dir, sources_dir


def now():
    return datetime.now(timezone.utc).isoformat()


def analysis_dir(user_id: str, project_id: str, source_id: str) -> Path:
    sid = source_id.replace('-', '')
    if len(sid) != 32 or any(c not in '0123456789abcdef' for c in sid): raise ValueError('invalid source id')
    return ensure_within(project_dir(user_id, project_id), project_dir(user_id, project_id) / 'analysis' / sid)


def source_entry(project: Project, source_id: str) -> dict | None:
    sid = source_id.replace('-', '')
    return next((e for e in (project.file_manifest or {}).get('sources', []) if e['document']['id'].replace('-', '') == sid), None)


def source_path(user_id: str, project_id: str, entry: dict) -> Path:
    d = sources_dir(user_id, project_id)
    return ensure_within(d, d / entry['document']['storage_ref'].split('/', 1)[1])


def update(project_id: str, source_id: str, fn) -> dict:
    with project_lock(project_id):
        with session_scope() as db:
            p = db.get(Project, project_id)
            kb = json.loads(json.dumps(p.knowledge_base or {}))
            wbs = kb.setdefault('workbooks', {})
            entry = wbs.setdefault(source_id, {'source_id': source_id, 'mappings': {'inputs': {}, 'outputs': {}}, 'corrections': []})
            fn(entry, p)
            entry['updated_at'] = now()
            p.knowledge_base = kb
            return entry


def get(project: Project, source_id: str) -> dict | None:
    return (project.knowledge_base or {}).get('workbooks', {}).get(source_id)


def update_section(project_id: str, section: str, key: str | None, fn, init: dict | None = None) -> dict:
    """Generic knowledge-base update under the per-project lock: kb[section][key] (or kb[section] when key is None)."""
    with project_lock(project_id):
        with session_scope() as db:
            p = db.get(Project, project_id)
            kbd = json.loads(json.dumps(p.knowledge_base or {}))
            if key is None:
                entry = kbd.setdefault(section, dict(init or {}))
            else:
                entry = kbd.setdefault(section, {}).setdefault(key, dict(init or {}))
            fn(entry, p)
            entry['updated_at'] = now()
            p.knowledge_base = kbd
            return json.loads(json.dumps(entry))


def get_section(project: Project, section: str, key: str | None = None) -> dict | None:
    d = (project.knowledge_base or {}).get(section)
    if key is None or d is None: return d
    return d.get(key)


# ------------------------------------------------------------------ post-run hooks (parent process)
def _is_active(p: Project, sid: str) -> bool:
    e = source_entry(p, sid)
    return bool(e and e['active'])


def on_analysis(run, snapshot, results):
    sid = snapshot['source']['source_id']
    def fn(e, p):
        e.update(status='analyzed' if _is_active(p, sid) else 'stale', analysis_run_id=run.id, analyzed_at=now(),
                 source={'source_id': sid, 'sha256': snapshot['source']['sha256'], 'version': snapshot['source']['version']},
                 summary={k: results[k] for k in ('totals', 'calc_settings', 'coverage', 'unsupported', 'sheets', 'cycles', 'external_links', 'timings_ms')},
                 defined_names=results.get('defined_names', []), issues=results['issues'], issue_count=results['issue_count'],
                 blocked_operations=results['blocked_operations'], capability='L1_structural',
                 artifacts={'structure': 'structure.json', 'graph': 'graph.json', 'issues': 'issues.json'})
        e.pop('baseline', None)                                   # a re-analysis invalidates a previous baseline
        if e.get('semantic'): e['semantic']['status'] = 'stale'
    update(run.project_id, sid, fn)
    pass                                       # artefact cache keys include the file mtime: a rewritten structure is never served stale


def on_baseline(run, snapshot, results):
    sid = snapshot['source']['source_id']
    def fn(e, p):
        e['baseline'] = {'run_id': run.id, 'at': now(), 'verification': results['verification'], 'counts': results['counts'],
                         'mismatch_count': results['mismatch_count'], 'acknowledged': False, 'engine': results.get('engine'),
                         'issues': results['issues'], 'engine_ms': results.get('engine_ms')}
        if not _is_active(p, sid): e['status'] = 'stale'
        sem = e.get('semantic')
        if sem and sem.get('note_claims'):
            from app.semantic import notes
            gs = [h for h in e.get('scenario_history', []) if h['type'] == 'goal_seek']
            sem['note_findings'] = notes.evaluate(sem['note_claims'], sem, baseline_values(p.user_id, p.id, sid), gs, sid)
    update(run.project_id, sid, fn)


def sync_semantic_mappings(entry: dict) -> None:
    """Resolved concepts become scenario mappings (source='semantic'); explicit user mappings (source='user') are kept."""
    from app.semantic.catalog import BY_ID
    m = entry.setdefault('mappings', {'inputs': {}, 'outputs': {}})
    for bucket in ('inputs', 'outputs'):
        m[bucket] = {k: v for k, v in m.get(bucket, {}).items() if v.get('source') != 'semantic'}
    for cid, e in (entry.get('semantic') or {}).get('concepts', {}).items():
        sel = e.get('selected')
        if e.get('status') not in ('auto_resolved', 'confirmed') or not sel: continue
        role = BY_ID[cid].role
        bucket = 'inputs' if role == 'input' and sel.get('classification') == 'input' else 'outputs' if role == 'output' else None
        if not bucket or sel['cell'] in m[bucket]: continue
        m[bucket][sel['cell']] = {'cell': sel['cell'], 'concept': cid, 'label': sel.get('label'), 'status': e['status'], 'source': 'semantic',
                                  'representation': (sel.get('normalized') or {}).get('representation'), 'stored_value': sel.get('value')}


def apply_decisions(concepts: dict, decisions: dict) -> None:
    """Re-apply the CURRENT user decisions to freshly computed concepts (a decision made while the run was in flight wins)."""
    for cid, d in (decisions or {}).items():
        c = concepts.get(cid)
        if not c or d.get('status') not in ('confirmed', 'rejected', 'not_present'): continue
        sel = next((a for a in c.get('alternatives', []) if a.get('cell') == d.get('cell')), None) or d.get('selected')
        c.update(status=d['status'], selected=sel if d['status'] == 'confirmed' else None, reasons=['user decision'],
                 decided_by=d.get('decided_by'), decided_at=d.get('decided_at'))


def on_semantic(run, snapshot, results):
    sid = snapshot['source']['source_id']
    started = str(run.created_at)
    def fn(e, p):
        cur = e.get('semantic') or {}
        if cur.get('run_created_at') and cur['run_created_at'] > started:
            return                                                   # an older run finishing late never replaces newer results
        decisions = cur.get('decisions', snapshot['params'].get('decisions') or {})
        res = json.loads(json.dumps(results, default=str))
        apply_decisions(res.get('concepts') or {}, decisions)
        e['semantic'] = {**res, 'run_id': run.id, 'run_created_at': started, 'analyzed_at': now(),
                         'status': 'analyzed' if _is_active(p, sid) else 'stale', 'decisions': decisions}
        sync_semantic_mappings(e)
    update(run.project_id, sid, fn)


def _history(entry, item):
    h = entry.setdefault('scenario_history', [])
    h.append(item); del h[:-50]


def on_goal_seek(run, snapshot, results):
    sid = snapshot['source']['source_id']
    item = {'run_id': run.id, 'type': 'goal_seek', 'at': now(), **{k: results.get(k) for k in (
        'input', 'output', 'target', 'outcome', 'solution', 'achieved', 'residual', 'lowest_solution', 'search_domain', 'iterations', 'view')},
        'solutions': results.get('solutions'), 'corrections': results.get('applied_corrections', [])}
    def fn(e, p):
        _history(e, item)
        sem = e.get('semantic')
        if sem and sem.get('note_claims'):                       # re-check written notes against the new verified result
            from app.semantic import notes
            fresh = baseline_values(p.user_id, p.id, sid)
            gs = [h for h in e['scenario_history'] if h['type'] == 'goal_seek']
            sem['note_findings'] = notes.evaluate(sem['note_claims'], sem, fresh, gs, sid)
    update(run.project_id, sid, fn)


def on_scenarios(run, snapshot, results):
    sid = snapshot['source']['source_id']
    rows = [{'id': r['id'], 'inputs': r['inputs'], 'outputs': r.get('outputs'), 'status': r['status']} for r in results.get('scenarios', [])][:25]
    update(run.project_id, sid, lambda e, p: _history(e, {'run_id': run.id, 'type': 'scenarios', 'at': now(), 'view': results.get('view'),
                                                          'scenarios': rows, 'corrections': results.get('applied_corrections', [])}))


def _phase5_hook(name):
    def hook(run, snapshot, results):
        from app.bid import hooks
        return getattr(hooks, name)(run, snapshot, results)
    return hook


HOOKS = {'workbook_analysis': on_analysis, 'baseline': on_baseline, 'semantic_analysis': on_semantic, 'goal_seek': on_goal_seek,
         'scenario_batch': on_scenarios, 'tender_analysis': _phase5_hook('on_tender'), 'market_analysis': _phase5_hook('on_market'),
         'bid_simulation': _phase5_hook('on_bid')}


def load_structure(path: str, mtime: float) -> tuple[dict, dict]:
    """Parsed structure + graph artefacts, through the byte-budgeted, concurrency-bounded API cache (app.core.artefacts)."""
    from app.core import artefacts
    d = Path(path)
    return artefacts.get(('structure', path, mtime), artefacts.file_weight(d / 'structure.json', d / 'graph.json', kind='structure'),
                         lambda: (json.loads((d / 'structure.json').read_text()), json.loads((d / 'graph.json').read_text())))


def structure_for(user_id, project_id, source_id):
    d = analysis_dir(user_id, project_id, source_id)
    f = d / 'structure.json'
    if not f.exists(): return None, None
    return load_structure(str(d), f.stat().st_mtime)


def baseline_values(user_id, project_id, source_id) -> dict:
    f = analysis_dir(user_id, project_id, source_id) / 'baseline.json'
    return json.loads(f.read_text())['fresh'] if f.exists() else {}
