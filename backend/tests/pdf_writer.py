"""Tiny dependency-free PDF writer for test fixtures: exact text placement (columns, footnotes, tables, headers), Helvetica.
Pages are lists of items; coordinates are points from the TOP-LEFT of an A4 page (595 x 842).
Also renders the same page spec to an image (Pillow) to simulate scans: resolution, rotation, skew, noise."""
from pathlib import Path

W, H = 595, 842


def _esc(s: str) -> str:
    return s.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')


class Page:
    def __init__(self): self.items = []
    def text(self, x, y, s, size=10, bold=False): self.items.append(('t', x, y, s, size, bold)); return self
    def line(self, x1, y1, x2, y2): self.items.append(('l', x1, y1, x2, y2)); return self
    def para(self, x, y, lines, size=10, leading=13, bold=False):
        for i, s in enumerate(lines): self.text(x, y + i * leading, s, size, bold)
        return y + len(lines) * leading


def write_pdf(pages: list[Page], path: Path) -> Path:
    objs = []
    def add(b: bytes) -> int: objs.append(b); return len(objs)
    f1 = add(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>')
    f2 = add(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>')
    pages_id = len(objs) + 1 + 2 * len(pages)          # reserve: content+page per page, then the Pages object
    kids = []
    for pg in pages:
        ops = []
        for it in pg.items:
            if it[0] == 't':
                _, x, y, s, size, bold = it
                ops.append(f'BT /{"F2" if bold else "F1"} {size} Tf 1 0 0 1 {x:.2f} {H - y - size:.2f} Tm ({_esc(s)}) Tj ET')
            else:
                _, x1, y1, x2, y2 = it
                ops.append(f'0.5 w {x1:.2f} {H - y1:.2f} m {x2:.2f} {H - y2:.2f} l S')
        data = '\n'.join(ops).encode('cp1252', errors='replace')
        c = add(b'<< /Length %d >>\nstream\n' % len(data) + data + b'\nendstream')
        kids.append(add(f'<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {W} {H}] /Contents {c} 0 R '
                        f'/Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R >> >> >>'.encode()))
    assert add(f'<< /Type /Pages /Kids [{" ".join(f"{k} 0 R" for k in kids)}] /Count {len(kids)} >>'.encode()) == pages_id
    cat = add(f'<< /Type /Catalog /Pages {pages_id} 0 R >>'.encode())
    out = bytearray(b'%PDF-1.4\n'); offs = []
    for i, o in enumerate(objs, start=1):
        offs.append(len(out)); out += f'{i} 0 obj\n'.encode() + o + b'\nendobj\n'
    x = len(out)
    out += f'xref\n0 {len(objs) + 1}\n0000000000 65535 f \n'.encode() + b''.join(f'{o:010d} 00000 n \n'.encode() for o in offs)
    out += f'trailer\n<< /Size {len(objs) + 1} /Root {cat} 0 R >>\nstartxref\n{x}\n%%EOF\n'.encode()
    path.write_bytes(bytes(out)); return path


FONT = '/System/Library/Fonts/Supplemental/Arial.ttf'
FONT_B = '/System/Library/Fonts/Supplemental/Arial Bold.ttf'
FONT_U = '/System/Library/Fonts/Supplemental/Arial Unicode.ttf'      # has the rupee sign


def render_image(pg: Page, dpi=300, rotate=0, skew=0.0, noise=0):
    from PIL import Image, ImageDraw, ImageFont
    import random
    sc = dpi / 72
    im = Image.new('L', (int(W * sc), int(H * sc)), 255); d = ImageDraw.Draw(im)
    for it in pg.items:
        if it[0] == 't':
            _, x, y, s, size, bold = it
            path = FONT_U if '₹' in s else (FONT_B if bold else FONT)
            d.text((x * sc, y * sc), s, fill=0, font=ImageFont.truetype(path, max(6, int(size * sc))))
        else:
            _, x1, y1, x2, y2 = it
            d.line((x1 * sc, y1 * sc, x2 * sc, y2 * sc), fill=0, width=max(1, int(sc * 0.6)))
    if noise:
        rnd = random.Random(7); px = im.load()
        for _ in range(noise): px[rnd.randrange(im.width), rnd.randrange(im.height)] = 0
    if skew: im = im.rotate(skew, resample=3, expand=False, fillcolor=255)
    if rotate: im = im.rotate(rotate, expand=True, fillcolor=255)
    return im


def write_scanned_pdf(pages: list[Page], path: Path, dpi=300, rotate=0, skew=0.0, noise=0) -> Path:
    ims = [render_image(p, dpi, rotate, skew, noise).convert('RGB') for p in pages]
    ims[0].save(path, 'PDF', resolution=dpi, save_all=True, append_images=ims[1:])
    return path


def merge(paths: list[Path], out: Path) -> Path:
    import pypdfium2 as pdfium
    dst = pdfium.PdfDocument.new()
    for p in paths:
        src = pdfium.PdfDocument(str(p)); dst.import_pages(src); src.close()
    dst.save(str(out)); dst.close(); return out


def write_scanned_with_text_layer(pages: list[Page], layers: list[Page], path: Path, dpi=200) -> Path:
    """A 'searchable scan' as produced by scanners: each page is a full-page JPEG with an INVISIBLE text layer (render mode 3)
    drawn from `layers` (which may deliberately differ from the image, like an OCR misread)."""
    import io
    objs = []
    def add(b: bytes) -> int: objs.append(b); return len(objs)
    f1 = add(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>')
    pages_id = len(objs) + 1 + 3 * len(pages)
    kids = []
    for pg, layer in zip(pages, layers):
        im = render_image(pg, dpi).convert('RGB'); buf = io.BytesIO(); im.save(buf, 'JPEG', quality=85); jpg = buf.getvalue()
        img = add(b'<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n'
                  % (im.width, im.height, len(jpg)) + jpg + b'\nendstream')
        ops = [f'q {W} 0 0 {H} 0 0 cm /Im0 Do Q']
        for it in layer.items:
            if it[0] == 't':
                _, x, y, s, size, bold = it
                ops.append(f'BT 3 Tr /F1 {size} Tf 1 0 0 1 {x:.2f} {H - y - size:.2f} Tm ({_esc(s)}) Tj ET')
        data = '\n'.join(ops).encode('cp1252', errors='replace')
        c = add(b'<< /Length %d >>\nstream\n' % len(data) + data + b'\nendstream')
        kids.append(add(f'<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {W} {H}] /Contents {c} 0 R '
                        f'/Resources << /Font << /F1 {f1} 0 R >> /XObject << /Im0 {img} 0 R >> >> >>'.encode()))
    assert add(f'<< /Type /Pages /Kids [{" ".join(f"{k} 0 R" for k in kids)}] /Count {len(kids)} >>'.encode()) == pages_id
    cat = add(f'<< /Type /Catalog /Pages {pages_id} 0 R >>'.encode())
    out = bytearray(b'%PDF-1.4\n'); offs = []
    for i, o in enumerate(objs, start=1):
        offs.append(len(out)); out += f'{i} 0 obj\n'.encode() + o + b'\nendobj\n'
    x = len(out)
    out += f'xref\n0 {len(objs) + 1}\n0000000000 65535 f \n'.encode() + b''.join(f'{o:010d} 00000 n \n'.encode() for o in offs)
    out += f'trailer\n<< /Size {len(objs) + 1} /Root {cat} 0 R >>\nstartxref\n{x}\n%%EOF\n'.encode()
    path.write_bytes(bytes(out)); return path
