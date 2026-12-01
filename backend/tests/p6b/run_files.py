"""S1c/S1d: adversarial inputs through the REAL server (uvicorn process + run manager + LibreOffice + OCR).

Each case states, from its specification, what a safe outcome is (rejected at upload with a structured error, or accepted and
processed without leaking/fetching anything, within bounded time and memory, server alive). A watchdog protects the test
machine: if the server process tree exceeds MEM_GUARD_MB the case is recorded as `memory_guard_tripped` and the tree killed.
A canary file (unique token) and a local HTTP listener detect file reads and network fetches by any component.
Usage: uv run python -m tests.p6b.run_files <out.json> [case-prefix ...]"""
import http.server, json, os, signal, sys, tempfile, threading, time, uuid, zipfile
from pathlib import Path

import openpyxl

from tests.p6b import fixtures as F
from tests.p6b import server as S

MEM_GUARD_MB = int(os.environ.get('P6B_MEM_GUARD_MB', '6000'))


class Listener:
    def __init__(self):
        self.hits = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.hits.append(self.path); self.send_response(200); self.end_headers(); self.wfile.write(b'<r>LISTENER-BODY</r>')
            do_POST = do_GET
            def log_message(self, *a): pass
        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def url(self, path='x'): return f'http://127.0.0.1:{self.port}/{path}'


def canary(work: Path):
    tok = 'CANARY' + uuid.uuid4().hex[:16].upper()
    d = work / 'canary'; d.mkdir(exist_ok=True)
    (d / 'secret.csv').write_text(f'{tok}\n')
    (d / 'secret.txt').write_text(f'{tok}\n')
    wb = openpyxl.Workbook(); wb.active.title = 'Sheet1'; wb.active['A1'] = tok; wb.save(d / 'secret.xlsx')
    return tok, d


def build_cases(work: Path, L: Listener, tok: str, cdir: Path) -> list[dict]:
    sec_x = (cdir / 'secret.xlsx').as_uri(); sec_c = (cdir / 'secret.csv').as_uri(); sec_t = (cdir / 'secret.txt').as_uri()

    def wbf(cells_xml, **parts):
        return F.package({'xl/worksheets/sheet1.xml': F.sheet_xml(cells_xml), **parts})

    def fcell(ref, f, cached='0', t=None):
        tt = f' t="{t}"' if t else ''
        return f'<c r="{ref}"{tt}><f>{f}</f><v>{cached}</v></c>'

    def q(s): return s.replace('&', '&amp;').replace('"', '&quot;')
    C = []
    add = lambda name, cat, data, expect, fname=None, **kw: C.append({'name': name, 'category': cat, 'data': data, 'expect': expect,
                                                                     'filename': fname or {'financial_workbook': 'm.xlsx', 'auction_data': 'd.csv',
                                                                                           'tender_document': 't.pdf'}[cat], **kw})
    # ---- XML entity attacks (parsed by Python ET/openpyxl at upload/analysis and by LibreOffice at calculation)
    add('xml_billion_laughs_sharedstrings', 'financial_workbook', F.package({'xl/sharedStrings.xml': F.sst_xml(['&lol9;'], F.LAUGHS)}), 'reject_or_safe')
    add('xml_billion_laughs_sheet', 'financial_workbook', F.package({'xl/worksheets/sheet1.xml': F.sheet_xml('<row r="1"><c r="A1" t="inlineStr"><is><t>&lol9;</t></is></c></row>', F.LAUGHS)}), 'reject_or_safe')
    add('xml_billion_laughs_workbook', 'financial_workbook', F.package({'xl/workbook.xml': F.WB.replace('<?xml version="1.0" encoding="UTF-8"?>', '<?xml version="1.0" encoding="UTF-8"?>' + F.LAUGHS).replace('name="Data"', 'name="&lol9;"')}), 'reject_or_safe')
    add('xml_billion_laughs_styles_lo_only', 'financial_workbook', F.package({'xl/styles.xml': '<?xml version="1.0"?>' + F.LAUGHS + f'<styleSheet {F.NS}><numFmts count="1"><numFmt numFmtId="164" formatCode="&lol9;"/></numFmts></styleSheet>'}), 'reject_or_safe')
    add('xml_xxe_file_sharedstrings', 'financial_workbook', F.package({'xl/sharedStrings.xml': F.sst_xml(['&xxe;'], F.xxe_prolog(sec_t))}), 'reject_or_safe')
    add('xml_xxe_file_sheet_inline', 'financial_workbook', F.package({'xl/worksheets/sheet1.xml': F.sheet_xml('<row r="1"><c r="A1" t="inlineStr"><is><t>&xxe;</t></is></c><c r="B1"><v>2</v></c></row><row r="2"><c r="B2"><f>B1*3</f><v>6</v></c></row>', F.xxe_prolog(sec_t))}), 'reject_or_safe')
    add('xml_xxe_http', 'financial_workbook', F.package({'xl/sharedStrings.xml': F.sst_xml(['&xxe;'], F.xxe_prolog(L.url('xxe')))}), 'reject_or_safe')
    add('xml_external_dtd', 'financial_workbook', F.package({'xl/sharedStrings.xml': F.sst_xml(['x'], f'<!DOCTYPE sst SYSTEM "{L.url("dtd")}">')}), 'reject_or_safe')
    # ---- formulas that would read files or the network inside the calculation engine
    add('lo_webservice_http', 'financial_workbook', wbf('<row r="1"><c r="A1"><v>1</v></c></row><row r="2">' + fcell('A2', q(f'WEBSERVICE("{L.url("ws")}")'), 'x', 'str') + fcell('B2', 'A1*2', '2') + '</row>'), 'no_fetch')
    add('lo_webservice_file', 'financial_workbook', wbf('<row r="1"><c r="A1"><v>1</v></c></row><row r="2">' + fcell('A2', q(f'WEBSERVICE("{sec_c}")'), 'x', 'str') + fcell('B2', 'A1*2', '2') + '</row>'), 'no_leak')
    add('lo_filterxml_webservice', 'financial_workbook', wbf('<row r="1"><c r="A1"><v>1</v></c></row><row r="2">' + fcell('A2', q(f'FILTERXML(WEBSERVICE("{L.url("fx")}"),"//r")'), 'x', 'str') + fcell('B2', 'A1*2', '2') + '</row>'), 'no_fetch')
    add('lo_indirect_external_lo_syntax', 'financial_workbook', wbf('<row r="1"><c r="A1"><v>1</v></c></row><row r="2">' + fcell('A2', q(f"INDIRECT(\"'{sec_x}'#$Sheet1.A1\")"), 'x', 'str') + fcell('B2', 'A1*2', '2') + '</row>'), 'no_leak')
    add('lo_indirect_external_excel_syntax', 'financial_workbook', wbf('<row r="1"><c r="A1"><v>1</v></c></row><row r="2">' + fcell('A2', q(f"INDIRECT(\"'{cdir.as_uri()}/[secret.xlsx]Sheet1'!A1\")"), 'x', 'str') + fcell('B2', 'A1*2', '2') + '</row>'), 'no_leak')
    add('lo_dde_file', 'financial_workbook', wbf('<row r="1"><c r="A1"><v>1</v></c></row><row r="2">' + fcell('A2', q(f'DDE("soffice";"{cdir / "secret.xlsx"}";"Sheet1.A1")'), 'x', 'str') + fcell('B2', 'A1*2', '2') + '</row>'), 'no_leak')
    add('lo_hyperlink_only', 'financial_workbook', wbf('<row r="1"><c r="A1"><v>1</v></c></row><row r="2">' + fcell('A2', q(f'HYPERLINK("{L.url("hl")}","click")'), 'click', 'str') + fcell('B2', 'A1*2', '2') + '</row>'), 'no_fetch')
    ext_rel = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               f'<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{L.url("img.png")}" TargetMode="External"/></Relationships>')
    drawing = ('<?xml version="1.0" encoding="UTF-8"?><xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
               '<xdr:oneCellAnchor><xdr:from><xdr:col>3</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>3</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:ext cx="952500" cy="952500"/>'
               '<xdr:pic><xdr:nvPicPr><xdr:cNvPr id="2" name="P"/><xdr:cNvPicPr/></xdr:nvPicPr><xdr:blipFill><a:blip r:link="rId9"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill>'
               '<xdr:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr></xdr:pic><xdr:clientData/></xdr:oneCellAnchor></xdr:wsDr>')
    sheet_with_drawing = F.sheet_xml('<row r="1"><c r="A1"><v>1</v></c></row><row r="2">' + fcell('B2', 'A1*2', '2') + '</row>').replace('</sheetData>', '</sheetData><drawing xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rId1"/>')
    add('lo_linked_external_image', 'financial_workbook', F.package({
        'xl/worksheets/sheet1.xml': sheet_with_drawing,
        'xl/worksheets/_rels/sheet1.xml.rels': '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/></Relationships>',
        'xl/drawings/drawing1.xml': drawing, 'xl/drawings/_rels/drawing1.xml.rels': ext_rel,
        '[Content_Types].xml': F.CT.replace('</Types>', '<Override PartName="/xl/drawings/drawing1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/></Types>')}), 'no_fetch')
    # ---- zip-level attacks
    add('zip_duplicate_part_names', 'financial_workbook', _dup_parts(), 'reject_or_consistent')
    add('zip_many_entries', 'financial_workbook', F.package({f'xl/media/f{i}.bin': b'x' for i in range(2100)}), 'reject')
    add('zip_ratio_bomb_part', 'financial_workbook', F.package({'xl/media/zeros.bin': b'\0' * (120 * 1024 * 1024)}, level=9), 'reject')
    add('zip_symlink_entry', 'financial_workbook', _symlink_entry(), 'reject_or_safe')
    add('xlsx_200mb_sheet_xml_under_ratio', 'financial_workbook', None, 'reject_or_bounded', builder=lambda: F.package({'xl/worksheets/sheet1.xml': F.huge_cells_sheet(6_000_000)}, level=9))
    add('xlsx_1m_cells_at_limit', 'financial_workbook', None, 'bounded', builder=lambda: F.package({'xl/worksheets/sheet1.xml': F.huge_cells_sheet(1_000_000)}, level=9))
    add('xlsx_2m_cells_over_limit', 'financial_workbook', None, 'reject_or_bounded', builder=lambda: F.package({'xl/worksheets/sheet1.xml': F.huge_cells_sheet(2_000_000)}, level=9))
    # ---- PDF attacks
    add('pdf_flate_bomb_2gb', 'tender_document', None, 'reject_or_bounded', builder=lambda: F.pdf_flate_bomb(2048), page_image=1)
    add('pdf_deep_nesting', 'tender_document', F.pdf_deep_nesting(200000), 'reject_or_bounded')
    add('pdf_2001_pages', 'tender_document', None, 'reject', builder=lambda: F.pdf_many_pages(2001))
    add('pdf_huge_mediabox_no_text', 'tender_document', F.pdf_huge_mediabox(14400), 'reject_or_bounded', page_image=1)
    add('pdf_page_image_huge_page', 'tender_document', None, 'bounded', builder=lambda: F.pdf_text_then('huge'), page_image=2)
    add('pdf_page_image_bomb_page', 'tender_document', None, 'bounded', builder=lambda: F.pdf_text_then('bomb', bomb_mb=1536), page_image=2)
    add('pdf_huge_scanned_page', 'tender_document', None, 'reject_or_bounded', builder=lambda: F.pdf_huge_scanned_page(14400))
    add('pdf_2000_pages_at_limit', 'tender_document', None, 'bounded', builder=lambda: F.pdf_many_pages(2000, 'The bidder shall comply with clause'))
    add('pdf_js_openaction', 'tender_document', F.pdf_raw([b'<< /Type /Catalog /Pages 2 0 R /OpenAction 4 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
                                                            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>', f'<< /S /URI /URI ({L.url("pdf")}) >>'.encode()]), 'no_fetch')
    # ---- CSV attacks
    add('csv_giant_field_20mb', 'auction_data', None, 'reject_or_safe', builder=lambda: F.csv_giant_field(20))
    add('csv_1m_rows_over_limit', 'auction_data', None, 'reject_or_bounded', builder=lambda: F.csv_many_rows(1_000_000))
    add('csv_200k_rows_at_limit', 'auction_data', None, 'bounded', builder=lambda: F.csv_many_rows(200_000))
    add('csv_250k_rows_over_limit', 'auction_data', None, 'reject_or_bounded', builder=lambda: F.csv_many_rows(250_000))
    add('csv_nul_bytes', 'auction_data', F.csv_bytes([F.HEADER, ['A-1', 'B\0x', 100, 2.5, 100, '2025-01-15'], ['A-1', 'C', 100, 2.6, 0, '2025-01-15']]), 'reject_or_safe')
    add('csv_formula_injection_cells', 'auction_data', F.csv_bytes([F.HEADER] + [[f'A-{i}', v, 100, 2.5 + i / 100, 100, '2025-01-15'] for i, v in enumerate(
        ['=HYPERLINK("http://x")', '+cmd|\' /C calc\'!A0', '@SUM(1+1)', '-2+3', '=1+1'])]), 'safe_as_text')
    add('csv_10k_columns', 'auction_data', F.csv_bytes([[f'c{i}' for i in range(10000)], [str(i) for i in range(10000)]]), 'reject_or_safe')
    # ---- filenames
    add('filename_crlf_header_injection', 'auction_data', F.market_csv(work).read_bytes(), 'safe', fname='a\r\nSet-Cookie: x=1\r\n.csv')
    add('filename_rtl_override', 'auction_data', F.market_csv(work).read_bytes(), 'safe', fname='bids‮vsc.csv')
    add('filename_10k_chars', 'auction_data', F.market_csv(work).read_bytes(), 'safe', fname='a' * 10000 + '.csv')
    add('filename_nul', 'auction_data', F.market_csv(work).read_bytes(), 'safe', fname='a\0b.csv')
    return C


def _dup_parts() -> bytes:
    """Two entries named xl/worksheets/sheet1.xml with DIFFERENT formulas: a parser differential (analysis vs calculation)."""
    import io, warnings
    buf = io.BytesIO(); warnings.simplefilter('ignore')
    first = F.sheet_xml('<row r="1"><c r="B1"><v>2</v></c></row><row r="2"><c r="B2"><f>B1*3</f><v>6</v></c></row>')
    second = F.sheet_xml('<row r="1"><c r="B1"><v>2</v></c></row><row r="2"><c r="B2"><f>B1*1000</f><v>2000</v></c></row>')
    base = F.package({})
    with zipfile.ZipFile(io.BytesIO(base)) as src, zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for i in src.infolist():
            if i.filename == 'xl/worksheets/sheet1.xml':
                z.writestr('xl/worksheets/sheet1.xml', first); z.writestr('xl/worksheets/sheet1.xml', second)
            else:
                z.writestr(i, src.read(i.filename))
    return buf.getvalue()


def _symlink_entry() -> bytes:
    import io, stat
    base = F.package({}); buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base)) as src, zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for i in src.infolist(): z.writestr(i, src.read(i.filename))
        zi = zipfile.ZipInfo('xl/media/link'); zi.create_system = 3; zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(zi, '/etc/passwd')
    return buf.getvalue()


class Watch:
    """Samples the server process tree RSS; kills the tree above the guard (protects the test machine)."""
    def __init__(self, srv: S.Server):
        self.srv, self.peak, self.tripped, self.stop_ = srv, 0, False, False
        self.t = threading.Thread(target=self.loop, daemon=True); self.t.start()

    def loop(self):
        while not self.stop_:
            try: kb = S.tree_rss_kb(self.srv.proc.pid)
            except Exception: kb = 0
            self.peak = max(self.peak, kb)
            if kb > MEM_GUARD_MB * 1024 and not self.tripped:
                self.tripped = True
                for d in S.descendants(self.srv.proc.pid): S._kill(d['pid'])
            time.sleep(0.2)

    def close(self):
        self.stop_ = True; self.t.join(2); return {'peak_tree_rss_mb': round(self.peak / 1024), 'memory_guard_tripped': self.tripped}


def _blockers(ra):
    b = ((ra.get('results') or {}).get('blocking_issues') or [])
    return [(x.get('code'), (x.get('message') or x.get('description') or '')[:200]) for x in b][:4] if ra.get('status') == 'blocked' else None


def run_case(srv: S.Server, c, case, L: Listener, tok: str) -> dict:
    data = case['data'] if case['data'] is not None else case['builder']()
    row = {'name': case['name'], 'expect': case['expect'], 'bytes': len(data)}
    hits0 = len(L.hits)
    w = Watch(srv); t0 = time.time()
    pid = S.project(c, case['name'][:60])
    try:
        r = S.upload(c, pid, case['filename'], data, case['category'])
    except Exception as e:
        row['upload'] = f'transport:{type(e).__name__}'; row.update(w.close()); return row
    row['upload_http'] = r.status_code; row['upload_error'] = S.err(r) if r.status_code >= 400 else None
    texts = [r.text]
    if r.status_code == 201:
        doc = r.json()['document']; sid = doc['id']; row['stored_name'] = doc.get('original_filename')
        if case['category'] == 'financial_workbook':
            row['flags'] = {'calculation_eligible': r.json().get('calculation_eligible'), 'issues': [i.get('code') or i.get('category') for i in doc.get('issues', [])]}
            a = c.post(f'/api/projects/{pid}/workbooks/{sid}/analysis')
            ra = S.wait_run(c, pid, a.json()['id'], 900) if a.status_code == 202 else {'status': f'http {a.status_code}', 'error': S.err(a)}
            row['analysis'] = {'status': ra['status'], 'error': ra.get('error'), 'ms': (ra.get('execution_metadata') or {}).get('duration_ms'), 'blockers': _blockers(ra)}
            if ra['status'] == 'succeeded':
                b = c.post(f'/api/projects/{pid}/workbooks/{sid}/baseline')
                rb = S.wait_run(c, pid, b.json()['id'], 900) if b.status_code == 202 else {'status': f'http {b.status_code}', 'error': S.err(b)}
                row['baseline'] = {'status': rb['status'], 'error': rb.get('error'), 'ms': (rb.get('execution_metadata') or {}).get('duration_ms')}
                texts.append(json.dumps(rb.get('results'), default=str))
                for path in ('', '/sheets', '/issues'):
                    texts.append(c.get(f'/api/projects/{pid}/workbooks/{sid}{path}').text)
                sh = c.get(f'/api/projects/{pid}/workbooks/{sid}/sheets')
                for s_ in (sh.json() if sh.status_code == 200 else [])[:3]:
                    nm = s_.get('name') if isinstance(s_, dict) else s_
                    cc = c.get(f'/api/projects/{pid}/workbooks/{sid}/cells', params={'sheet': nm}); texts.append(cc.text)
                    if case['name'] == 'zip_duplicate_part_names': row['cells_view'] = cc.text[:600]
                vals = c.get(f'/api/projects/{pid}/workbooks/{sid}/baseline/values', params={'cells': 'Data!A2,Data!B2'})
                texts.append(vals.text); row['baseline_values'] = vals.text[:400]
        elif case['category'] == 'tender_document':
            a = c.post(f'/api/projects/{pid}/tender/analysis', json={'use_ai': False})
            ra = S.wait_run(c, pid, a.json()['id'], 1200) if a.status_code == 202 else {'status': f'http {a.status_code}', 'error': S.err(a)}
            row['analysis'] = {'status': ra['status'], 'error': ra.get('error'), 'ms': (ra.get('execution_metadata') or {}).get('duration_ms'), 'blockers': _blockers(ra)}
            texts.append(c.get(f'/api/projects/{pid}/tender').text)
            if case.get('page_image'):
                w2 = Watch(srv); t1 = time.time()
                try:
                    im = c.get(f'/api/projects/{pid}/tender/pages/{case["page_image"]}/image', timeout=300)
                    row['page_image'] = {'http': im.status_code, 'bytes': len(im.content), 'error': S.err(im) if im.status_code >= 400 else None}
                except Exception as e:
                    row['page_image'] = {'transport': type(e).__name__}
                row['page_image'].update({'seconds': round(time.time() - t1, 1), **{('api_' + k): v for k, v in w2.close().items()}})
                row['page_image']['server_alive'] = srv.proc.poll() is None
        else:
            a = c.post(f'/api/projects/{pid}/market/analysis')
            ra = S.wait_run(c, pid, a.json()['id'], 900) if a.status_code == 202 else {'status': f'http {a.status_code}', 'error': S.err(a)}
            row['analysis'] = {'status': ra['status'], 'error': ra.get('error'), 'ms': (ra.get('execution_metadata') or {}).get('duration_ms'), 'blockers': _blockers(ra)}
            m = c.get(f'/api/projects/{pid}/market'); texts.append(m.text)
            if case['name'] == 'csv_formula_injection_cells':
                rec = c.get(f'/api/projects/{pid}/market/records', params={'limit': 50}); texts.append(rec.text)
                row['bidders_as_text'] = sorted({x['fields']['bidder']['original'] for x in rec.json().get('records', [])}) if rec.status_code == 200 else rec.text[:200]
        dl = c.get(f'/api/projects/{pid}/sources/{sid}/download')
        row['download'] = {'http': dl.status_code, 'content_disposition': dl.headers.get('content-disposition'), 'set_cookie': dl.headers.get('set-cookie'),
                           'identical': dl.content == data}
    row['seconds'] = round(time.time() - t0, 1)
    row.update(w.close())
    row['listener_hits'] = L.hits[hits0:]
    row['canary_leaked'] = any(tok in t for t in texts)
    row['server_alive'] = srv.proc.poll() is None
    if row.get('page_image') and (row['page_image'].get('api_memory_guard_tripped') or not row['page_image'].get('server_alive')): row['server_alive'] = False
    ok = row['server_alive'] and not row['memory_guard_tripped'] and not row['canary_leaked'] and not row['listener_hits']
    if case['expect'] == 'reject': ok = ok and (row['upload_http'] in (413, 422) or (row.get('analysis') or {}).get('status') == 'blocked')
    if row.get('upload_http', 0) >= 500 or (row.get('analysis') or {}).get('status') in ('harness_timeout',): ok = False
    if (row.get('analysis') or {}).get('error') and (row['analysis']['error'] or {}).get('code') == 'INTERNAL': row['internal_error'] = True
    row['safe'] = ok
    return row


def main(out, prefixes=()):
    work = Path(tempfile.mkdtemp(prefix='p6b-files-'))
    L = Listener(); tok, cdir = canary(work)
    cases = [c for c in build_cases(work, L, tok, cdir) if not prefixes or any(c['name'].startswith(p) for p in prefixes)]
    res = {'started': time.strftime('%Y-%m-%dT%H:%M:%S'), 'mem_guard_mb': MEM_GUARD_MB, 'cases': []}
    srv = S.Server(engine=True, PERCOLLATE_RUN_TIMEOUT_SECONDS='300', PERCOLLATE_LONG_RUN_TIMEOUT_SECONDS='600').start()
    try:
        c = srv.client(timeout=600); S.register(c, 'files@example.com')
        for case in cases:
            if srv.proc.poll() is not None:
                res['cases'].append({'name': case['name'], 'skipped': 'server died earlier'}); continue
            row = run_case(srv, c, case, L, tok)
            res['cases'].append(row)
            print(json.dumps({k: row.get(k) for k in ('name', 'safe', 'upload_http', 'upload_error', 'analysis', 'baseline', 'peak_tree_rss_mb', 'memory_guard_tripped', 'listener_hits', 'canary_leaked', 'seconds')}, default=str)[:600], flush=True)
            S.dump(Path(out), res)
        res['server_log_tracebacks'] = srv.log_tail(10_000_000).count('Traceback')
        res['orphan_soffice_after'] = len(S.soffice_processes(str(srv.data_dir)))
    finally:
        srv.stop()
        for p in S.processes_mentioning(str(srv.data_dir)): S._kill(p['pid'])
    res['unsafe'] = [r['name'] for r in res['cases'] if not r.get('safe')]
    S.dump(Path(out), res)
    print('UNSAFE:', res['unsafe'])


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:])
