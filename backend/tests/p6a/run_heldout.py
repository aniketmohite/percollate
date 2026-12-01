"""First (unmodified) run of the sealed Phase 1 held-out workbooks through the real application. Writes raw results only;
comparison happens separately so the semantic answer key can be written before the application's mappings are looked at.
Usage: uv run python -m tests.p6a.run_heldout <out.json> [label]"""
import hashlib, json, sys, time
from pathlib import Path

from tests.p6a import harness as H

SEALED = H.ROOT / 'spikes/phase-1/heldout/sealed'


def main(out, label='initial'):
    seal = json.loads((SEALED / 'SEAL.json').read_text())
    res = {'label': label, 'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'workbooks': {}}
    with H.app_env() as c:
        H.user(c); res['readiness'] = c.get('/api/readiness').json()['status']
        for name in ('H1_heldout.xlsx', 'H2_heldout.xlsx'):
            p = SEALED / name
            assert hashlib.sha256(p.read_bytes()).hexdigest() == seal[name], 'seal mismatch'
            pid = H.project(c, f'heldout {name}')
            t0 = time.time(); r = H.workbook(c, pid, p); r['seconds'] = round(time.time() - t0, 1)
            exp = json.loads((SEALED / 'expected_sealed.json').read_text())[name]
            sid = r.get('source_id')
            r['fresh'] = H.fresh_values(c, pid, sid, list(exp)) if sid else None
            st = c.get(f'/api/projects/{pid}/workbooks/{sid}/sheets').json() if sid else None
            r['sheets'] = st
            res['workbooks'][name] = r
    Path(out).write_text(json.dumps(res, indent=1, default=str))
    print('written', out)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else 'initial')
