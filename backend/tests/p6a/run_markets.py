"""Run unfamiliar auction datasets through the real application and record normalisation/quality against hand expectations.
Usage: uv run python -m tests.p6a.run_markets <out.json> <label>"""
import json, sys, time
from pathlib import Path

from tests.p6a import harness as H
from tests.p6a import markets as M

D = H.ROOT / 'tmp/phase6a/markets'


def records(c, pid, level='bid'):
    out, off = [], 0
    while True:
        r = c.get(f'/api/projects/{pid}/market/records', params={'level': level, 'offset': off, 'limit': 500})
        if r.status_code != 200: return {'error': r.status_code}
        j = r.json(); out += j['records']; off += 500
        if off >= j['total']: return out


def main(out, label):
    D.mkdir(parents=True, exist_ok=True)
    cases = {'M1_public_tidy': M.m1_tidy(D / 'M1_tidy.xlsx'), 'M1_public_cerc_layout': M.m1_cerc_layout(D / 'M1_cerc.xlsx'),
             'M2_grouped_mwh_kw': M.m2_grouped(D / 'M2_grouped.xlsx'), 'M2_flat_mwh_kw': M.m2_flat(D / 'M2_flat.xlsx'),
             'M3_quality_csv': M.m3_csv(D / 'M3.csv'), 'M4_empty': M.m4_empty(D / 'M4_empty.xlsx'), 'M5_unrelated': M.m5_unrelated(D / 'M5_unrelated.xlsx'),
             'M6_multisheet': M.m6_multisheet(D / 'M6_multisheet.xlsx')}
    res = {'label': label, 'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'datasets': {}}
    with H.app_env(engine=False) as c:
        H.user(c)
        for name, path in cases.items():
            pid = H.project(c, name); r = H.market(c, pid, path)
            m = r.get('market') or {}
            row = {'blocking': (c.get(f'/api/projects/{pid}/runs/' + str((r.get('run') or {}).get('id'))).json().get('results') or {}).get('blocking_issues'),
                   'run': r.get('run'), 'status': m.get('status'), 'counts': m.get('counts'),
                   'tables': [{k: t.get(k) for k in ('sheet', 'header_row', 'columns', 'level', 'rows', 'mapping') if k in t} for t in (m.get('tables') or [])],
                   'proposals': [{k: p.get(k) for k in ('id', 'kind', 'field', 'description', 'affected', 'count', 'decision') if k in p} for p in (m.get('proposals') or [])],
                   'quality': [{k: q.get(k) for k in ('check', 'kind', 'count', 'message') if k in q} for q in (m.get('quality') or [])],
                   'comparables': {k: (m.get('comparables') or {}).get(k) for k in ('n', 'criteria', 'notes', 'excluded')} if m.get('comparables') else None,
                   'comparables_error': m.get('comparables_error'), 'summary': m.get('summary')}
            recs = records(c, pid) if m.get('status') == 'analyzed' else []
            row['bid_records'] = [{f: (v.get('original'), v.get('value'), v.get('transformation'), v.get('pending')) for f, v in rr['fields'].items()} | {'flags': rr['flags']}
                                  for rr in (recs if isinstance(recs, list) else [])]
            # replay stacks per auction (complete vs incomplete)
            row['stacks'] = {}
            for a in {str(((x.get('auction_id') or (None,))[0])) for x in row['bid_records']}:
                s = c.get(f'/api/projects/{pid}/market/auctions/{a}')
                row['stacks'][a] = s.json() if s.status_code == 200 else {'http': s.status_code}
            res['datasets'][name] = row
            print(f"{name:26s} run={row['run'].get('status')} status={row['status']} counts={row['counts']} proposals={[p.get('id') for p in row['proposals']][:6]} cmp_err={row['comparables_error']}")
    Path(out).write_text(json.dumps(res, indent=1, default=str))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
