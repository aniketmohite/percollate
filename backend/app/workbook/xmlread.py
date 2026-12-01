"""Fast, read-only, stdlib XLSX value reader (streams sheet XML). Used to read SAVED values from uploads and FRESH values
from LibreOffice output. Never writes. Values: float | str | bool | Err('#DIV/0!') | None."""
import posixpath, re, zipfile
import xml.etree.ElementTree as ET

M = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


class Err(str):
    """Spreadsheet error value as reported by the producing application (not normalised to Excel codes)."""


def sheet_parts(z: zipfile.ZipFile) -> dict[str, str]:
    wb = ET.fromstring(z.read('xl/workbook.xml'))
    rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
    out = {}
    for s in wb.find(M + 'sheets'):
        t = rels[s.get(R + 'id')]
        out[s.get('name')] = t.lstrip('/') if t.startswith('/') else posixpath.normpath(posixpath.join('xl', t))
    return out


def _shared(z: zipfile.ZipFile) -> list[str]:
    if 'xl/sharedStrings.xml' not in z.namelist(): return []
    out = []
    for _, el in ET.iterparse(z.open('xl/sharedStrings.xml')):
        if el.tag == M + 'si':
            out.append(''.join(t.text or '' for t in el.iter(M + 't'))); el.clear()
    return out


def read_values(path, wanted: set[str] | None = None, formulas_only: bool = False) -> dict[str, object]:
    """Return {'Sheet!A1': value}. wanted=None -> all cells (or all formula cells if formulas_only)."""
    by_sheet: dict[str, set[str]] | None = None
    if wanted is not None:
        by_sheet = {}
        for k in wanted:
            s, a = k.rsplit('!', 1); by_sheet.setdefault(s, set()).add(a)
    out = {}
    with zipfile.ZipFile(path) as z:
        sst = _shared(z)
        for name, part in sheet_parts(z).items():
            if by_sheet is not None and name not in by_sheet: continue
            want = by_sheet[name] if by_sheet is not None else None
            for _, el in ET.iterparse(z.open(part)):
                if el.tag != M + 'c': continue
                ref = el.get('r')
                if want is not None and ref not in want: el.clear(); continue
                f = el.find(M + 'f')
                if formulas_only and f is None: el.clear(); continue
                t = el.get('t', 'n'); v = el.findtext(M + 'v')
                if t == 's' and v is not None: val = sst[int(v)]
                elif t == 'inlineStr': val = ''.join(x.text or '' for x in el.iter(M + 't'))
                elif t == 'b': val = (v == '1') if v is not None else None
                elif t == 'e': val = Err(v) if v is not None else Err('#ERROR')
                elif t == 'str': val = v if v is not None else ''
                else:
                    try: val = float(v) if v not in (None, '') else None
                    except ValueError: val = v
                out[f'{name}!{ref}'] = val
                el.clear()
    return out


def is_error(v) -> bool:
    return isinstance(v, Err) or (isinstance(v, str) and (v.startswith('#') or v.startswith('Err:')) and len(v) < 16)
