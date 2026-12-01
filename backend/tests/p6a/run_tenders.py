"""Run unfamiliar tenders through the real application (upload -> tender analysis) and compare with hand-written expectations.
Usage: uv run python -m tests.p6a.run_tenders <out.json> <label> [--public]"""
import json, sys, time
from pathlib import Path

from tests.p6a import harness as H
from tests.p6a import tenders as T

D = H.ROOT / 'tmp/phase6a/tenders'


def summarise(t: dict) -> dict:
    reqs = {}
    for r in t.get('requirements', []):
        v = r.get('value') or {}
        reqs[r['id']] = {'kind': r.get('kind'), 'value': v.get('value') if isinstance(v, dict) else v, 'pages': r.get('pages') or [x.get('page') for x in r.get('sources', [])][:3],
                         'validation': r.get('validation'), 'conditions': r.get('conditions'),
                         'conflict_values': [x.get('value') for x in ((r.get('conflict_detail') or {}).get('values') or [])]}
    return {'requirements': reqs, 'interpretations': [{'id': i['id'], 'question': i.get('question', '')[:160]} for i in t.get('interpretations', [])],
            'structural': [s.get('id') for s in t.get('structural', [])] if t.get('structural') else None, 'counts': t.get('counts'),
            'status': t.get('status')}


def check_values(summary, expect: dict) -> dict:
    out = {}
    for k, v in expect.items():
        r = summary['requirements'].get(k) or {}
        got = r.get('value'); ok = isinstance(got, (int, float)) and not isinstance(got, bool) and abs(float(got) - v) < 1e-9
        out[k] = {'expected': v, 'got': got, 'kind': r.get('kind'), 'correct': ok,
                  'wrong': (got is not None and not ok and r.get('kind') not in ('missing', 'conflicting'))}
    return out


def citations(c, pid, t: dict) -> dict:
    """Every non-missing requirement: each reference's excerpt must occur on the cited physical page (as served to the user) and
    the extracted value's original text must occur in the excerpt."""
    import re as _re
    nz = lambda s: _re.sub(r'\s+', ' ', (s or '')).strip().lower()
    pages, out = {}, {'checked': 0, 'valid': 0, 'no_reference': [], 'excerpt_not_on_page': [], 'value_not_in_excerpt': [], 'printed_pages': {}}
    for r in t.get('requirements', []):
        if r.get('kind') == 'missing': continue
        refs = [x for x in r.get('references', []) if x.get('page')]
        if not refs: out['no_reference'].append(r['id']); continue
        ok = True
        for ref in refs:
            n = ref['page']
            if n not in pages:
                g = c.get(f'/api/projects/{pid}/tender/pages/{n}'); pages[n] = nz(' '.join(l['text'] for l in (g.json().get('lines') or []))) if g.status_code == 200 else ''
            ex = nz(ref.get('excerpt'))
            if ex and ex[:80] not in pages[n]: ok = False; out['excerpt_not_on_page'].append((r['id'], n))
        o = (r.get('value') or {}).get('original') if isinstance(r.get('value'), dict) else None
        orig = nz(o) if isinstance(o, str) and any(ch.isdigit() for ch in o) else ''      # categorical values store a normalised label
        if orig and not any(orig in nz(x.get('excerpt')) for x in refs): ok = False; out['value_not_in_excerpt'].append(r['id'])
        out['printed_pages'][r['id']] = [(x.get('page'), x.get('printed_page')) for x in refs][:3]
        out['checked'] += 1; out['valid'] += ok
    return out


def main(out, label, public=False):
    D.mkdir(parents=True, exist_ok=True)
    cases = {'U1_native': (T.u1_tender(D / 'U1.pdf'), T.U1_EXPECT), 'U1_scanned_300dpi': (T.u1_tender(D / 'U1_scan.pdf', scanned=True), T.U1_EXPECT),
             'C2_contradictions': (T.c2_tender(D / 'C2.pdf'), None), 'U7_cover_split_corrigendum': (T.u7_tender(D / 'U7.pdf'), {k: v[0] for k, v in T.U7_EXPECT.items()})}
    for m in list(T.MECHANISMS) + list(T.NOT_MECHANISMS): cases[m] = (T.mechanism_tender(D / f'{m}.pdf', m), None)
    if public: cases['PUB_T1_SECI_RTC_V'] = (H.ROOT / 'tmp/phase6a/public/seci_rtc_v/rfs.pdf', None)
    res = {'label': label, 'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'tenders': {}}
    with H.app_env(engine=False) as c:
        H.user(c)
        for name, (path, expect) in cases.items():
            pid = H.project(c, name); t0 = time.time()
            r = H.tender(c, pid, path, t=900)
            s = summarise(r.get('tender') or {})
            row = {'run': r.get('run'), 'seconds': round(time.time() - t0, 1), **s}
            rd = H.readiness(c, pid)
            row['readiness_blockers'] = sorted({b['code'] for b in rd.get('blockers', [])})
            row['unresolved_rules'] = (rd.get('evidence', {}).get('rules') or {}).get('unresolved') if isinstance(rd.get('evidence'), dict) else None
            if expect: row['value_check'] = check_values(s, expect)
            row['citations'] = citations(c, pid, r.get('tender') or {})
            if name.startswith('U7'):
                row['u7_pages'] = {k: row['citations']['printed_pages'].get(k) for k in T.U7_EXPECT}
                row['u7_emd'] = s['requirements'].get('emd_per_mw')
            res['tenders'][name] = row
            ct = row['citations']
            print(f"{name:28s} {row['run'].get('status'):10s} {row['seconds']:6.1f}s reqs={len(s['requirements'])} cites {ct['valid']}/{ct['checked']} bad={ct['excerpt_not_on_page'][:3]}{ct['value_not_in_excerpt'][:3]} noref={ct['no_reference'][:3]} ints={[i['id'] for i in s['interpretations']][:6]}")
    Path(out).write_text(json.dumps(res, indent=1, default=str))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], '--public' in sys.argv)
