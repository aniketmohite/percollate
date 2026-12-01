"""Formula reference extraction and relative (R1C1-style) normalisation. Generic: no workbook-specific knowledge.

Recognises: same-sheet and cross-sheet cell/range refs (absolute/relative, quoted sheet names), whole rows/columns,
defined names, structured table references, external workbook references and dynamic functions (INDIRECT, OFFSET...).
String literals are skipped. Anything it cannot classify is reported as unresolved by the graph builder.
"""
import re
from dataclasses import dataclass, field

DYNAMIC_FUNCTIONS = {'INDIRECT', 'OFFSET', 'INDEX_DYNAMIC'}       # INDEX over static ranges is static
VOLATILE_FUNCTIONS = {'NOW', 'TODAY', 'RAND', 'RANDBETWEEN', 'RANDARRAY', 'INFO', 'CELL'}

_SHEET = r"(?:'(?P<qs>(?:[^']|'')+)'|(?P<us>[A-Za-z_À-￿][\w.À-￿]*))!"
_CELL = r"\$?[A-Z]{1,3}\$?\d{1,7}"
_TOKEN = re.compile(
    r'(?P<str>"(?:[^"]|"")*")'
    r"|(?P<ext>(?:'?\[[^\]]+\][^'!]*'?|\[\d+\][^!]*)!(?:" + _CELL + r"(?::" + _CELL + r")?|[A-Za-z_][\w.]*))"
    r"|(?P<ref>(?:" + _SHEET + r")?(?<![A-Za-z0-9_.$])(?P<a>" + _CELL + r")(?::(?P<b>" + _CELL + r"))?(?![A-Za-z0-9_(\[]))"
    r"|(?P<cols>(?:" + _SHEET.replace('qs', 'qs2').replace('us', 'us2') + r")?(?<![A-Za-z0-9_.$])\$?(?P<c1>[A-Z]{1,3}):\$?(?P<c2>[A-Z]{1,3})(?![A-Za-z0-9_(]))"
    r"|(?P<rows>(?:" + _SHEET.replace('qs', 'qs3').replace('us', 'us3') + r")?(?<![A-Za-z0-9_.$])\$?(?P<r1>\d{1,7}):\$?(?P<r2>\d{1,7})(?![\d.]))"
    r"|(?P<table>[A-Za-z_][\w.]*\[[^\]]*(?:\[[^\]]*\][^\]]*)*\])"
    r"|(?P<func>[A-Za-z_][\w.]*)\("
    r"|(?P<name>(?<![A-Za-z0-9_.$#])[A-Za-z_\\][\w.]*(?![\w(]))"
)
MAX_ROW, MAX_COL = 1048576, 16384


def col2num(c: str) -> int:
    n = 0
    for ch in c: n = n * 26 + ord(ch) - 64
    return n


def num2col(n: int) -> str:
    s = ''
    while n: n, r = divmod(n - 1, 26); s = chr(65 + r) + s
    return s


def split_cell(a: str) -> tuple[int, int, bool, bool]:
    m = re.match(r'(\$?)([A-Z]{1,3})(\$?)(\d+)$', a)
    return int(m.group(4)), col2num(m.group(2)), bool(m.group(1)), bool(m.group(3))


@dataclass
class Ref:
    kind: str                     # cell | range | name | table | external
    sheet: str | None = None
    r1: int = 0; c1: int = 0; r2: int = 0; c2: int = 0
    text: str = ''


@dataclass
class Parsed:
    refs: list[Ref] = field(default_factory=list)
    functions: set[str] = field(default_factory=set)
    has_error_literal: bool = False


def _sheet(m, q='qs', u='us'):
    qs, us = m.group(q), m.group(u)
    return qs.replace("''", "'") if qs is not None else us


def parse(formula: str) -> Parsed:
    f = formula[1:] if formula.startswith('=') else formula
    out = Parsed(has_error_literal='#REF!' in f.upper())
    for m in _TOKEN.finditer(f):
        k = m.lastgroup
        if m.group('str') is not None: continue
        if m.group('ext') is not None:
            out.refs.append(Ref('external', text=m.group('ext'))); continue
        if m.group('ref') is not None:
            sh = _sheet(m); r1, c1, _, _ = split_cell(m.group('a'))
            if m.group('b'):
                r2, c2, _, _ = split_cell(m.group('b'))
                out.refs.append(Ref('range', sh, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2), m.group('ref')))
            else:
                out.refs.append(Ref('cell', sh, r1, c1, r1, c1, m.group('ref')))
            continue
        if m.group('cols') is not None:
            a, b = col2num(m.group('c1')), col2num(m.group('c2'))
            out.refs.append(Ref('range', _sheet(m, 'qs2', 'us2'), 1, min(a, b), MAX_ROW, max(a, b), m.group('cols'))); continue
        if m.group('rows') is not None:
            a, b = int(m.group('r1')), int(m.group('r2'))
            out.refs.append(Ref('range', _sheet(m, 'qs3', 'us3'), min(a, b), 1, max(a, b), MAX_COL, m.group('rows'))); continue
        if m.group('table') is not None:
            out.refs.append(Ref('table', text=m.group('table'))); continue
        if m.group('func') is not None:
            fn = m.group('func').upper()
            for p in ('_XLFN._XLWS.', '_XLFN.', '_XLWS.'):
                if fn.startswith(p): fn = fn[len(p):]
            out.functions.add(fn); continue
        if m.group('name') is not None:
            nm = m.group('name')
            if nm.upper() in ('TRUE', 'FALSE') or nm.startswith('_xlpm.'): continue
            out.refs.append(Ref('name', text=nm))
    return out


_REL = re.compile(r'(?P<str>"(?:[^"]|"")*")|(?P<pre>' + _SHEET + r')?(?<![A-Za-z0-9_.$])(?P<cell>' + _CELL + r')(?![A-Za-z0-9_(])')


def to_relative(formula: str, row: int, col: int) -> str:
    """Normalise refs relative to (row, col): relative parts become offsets, absolute parts stay. Used for pattern checks."""
    def sub(m):
        if m.group('str') is not None: return m.group('str')
        r, c, ca, ra = split_cell(m.group('cell'))
        cs = f'C{c}' if ca else f'C[{c - col}]'
        rs = f'R{r}' if ra else f'R[{r - row}]'
        return (m.group('pre') or '') + rs + cs
    f = formula[1:] if formula.startswith('=') else formula
    return _REL.sub(sub, f).replace(' ', '')


def key(sheet: str, row: int, col: int) -> str:
    return f'{sheet}!{num2col(col)}{row}'


def parse_key(k: str) -> tuple[str, int, int]:
    sheet, a = k.rsplit('!', 1)
    if sheet.startswith("'") and sheet.endswith("'"): sheet = sheet[1:-1].replace("''", "'")
    r, c, _, _ = split_cell(a.replace('$', '').upper())
    return sheet, r, c


def parse_range_text(text: str) -> tuple[int, int, int, int]:
    a, _, b = text.replace('$', '').upper().partition(':')
    r1, c1, _, _ = split_cell(a); r2, c2, _, _ = split_cell(b or a)
    return min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)


def divides_by_100(formula: str, target: str, formula_sheet: str) -> bool:
    """True if the formula references `target` ('Sheet!A1') immediately followed by '/100' (whole-number percent use)."""
    sh, r, c = parse_key(target)
    col = num2col(c)
    sheet_pat = "(?:'" + re.escape(sh.replace("'", "''")) + "'|" + re.escape(sh) + ")!"
    pre = '(?:' + sheet_pat + ')' + ('?' if sh == formula_sheet else '')
    rx = re.compile(r'(?<![A-Za-z0-9_.$])' + pre + r'\$?' + col + r'\$?' + str(r) + r'(?![0-9])\s*/\s*100(?![0-9.])')
    return bool(rx.search(formula or ''))
