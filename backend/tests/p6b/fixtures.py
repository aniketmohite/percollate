"""Phase 6B inputs. All generated (development-authored) or built from Phase 6A builders with independent oracles; never the
supplied assessment files. Adversarial files are constructed from their written specification (what each attack is), not
from the application's parser behaviour."""
import csv, io, zipfile, zlib
from pathlib import Path

from tests.p6a import markets as M
from tests.p6a import tenders as T
from tests.p6a import workbooks as W
from tests.pdf_writer import Page, write_pdf


def model(out: Path, name='V01', cached=True) -> tuple[Path, dict]:
    """An independent financial model (Phase 6A builder) with its plain-Python oracle; optionally with Excel-like cached values."""
    out.mkdir(parents=True, exist_ok=True)
    spec = W.DEV['V01_rows_timeline_alt_terms'] if name == 'V01' else W.DEV.get(name) or W.DEV2[name]
    raw = out / 'raw' / f'{name}.xlsx'; raw.parent.mkdir(exist_ok=True)
    meta = W.build(raw, spec)
    p = W.with_cache(raw, out) if cached else raw
    return p, meta


def tender(out: Path) -> Path:
    return T.u1_tender(out / 'tender_u1.pdf')


def market_csv(out: Path) -> Path:
    p = out / 'bids.csv'; M.m3_csv(p); return p


def market_xlsx(out: Path) -> Path:
    p = out / 'bids.xlsx'; M.m1_tidy(p); return p


# ---------------------------------------------------------------- minimal OOXML package builder (for adversarial parts)
CT = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
      '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
      '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
WB = ('<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>')
WBRELS = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
          '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
          '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>')
NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


def sheet_xml(rows: str, prolog: str = '') -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?>{prolog}<worksheet {NS}><sheetData>{rows}</sheetData></worksheet>'


def sst_xml(items: list[str], prolog: str = '') -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?>{prolog}<sst {NS} count="{len(items)}" uniqueCount="{len(items)}">' + ''.join(f'<si><t>{t}</t></si>' for t in items) + '</sst>'


def package(parts: dict, compression=zipfile.ZIP_DEFLATED, level=6) -> bytes:
    base = {'[Content_Types].xml': CT, '_rels/.rels': RELS, 'xl/workbook.xml': WB, 'xl/_rels/workbook.xml.rels': WBRELS,
            'xl/worksheets/sheet1.xml': sheet_xml('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><v>2</v></c></row>'
                                                  '<row r="2"><c r="B2"><f>B1*3</f><v>6</v></c></row>'),
            'xl/sharedStrings.xml': sst_xml(['Label'])}
    base.update(parts)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression, compresslevel=level) as z:
        for n, x in base.items():
            if x is None: continue
            z.writestr(n, x if isinstance(x, (bytes, bytearray)) else x.encode('utf-8'))
    return buf.getvalue()


LAUGHS = ('<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol1 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">'
          + ''.join(f'<!ENTITY lol{i} "' + f'&lol{i-1};' * 10 + '">' for i in range(2, 10)) + ']>')


def xxe_prolog(target: str) -> str:
    return f'<!DOCTYPE x [<!ENTITY xxe SYSTEM "{target}">]>'


def huge_cells_sheet(n_cells: int, cols: int = 20, formulas_every: int = 0) -> str:
    """Valid sheet XML with n populated numeric cells (optionally some formulas). Highly compressible - like real data."""
    from app.workbook.refs import num2col
    out, k, r = [], 0, 1
    while k < n_cells:
        cells = []
        for c in range(1, cols + 1):
            if k >= n_cells: break
            ref = f'{num2col(c)}{r}'
            if formulas_every and k % formulas_every == 0 and r > 1:
                cells.append(f'<c r="{ref}"><f>{num2col(c)}{r-1}+1</f><v>{r}</v></c>')
            else:
                cells.append(f'<c r="{ref}"><v>{r * 7 + c}</v></c>')
            k += 1
        out.append(f'<row r="{r}">' + ''.join(cells) + '</row>'); r += 1
    return sheet_xml(''.join(out))


# ---------------------------------------------------------------- PDF adversarial builders
def pdf_raw(objects: list[bytes], root: int = 1) -> bytes:
    out = bytearray(b'%PDF-1.4\n'); offs = []
    for i, o in enumerate(objects, start=1):
        offs.append(len(out)); out += f'{i} 0 obj\n'.encode() + o + b'\nendobj\n'
    x = len(out)
    out += f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode() + b''.join(f'{o:010d} 00000 n \n'.encode() for o in offs)
    out += f'trailer\n<< /Size {len(objects) + 1} /Root {root} 0 R >>\nstartxref\n{x}\n%%EOF\n'.encode()
    return bytes(out)


def pdf_flate_bomb(decompressed_mb: int) -> bytes:
    """One page whose content stream inflates to `decompressed_mb` MB of whitespace (compressed ~1000:1)."""
    co = zlib.compressobj(9); chunk = b' ' * (1 << 20); comp = b''
    for _ in range(decompressed_mb): comp += co.compress(chunk)
    comp += co.flush()
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>',
            b'<< /Length %d /Filter /FlateDecode >>\nstream\n' % len(comp) + comp + b'\nendstream']
    return pdf_raw(objs)


def pdf_many_pages(n: int, text='Clause text') -> bytes:
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', None, b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    kids = []
    words = ['capacity', 'tariff', 'security', 'commissioning', 'allocation', 'bidder', 'evaluation', 'payment', 'deadline', 'penalty']
    for i in range(n):
        body = [f'{i + 1}.{k} {text} {words[(i + k) % 10]} and {words[(i * 3 + k) % 10]} within {(i * 7 + k) % 90 + 10} days.' for k in range(1, 6)]
        data = ('BT /F1 10 Tf 72 500 Td 14 TL ' + ' '.join(f'({b}) Tj T*' for b in body) + ' ET').encode()
        objs.append(b'<< /Length %d >>\nstream\n' % len(data) + data + b'\nendstream'); c = len(objs)
        objs.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {c} 0 R /Resources << /Font << /F1 3 0 R >> >> >>'.encode())
        kids.append(len(objs))
    objs[1] = f'<< /Type /Pages /Kids [{" ".join(f"{k} 0 R" for k in kids)}] /Count {n} >>'.encode()
    return pdf_raw(objs)


def pdf_huge_mediabox(points: int = 14400) -> bytes:
    """Maximum PDF page size (200 inches square) with no text: drives the scanned-page / OCR rendering path."""
    data = b'0 0 1 rg 0 0 10 10 re f'
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {points} {points}] /Contents 4 0 R >>'.encode(),
            b'<< /Length %d >>\nstream\n' % len(data) + data + b'\nendstream']
    return pdf_raw(objs)


def pdf_huge_scanned_page(points: int = 14400) -> bytes:
    """A maximum-size page that is one embedded image (a 'scan'): no text layer, so OCR renders it. The image itself is tiny."""
    img = zlib.compress(b'\xff' * (64 * 64))
    data = f'q {points} 0 0 {points} 0 0 cm /Im1 Do Q'.encode()
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {points} {points}] /Contents 4 0 R /Resources << /XObject << /Im1 5 0 R >> >> >>'.encode(),
            b'<< /Length %d >>\nstream\n' % len(data) + data + b'\nendstream',
            b'<< /Type /XObject /Subtype /Image /Width 64 /Height 64 /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n' % len(img) + img + b'\nendstream']
    return pdf_raw(objs)


def pdf_text_then(page2: str, points: int = 14400, bomb_mb: int = 1024) -> bytes:
    """Page 1: ordinary readable tender text (so analysis succeeds). Page 2: either a maximum-size page with text ('huge')
    or a normal page whose content stream inflates to `bomb_mb` MB ('bomb')."""
    lines = ['Request for Selection of Solar Power Developers', '1. The total capacity offered is 500 MW.', '2. The minimum bid quantity is 50 MW.',
             '3. The ceiling tariff is INR 3.10 per kWh.', '4. The PPA term is 25 years from the commercial operation date.']
    t1 = ('BT /F1 11 Tf 72 760 Td 16 TL ' + ' '.join(f'({x}) Tj T*' for x in lines) + ' ET').encode()
    if page2 == 'huge':
        c2 = ('BT /F1 11 Tf 72 %d Td (Annexure: site layout drawing, sheet 1 of 1.) Tj ET' % (points - 100)).encode(); box2 = points; filt = b''
    else:
        co = zlib.compressobj(9); comp = b''
        for _ in range(bomb_mb): comp += co.compress(b' ' * (1 << 20))
        c2 = comp + co.flush(); box2 = 842; filt = b' /Filter /FlateDecode'
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 7 0 R >> >> >>',
            b'<< /Length %d >>\nstream\n' % len(t1) + t1 + b'\nendstream',
            f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {box2} {box2}] /Contents 6 0 R /Resources << /Font << /F1 7 0 R >> >> >>'.encode(),
            b'<< /Length %d' % len(c2) + filt + b' >>\nstream\n' + c2 + b'\nendstream',
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    return pdf_raw(objs)


def pdf_deep_nesting(depth: int = 100000) -> bytes:
    deep = b'[' * depth + b']' * depth
    objs = [b'<< /Type /Catalog /Pages 2 0 R /X ' + deep + b' >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>']
    return pdf_raw(objs)


def pdf_text(lines: list[str]) -> bytes:
    import tempfile
    pg = Page(); pg.para(60, 60, lines)
    p = Path(tempfile.mkdtemp()) / 'x.pdf'; write_pdf([pg], p); return p.read_bytes()


# ---------------------------------------------------------------- CSV adversarial builders
def csv_bytes(rows: list[list], delimiter=',') -> bytes:
    buf = io.StringIO(); csv.writer(buf, delimiter=delimiter).writerows(rows); return buf.getvalue().encode()


HEADER = ['Auction ID', 'Bidder', 'Quoted Capacity (MW)', 'Final Tariff (INR/kWh)', 'Capacity Awarded (MW)', 'Auction Date']


def csv_many_rows(n: int) -> bytes:
    rows = [HEADER] + [[f'A-{i // 10:05d}', f'Bidder {i % 10}', 100, round(2.5 + (i % 37) / 100, 2), 100 if i % 3 else 0, '2025-01-15'] for i in range(n)]
    return csv_bytes(rows)


def csv_giant_field(mb: float) -> bytes:
    return csv_bytes([HEADER, ['A-1', 'X' * int(mb * 1024 * 1024), 100, 2.5, 100, '2025-01-15'], ['A-1', 'B', 100, 2.6, 0, '2025-01-15']])
