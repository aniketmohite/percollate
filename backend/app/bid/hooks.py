"""Post-run hooks (API process) persisting Phase 5 results into the project knowledge base (projects.knowledge_base JSON)."""
import json

from app.workbook.kb import now, update_section


def _newer(cur: dict, started: str) -> bool:
    return bool(cur.get('run_created_at') and cur['run_created_at'] > started)


def on_tender(run, snapshot, results):
    import hashlib
    from app.tender.rules import build, current
    sid = snapshot['source']['source_id']; started = str(run.created_at)
    fp = hashlib.sha256('|'.join([snapshot['source']['sha256']] + sorted(x['sha256'] for x in snapshot.get('extra_sources') or [])).encode()).hexdigest()[:16]
    def fn(e, p):
        if _newer(e, started): return
        dec = e.get('decisions') or {}
        e.update({k: results.get(k) for k in ('title', 'running_header', 'technology_terms', 'product', 'identifier', 'summary', 'requirements', 'structural', 'interpretations', 'amendments', 'ai_issues', 'ai_extraction',
                                          'timings_ms')})
        e.update(status='analyzed', run_id=run.id, run_created_at=started, analyzed_at=now(), decisions=dec,
                 source={'source_id': sid, 'sha256': snapshot['source']['sha256'], 'version': snapshot['source'].get('version')},
                 amendment_sources=[x['source_id'] for x in snapshot.get('extra_sources') or []], version_fingerprint=fp)
        e['rules'] = build(e['requirements'], e['interpretations'], current(dec, fp))
    update_section(run.project_id, 'tenders', sid, fn)


def on_market(run, snapshot, results):
    sid = snapshot['source']['source_id']; started = str(run.created_at)
    def fn(e, p):
        if _newer(e, started): return
        e.update(status='analyzed', run_id=run.id, run_created_at=started, analyzed_at=now(), tables=results['tables'], counts=results['counts'],
                 proposals=results['proposals'], quality=results['quality'], synthetic_declared=results['synthetic_declared'],
                 readme_excerpt=results.get('readme_excerpt'), decisions_applied=results.get('decisions_applied') or {},
                 source={'source_id': sid, 'sha256': snapshot['source']['sha256'], 'version': snapshot['source'].get('version')})
        e.setdefault('decisions', {})
    update_section(run.project_id, 'markets', sid, fn)


def on_bid(run, snapshot, results):
    def fn(e, p):
        item = {'run_id': run.id, 'at': now(), 'recommendation': results['recommendation'], 'capacity_mw': snapshot['params']['bid_capacity_mw'],
                'targets': results['targets'], 'tie_policy': results['tie_policy'], 'view': results.get('view'),
                'inputs_fingerprint': snapshot['params'].get('fingerprint'), 'policy': results.get('policy')}
        what_if = snapshot['params'].get('what_if')
        item['what_if'] = what_if
        h = e.setdefault('simulations', []); h.append(item); del h[:-20]
        if not what_if: e['latest_run_id'] = run.id          # an agent what-if never replaces the user's latest recommendation
    update_section(run.project_id, 'bid', None, fn)
