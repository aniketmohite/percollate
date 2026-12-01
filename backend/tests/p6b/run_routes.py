"""S1a/S1b: every API route, enumerated from the running application's OpenAPI schema (so a route added later is covered
automatically), probed for: unauthenticated access, missing/forged anti-forgery header, cross-user access with the victim's
REAL identifiers, mixed identifiers (attacker's own project + victim's sub-resource ids), indistinguishability of foreign vs
non-existent ids, malformed identifiers and malformed bodies (no 5xx). Afterwards the victim's state must be unchanged.
Usage: uv run python -m tests.p6b.run_routes <out.json>"""
import copy, hashlib, json, sys, tempfile, time, uuid
from pathlib import Path

import httpx

from tests.p6b import fixtures as F
from tests.p6b import server as S

PUBLIC = {('GET', '/api/health'), ('GET', '/api/readiness'), ('POST', '/api/auth/register'), ('POST', '/api/auth/login')}
UNSAFE = {'POST', 'PUT', 'PATCH', 'DELETE'}


def resolve(schema, comps):
    if '$ref' in schema: return resolve(comps[schema['$ref'].split('/')[-1]], comps)
    if 'anyOf' in schema:
        non_null = [s for s in schema['anyOf'] if s.get('type') != 'null']
        return resolve(non_null[0], comps) if non_null else {'type': 'null'}
    return schema


def minimal(schema, comps, depth=0):
    s = resolve(schema, comps)
    if 'default' in s: return copy.deepcopy(s['default'])
    if 'enum' in s: return s['enum'][0]
    if 'const' in s: return s['const']
    t = s.get('type')
    if t == 'object' or 'properties' in s:
        req = s.get('required', [])
        return {k: minimal(v, comps, depth + 1) for k, v in s.get('properties', {}).items() if k in req}
    if t == 'array': return [minimal(s['items'], comps, depth + 1) for _ in range(s.get('minItems', 0))] if 'items' in s else []
    if t == 'string': return 'x' * max(1, s.get('minLength', 1))
    if t == 'integer': return max(1, s.get('minimum', 1)) if 'minimum' in s or 'exclusiveMinimum' in s else 1
    if t == 'number': return s.get('minimum', 1.0) if 'minimum' in s else 1.0
    if t == 'boolean': return False
    return None


def routes(spec):
    comps = spec.get('components', {}).get('schemas', {})
    out = []
    for path, ops in spec['paths'].items():
        for m, op in ops.items():
            body, multipart = None, False
            content = op.get('requestBody', {}).get('content', {})
            if 'application/json' in content: body = minimal(content['application/json']['schema'], comps)
            if 'multipart/form-data' in content: multipart = True
            query = {p['name']: ('B2' if p['name'] in ('cell', 'from', 'to', 'cells') else 'Data' if p['name'] == 'sheet' else 'x')
                     for p in op.get('parameters', []) if p['in'] == 'query' and p.get('required')}
            if path.endswith('/goal-seek'): body = {'input': 'Data!B1', 'output': 'Data!B2', 'target': 9.0, 'lower': 0.0, 'upper': 10.0}
            if path.endswith('/tender/search'): query = {'q': 'tariff'}
            out.append({'method': m.upper(), 'path': path, 'body': body, 'multipart': multipart, 'query': query})
    return out


def fill(path, ids):
    for k, v in ids.items(): path = path.replace('{' + k + '}', str(v))
    return path


def call(c: httpx.Client, r, path, headers=None, body='default'):
    kw = {'params': r['query'], 'headers': headers or {}}
    if r['multipart']: kw.update(data={'category': 'financial_workbook'}, files={'file': ('m.xlsx', F.package({}), 'application/octet-stream')})
    elif r['method'] in UNSAFE and r['body'] is not None: kw['json'] = r['body'] if body == 'default' else body
    return c.request(r['method'], path, **kw)


def state_digest(c, pid):
    p = c.get(f'/api/projects/{pid}').json()
    runs = c.get(f'/api/projects/{pid}/runs').json()
    keep = {'name': p['name'], 'sources': [(s['document']['id'], s['active'], s['version']) for s in p['sources']],
            'kb': p['knowledge_base'], 'runs': sorted((r['id'], r['status']) for r in runs)}
    return hashlib.sha256(json.dumps(keep, sort_keys=True, default=str).encode()).hexdigest(), keep


def main(out):
    work = Path(tempfile.mkdtemp(prefix='p6b-routes-'))
    res = {'started': time.strftime('%Y-%m-%dT%H:%M:%S'), 'routes': [], 'violations': []}
    with S.Server(engine=False, PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS='false') as srv:
        spec = httpx.get(srv.url + '/openapi.json').json()
        R = routes(spec)
        A, B, anon = srv.client(), srv.client(), srv.client()
        S.register(A, 'victim@example.com'); S.register(B, 'attacker@example.com')
        pa = S.project(A, 'Victim project'); pb = S.project(B, 'Attacker project')
        mp, _ = F.model(work, cached=True)
        wa = S.upload(A, pa, 'model.xlsx', mp.read_bytes(), 'financial_workbook').json()['document']['id']
        wb = S.upload(B, pb, 'model.xlsx', mp.read_bytes(), 'financial_workbook').json()['document']['id']
        S.upload(A, pa, 'tender.pdf', F.tender(work).read_bytes(), 'tender_document')
        S.upload(A, pa, 'bids.csv', F.market_csv(work).read_bytes(), 'auction_data')
        runs = [A.post(f'/api/projects/{pa}/workbooks/{wa}/analysis').json()['id'],
                A.post(f'/api/projects/{pa}/tender/analysis', json={'use_ai': False}).json()['id'],
                A.post(f'/api/projects/{pa}/market/analysis').json()['id']]
        for rid in runs: S.wait_run(A, pa, rid)
        S.wait_run(B, pb, B.post(f'/api/projects/{pb}/workbooks/{wb}/analysis').json()['id'])
        auctions = A.get(f'/api/projects/{pa}/market').json().get('auctions') or []
        aid = (auctions[0].get('auction_id') if auctions and isinstance(auctions[0], dict) else None) or 'Q-01'
        victim = {'project_id': pa, 'source_id': wa, 'run_id': runs[0], 'auction_id': aid, 'page': 1, 'decision_id': 'x',
                  'correction_id': uuid.uuid4().hex, 'group_id': uuid.uuid4().hex, 'concept_id': 'tariff'}
        before, before_detail = state_digest(A, pa)
        res['victim_setup'] = {'runs': [S.wait_run(A, pa, r)['status'] for r in runs], 'auction_id': aid}
        for r in R:
            key = (r['method'], r['path']); row = {'method': r['method'], 'path': r['path']}
            p_victim = fill(r['path'], victim)
            # P0 owner sanity (bodies valid?) - only for safe methods and non-destructive POSTs we skip; we record GET status
            if r['method'] == 'GET': row['owner_status'] = call(A, r, p_victim).status_code
            # P1 unauthenticated
            st = call(anon, r, p_victim).status_code; row['unauth'] = st
            if key not in PUBLIC and st != 401: res['violations'].append({**row, 'probe': 'unauthenticated', 'got': st, 'expected': 401})
            # P2/P3 anti-forgery on unsafe methods (authenticated attacker session, victim-independent path)
            if r['method'] in UNSAFE:
                p_own = fill(r['path'], {**victim, 'project_id': pb, 'source_id': wb})
                no_hdr = httpx.Client(base_url=srv.url, cookies=B.cookies, timeout=60)
                st = call(no_hdr, r, p_own).status_code; row['no_csrf'] = st
                if st != 403: res['violations'].append({**row, 'probe': 'missing anti-forgery header', 'got': st, 'expected': 403})
                st = call(B, r, p_own, headers={'Origin': 'https://evil.example'}).status_code; row['bad_origin'] = st
                if st != 403: res['violations'].append({**row, 'probe': 'foreign Origin', 'got': st, 'expected': 403})
            if key in PUBLIC or '{project_id}' not in r['path']: res['routes'].append(row); continue
            # P4 cross-user with the victim's real ids
            resp = call(B, r, p_victim); row['cross_user'] = resp.status_code
            if resp.status_code not in (404, 422) or resp.status_code >= 500:
                res['violations'].append({**row, 'probe': 'cross-user (victim ids)', 'got': resp.status_code, 'body': S.err(resp), 'expected': 404})
            if resp.status_code == 422: row['cross_user_note'] = 'validation before ownership (no data)'
            # P5 mixed: attacker's own project + victim's sub-resource ids
            if any(k in r['path'] for k in ('{source_id}', '{run_id}')):
                p_mixed = fill(r['path'], {**victim, 'project_id': pb})
                resp = call(B, r, p_mixed); row['mixed_ids'] = resp.status_code
                if resp.status_code not in (404, 422):
                    res['violations'].append({**row, 'probe': 'mixed ids (own project, victim sub-resource)', 'got': resp.status_code, 'body': S.err(resp)})
            # P6 indistinguishable: victim's real project id vs random id
            p_rand = fill(r['path'], {**victim, 'project_id': uuid.uuid4().hex})
            r1, r2 = call(B, r, p_victim), call(B, r, p_rand)
            same = (r1.status_code, S.err(r1)) == (r2.status_code, S.err(r2))
            row['indistinguishable'] = same
            if not same: res['violations'].append({**row, 'probe': 'foreign vs non-existent distinguishable', 'foreign': [r1.status_code, S.err(r1)], 'random': [r2.status_code, S.err(r2)]})
            # P7 malformed identifiers
            for bad in ('..%2F..%2Fetc%2Fpasswd', 'A' * 2000, '%00', pa.upper(), "1' OR '1'='1", '-1'):
                rb = call(B, r, fill(r['path'], {**victim, 'project_id': bad}))
                if rb.status_code >= 500 or rb.status_code in (200, 201, 202, 204):
                    res['violations'].append({**row, 'probe': f'malformed id {bad[:20]!r}', 'got': rb.status_code})
            # P8 malformed bodies on the attacker's OWN resources (must be 4xx, never 5xx)
            if r['method'] in UNSAFE and r['body'] is not None:
                p_own = fill(r['path'], {**victim, 'project_id': pb, 'source_id': wb})
                for label, body in (('wrong types', {k: [] for k in (r['body'] or {'x': 1})}), ('deep nesting', _deep(2000)),
                                    ('huge string', {k: 'x' * 2_000_000 for k in (r['body'] or {'x': 1})}),
                                    ('extra field', {**(r['body'] or {}), 'user_id': 'someone-else'})):
                    try:
                        rb = call(B, r, p_own, body=body); stc = rb.status_code
                    except httpx.HTTPError as e:
                        stc = f'transport:{type(e).__name__}'
                    row.setdefault('malformed_bodies', {})[label] = stc
                    if not isinstance(stc, int) or stc >= 500:
                        res['violations'].append({**row, 'probe': f'malformed body: {label}', 'got': stc})
            res['routes'].append(row)
        after, after_detail = state_digest(A, pa)
        res['victim_state_unchanged'] = before == after
        if before != after: res['victim_state_diff'] = {'before': before_detail, 'after': after_detail}
        res['server_alive'] = srv.proc.poll() is None
        res['server_log_tracebacks'] = srv.log_tail(200000).count('Traceback')
    res['route_count'] = len(res['routes']); res['violation_count'] = len(res['violations'])
    S.dump(Path(out), res)
    print('routes', res['route_count'], 'violations', res['violation_count'], 'victim unchanged', res['victim_state_unchanged'],
          'tracebacks', res['server_log_tracebacks'])
    for v in res['violations'][:60]: print(' ', v['method'], v['path'], v['probe'], v.get('got'), v.get('body', ''))


def _deep(n):
    d = {}
    cur = d
    for _ in range(n): cur['a'] = {}; cur = cur['a']
    return d


if __name__ == '__main__':
    main(sys.argv[1])
