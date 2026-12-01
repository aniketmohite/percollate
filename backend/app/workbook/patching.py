"""Byte-level patches applied to a COPY of a workbook (never the original). All other package parts stay byte-identical.

value patch  : existing constant cell -> new constant (inputs / scenario edits)
formula patch: existing cell -> new formula (approved corrections only), after validate_formula()
Preconditions (expected original content) are checked by the caller against the analysed structure.
"""
import io, re, zipfile

from app.workbook.refs import parse
from app.workbook.xmlread import sheet_parts

DENY_FUNCTIONS = {'WEBSERVICE', 'FILTERXML', 'HYPERLINK', 'CALL', 'REGISTER', 'REGISTER.ID', 'EXEC', 'RTD', 'DDE', 'DDEAUTO',
                  'INFO', 'CELL', 'IMAGE', 'STOCKHISTORY', 'EUROCONVERT', 'SQL.REQUEST'}


class PatchError(ValueError):
    pass


def validate_formula(formula: str, sheets: set[str], names: set[str]) -> str:
    f = formula.strip()
    if not f.startswith('='): f = '=' + f
    if len(f) > 4000: raise PatchError('formula too long')
    if '|' in f: raise PatchError('DDE-style references are not allowed')
    if f.count('(') != f.count(')') or f.count('"') % 2: raise PatchError('unbalanced parentheses or quotes')
    p = parse(f)
    bad = p.functions & DENY_FUNCTIONS
    if bad: raise PatchError(f'function(s) not allowed in corrections: {", ".join(sorted(bad))}')
    for r in p.refs:
        if r.kind in ('external', 'table'): raise PatchError('external or structured references are not allowed in corrections')
        if r.kind in ('cell', 'range') and r.sheet and r.sheet not in sheets: raise PatchError(f'unknown sheet {r.sheet!r}')
        if r.kind == 'name' and r.text.upper() not in names: raise PatchError(f'unknown name {r.text!r}')
    if p.has_error_literal: raise PatchError('formula contains #REF!')
    return f


def _cell_re(ref: str):
    # SpreadsheetML elements may carry a namespace prefix (<x:c r="B6">, written by some generators); the prefix is kept.
    return re.compile(r'<(?P<p>(?:[A-Za-z_][\w.-]*:)?)c\b(?=[^>]*\br="%s")(?P<attrs>[^>]*?)(?:/>|>(?P<body>.*?)</(?P=p)c>)' % re.escape(ref), re.S)


def _esc(s: str) -> str:
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _set(xml: str, ref: str, value=None, formula: str | None = None) -> str:
    m = _cell_re(ref).search(xml)
    if not m: raise PatchError(f'cell {ref} does not exist in the workbook')
    p = m.group('p')
    body = m.group('body') or ''
    attrs = re.sub(r'\s+t="[^"]*"', '', m.group('attrs'))
    if re.search(r'<(?:[\w.-]+:)?f\b[^>]*\bt="shared"[^>]*\bref=', body):
        raise PatchError(f'cell {ref} anchors a shared formula; patching it is not supported')
    if formula is None and re.search(r'<(?:[\w.-]+:)?f\b', body):
        raise PatchError(f'cell {ref} holds a formula; only constant inputs can be edited')
    if formula is not None:
        new = f'<{p}c{attrs}><{p}f>{_esc(formula[1:] if formula.startswith("=") else formula)}</{p}f></{p}c>'
    elif isinstance(value, bool):
        new = f'<{p}c{attrs} t="b"><{p}v>{int(value)}</{p}v></{p}c>'
    elif isinstance(value, (int, float)):
        new = f'<{p}c{attrs}><{p}v>{repr(float(value))}</{p}v></{p}c>'
    elif isinstance(value, str):
        new = f'<{p}c{attrs} t="inlineStr"><{p}is><{p}t>{_esc(value)}</{p}t></{p}is></{p}c>'
    else:
        raise PatchError('unsupported value type')
    return xml[:m.start()] + new + xml[m.end():]


def apply(src: bytes, values: dict[str, object] | None = None, formulas: dict[str, str] | None = None) -> bytes:
    """values/formulas keyed 'Sheet!A1'. Returns new package bytes."""
    zin = zipfile.ZipFile(io.BytesIO(src))
    parts = sheet_parts(zin)
    edits: dict[str, list] = {}
    for k, v in (values or {}).items():
        sh, a = k.rsplit('!', 1)
        if sh not in parts: raise PatchError(f'sheet {sh!r} not found')
        edits.setdefault(parts[sh], []).append((a, v, None))
    for k, f in (formulas or {}).items():
        sh, a = k.rsplit('!', 1)
        if sh not in parts: raise PatchError(f'sheet {sh!r} not found')
        edits.setdefault(parts[sh], []).append((a, None, f))
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zo:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename in edits:
                xml = data.decode('utf-8')
                for a, v, f in edits[info.filename]: xml = _set(xml, a, v, f)
                data = xml.encode('utf-8')
            zo.writestr(info, data)
    return out.getvalue()
