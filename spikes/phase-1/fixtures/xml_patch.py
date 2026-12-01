"""Minimal byte-level XLSX patching (no openpyxl round-trip, so all other parts stay byte-identical).
Used to build cache-state fixtures and, in the LibreOffice adapter, to apply validated input overrides to a COPY."""
import posixpath, re, zipfile, io
import xml.etree.ElementTree as ET

M = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def sheet_parts(zbytes):
    z = zipfile.ZipFile(io.BytesIO(zbytes))
    wb = ET.fromstring(z.read('xl/workbook.xml'))
    rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
    out = {}
    for s in wb.find(M + 'sheets'):
        t = rels[s.get(R + 'id')]
        out[s.get('name')] = t.lstrip('/') if t.startswith('/') else posixpath.normpath(posixpath.join('xl', t))
    return out


def rewrite(zbytes, edits):
    """edits: {part_name: fn(str)->str}. Returns new zip bytes; untouched parts copied verbatim."""
    zin = zipfile.ZipFile(io.BytesIO(zbytes)); buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename in edits:
                data = edits[info.filename](data.decode('utf-8')).encode('utf-8')
            zout.writestr(info, data)
    return buf.getvalue()


_cell_re = lambda ref: re.compile(r'<c r="%s"(?P<attrs>[^>]*?)(?:/>|>(?P<body>.*?)</c>)' % re.escape(ref), re.S)


def set_constant(xml, ref, value):
    """Replace the value of an existing CONSTANT cell. Refuses formula cells and missing cells."""
    m = _cell_re(ref).search(xml)
    if not m: raise KeyError(f'cell {ref} not present; only existing constant cells may be overridden')
    body = m.group('body') or ''
    if '<f' in body: raise ValueError(f'cell {ref} holds a formula; overrides are restricted to inputs')
    attrs = re.sub(r'\s+t="[^"]*"', '', m.group('attrs'))
    if isinstance(value, str):
        esc = value.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        new = f'<c r="{ref}"{attrs} t="inlineStr"><is><t>{esc}</t></is></c>'
    elif isinstance(value, bool):
        new = f'<c r="{ref}"{attrs} t="b"><v>{int(value)}</v></c>'
    else:
        new = f'<c r="{ref}"{attrs}><v>{repr(float(value))}</v></c>'
    return xml[:m.start()] + new + xml[m.end():]


def set_cached(xml, ref, value):
    """Overwrite the cached <v> of a FORMULA cell (used to fabricate wrong/stale caches)."""
    m = _cell_re(ref).search(xml)
    if not m or '<f' not in (m.group('body') or ''): raise ValueError(f'{ref} is not a formula cell')
    body = re.sub(r'<v>.*?</v>', f'<v>{value}</v>', m.group('body'), flags=re.S)
    return xml[:m.start()] + f'<c r="{ref}"{m.group("attrs")}>{body}</c>' + xml[m.end():]


def strip_formula_caches(xml):
    """Remove cached values from every formula cell."""
    def fix(m):
        body = m.group(2)
        if '<f' not in body: return m.group(0)
        body = re.sub(r'<v>.*?</v>|<v/>', '', body, flags=re.S)
        attrs = re.sub(r'\s+t="(?:str|e|b|n)"', '', m.group(1))
        return f'<c{attrs}>{body}</c>'
    return re.sub(r'<c(\s[^>]*?)>(.*?)</c>', fix, xml, flags=re.S)


def apply_overrides(zbytes, overrides):
    """overrides: {(sheet, ref): value} -> new bytes (constant cells only)."""
    parts = sheet_parts(zbytes); edits = {}
    by_part = {}
    for (sheet, ref), v in overrides.items():
        if sheet not in parts: raise KeyError(f'sheet {sheet!r} not in workbook')
        by_part.setdefault(parts[sheet], []).append((ref, v))
    for part, items in by_part.items():
        def fn(xml, items=items):
            for ref, v in items: xml = set_constant(xml, ref, v)
            return xml
        edits[part] = fn
    return rewrite(zbytes, edits)
