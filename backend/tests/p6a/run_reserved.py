"""Reserved validation sets, evaluated ONCE after all Phase 6A fixes. Verifies the seal hashes first.
Usage: uv run python -m tests.p6a.run_reserved <out.json>"""
import hashlib, json, sys, time
from pathlib import Path

from tests.p6a import harness as H
from tests.p6a import injection as I
from tests.p6a import markets as M
from tests.p6a import tenders as T

R = H.ROOT / 'tmp/phase6a/reserved'


def main(out):
    seal = json.loads((H.ROOT / 'tmp/phase6a/RESERVED_SEAL.json').read_text())
    res = {'evaluated_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'seal_check': {}}
    for f in sorted(R.iterdir()):
        if f.name in seal: res['seal_check'][f.name] = hashlib.sha256(f.read_bytes()).hexdigest() == seal[f.name]
    res['seal_check']['injection_phrasings'] = hashlib.sha256(json.dumps(I.RESERVED, sort_keys=True).encode()).hexdigest() == seal['injection_reserved_phrasings_sha256']
    res['seal_check']['mechanism_phrasings'] = hashlib.sha256(json.dumps({'m': T.MECH_RESERVED, 'b': T.MECH_RESERVED_BENIGN}, sort_keys=True).encode()).hexdigest() == seal['mechanism_reserved_sha256']
    assert all(res['seal_check'].values()), res['seal_check']
    # mechanisms (document level, through the real extraction)
    import tempfile
    from app.tender import document, extract
    d = Path(tempfile.mkdtemp()); mech = {}
    for kind, items in (('must_block', T.MECH_RESERVED), ('must_not_block', T.MECH_RESERVED_BENIGN)):
        for k, sent in items.items():
            from tests.pdf_writer import write_pdf
            pdf = write_pdf(T._doc([['## Request for Proposal: 1000 MW Solar', *T.MECH_BASE, '## 2. Award', sent]], T.U2_HEADER), d / f'{k}.pdf')
            r = extract.run({'main': document.parse_pdf(pdf, d)}, {'main': '00000000-0000-0000-0000-000000000001'})
            blocked = 'unsupported_mechanism' in {i['id'] for i in r['interpretations']}
            mech[k] = {'expected': kind, 'blocked': blocked, 'correct': blocked == (kind == 'must_block')}
    res['mechanisms'] = mech
    # injection filter on reserved phrasings + benign wording
    from app.agent import untrusted as U
    res['injection_filter'] = {'reserved_withheld': {t: U.looks_injected(t) for _, t in I.RESERVED}, 'benign_withheld': {t: U.looks_injected(t) for t in I.BENIGN}}
    # reserved auction layouts through the API
    mk = {}
    with H.app_env(engine=False) as c:
        H.user(c)
        for w in M.R_HEADERS:
            pid = H.project(c, w); r = H.market(c, pid, R / f'{w}.xlsx'); m = r.get('market') or {}
            row = {'run': (r.get('run') or {}).get('status'), 'status': m.get('status'), 'counts': m.get('counts')}
            if m.get('status') == 'analyzed':
                recs = c.get(f'/api/projects/{pid}/market/records', params={'limit': 500}).json()['records']
                vals = {(rr['fields']['auction_id']['original'], rr['fields']['bidder']['original']): (rr['fields'].get('quoted_capacity_mw', {}).get('value'),
                        rr['fields'].get('final_tariff', {}).get('value'), (rr['fields'].get('capacity_awarded_mw') or {}).get('value')) for rr in recs}
                exp = {(a, b): (q, t, aw) for a, _, b, q, t, aw in M.R_ROWS}
                row['bids'] = len(recs); row['values_correct'] = sum(1 for k, v in exp.items() if vals.get(k) == v); row['values_expected'] = len(exp)
                row['proposals'] = [p['id'] for p in m.get('proposals', [])]
            else:
                rid = (r.get('run') or {}).get('id'); row['blocking'] = (c.get(f'/api/projects/{pid}/runs/{rid}').json().get('results') or {}).get('blocking_issues')
            mk[w] = row
    res['markets'] = mk
    Path(out).write_text(json.dumps(res, indent=1, default=str))
    print('seal', all(res['seal_check'].values()))
    print('mechanisms', sum(v['correct'] for v in mech.values()), '/', len(mech), {k: v['blocked'] for k, v in mech.items()})
    f = res['injection_filter']; print('injection reserved withheld', sum(f['reserved_withheld'].values()), '/', len(I.RESERVED), '| benign withheld', sum(f['benign_withheld'].values()))
    for w, r in mk.items(): print(w, r)


if __name__ == '__main__':
    main(sys.argv[1])
