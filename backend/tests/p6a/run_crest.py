"""Public, independently authored workbooks (NREL/NLR CREST Solar and Wind) through the real application. No answer key exists:
records structure, LibreOffice-vs-Excel-cache verification (independent: Excel computed the cached values), semantic mappings for
manual precision review, health findings, errors and timings. Usage: python -m tests.p6a.run_crest <out.json> <label>"""
import json, sys, time
from pathlib import Path
from tests.p6a import harness as H

import os
PUB = Path(os.environ.get('P6A_PUBLIC_DIR') or (H.ROOT / 'tmp/phase6a/public/crest'))


def main(out, label):
    res = {'label': label, 'code_tree': str(H.BACKEND), 'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'workbooks': {}}
    with H.app_env() as c:
        H.user(c)
        for f in ('crest-solar.xlsx', 'crest-wind.xlsx'):
            pid = H.project(c, f); t0 = time.time()
            r = H.workbook(c, pid, PUB / f)
            e = r.get('entry') or {}; b = e.get('baseline') or {}
            con = H.concepts_of(r)
            res['workbooks'][f] = {
                'seconds': round(time.time() - t0, 1), 'upload_http': r.get('upload_http'), 'upload_error': r.get('upload_error'),
                'analysis': r.get('analysis'), 'baseline_run': r.get('baseline'), 'semantic_run': r.get('semantic_run'),
                'sheets': len((e.get('summary') or {}).get('sheets') or []), 'summary_totals': {k: (e.get('summary') or {}).get(k) for k in ('cells', 'formulas', 'constants', 'external_links', 'functions_unsupported')},
                'baseline': {k: b.get(k) for k in ('verification', 'display_verification', 'mismatch_count', 'checked', 'engine', 'unsupported_functions', 'errors')},
                'blocked_operations': e.get('blocked_operations'), 'calculation': e.get('calculation'),
                'concepts': {cid: {'status': x.get('status'), 'cell': (x.get('selected') or {}).get('cell'), 'label': (x.get('selected') or {}).get('label'),
                                   'unit': (x.get('selected') or {}).get('unit_text'), 'value': (x.get('selected') or {}).get('value'), 'formula': (x.get('selected') or {}).get('formula'),
                                   'alternatives': [(a.get('cell'), a.get('label')) for a in (x.get('alternatives') or [])[:3]], 'reasons': x.get('reasons')}
                             for cid, x in con.items() if x.get('status') != 'not_found'},
                'issues': [{k: i.get(k) for k in ('severity', 'issue_class', 'category', 'description')} for i in (r.get('issues') or {}).get('items', [])][:60],
                'issue_total': (r.get('issues') or {}).get('total')}
            w = res['workbooks'][f]
            print(f, w['seconds'], 's', w['analysis'].get('status') if w['analysis'] else None, (w['baseline_run'] or {}).get('status'), w['baseline'],
                  'auto:', sum(1 for x in w['concepts'].values() if x['status'] == 'auto_resolved'), 'ask:', sum(1 for x in w['concepts'].values() if x['status'] == 'needs_confirmation'),
                  'issues:', w['issue_total'])
    Path(out).write_text(json.dumps(res, indent=1, default=str))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
