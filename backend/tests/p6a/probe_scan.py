"""Genuine public scan (SECI ECB corrigendum: full-page JPEG with the scanner's own OCR text layer). Records how the page is classified.
Usage: uv run python -m tests.p6a.probe_scan <out.json> <label>"""
import json, sys
from pathlib import Path
from tests.p6a import harness as H

F = H.ROOT / 'tmp/phase6a/public/scan/1784032852_Corrigendum_w_r_t_Arranging_and_providing_ECB.pdf'


def main(out, label):
    with H.app_env(engine=False) as c:
        H.user(c); pid = H.project(c, 'genuine scan'); r = H.tender(c, pid, F)
        t = r.get('tender') or {}
        page = c.get(f'/api/projects/{pid}/tender/pages/1').json()
        res = {'label': label, 'run': r.get('run'), 'counts': t.get('counts'),
               'page_lines': [{k: l.get(k) for k in ('text', 'ocr', 'conf', 'suspect', 'uncertain_order')} for l in page.get('lines', [])][:60],
               'page_meta': {k: v for k, v in page.items() if k != 'lines'},
               'requirements_found': [(x['id'], x.get('kind'), (x.get('value') or {}).get('value') if isinstance(x.get('value'), dict) else x.get('value'), x.get('validation'))
                                      for x in t.get('requirements', []) if x.get('kind') != 'missing']}
    Path(out).write_text(json.dumps(res, indent=1, default=str)); print(json.dumps({k: v for k, v in res.items() if k != 'page_lines'}, indent=1, default=str)[:1500])
    print('ocr-flagged lines:', sum(1 for l in res['page_lines'] if l['ocr']), 'of', len(res['page_lines']))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
