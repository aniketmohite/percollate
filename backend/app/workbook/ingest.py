"""Generic structural ingestion of an unfamiliar workbook (openpyxl for structure; never used to calculate).

Produces a JSON-serialisable structure with provenance (sheet + A1 coordinates) for every populated cell. Iterates only
cells that actually exist in the file (sparse), never formatted-but-empty rectangles. Limits are enforced before and
during loading; exceeding them yields a structured LimitExceeded error rather than a partial silent result.
"""
import re, zipfile
from datetime import date, datetime, time as dtime

import openpyxl
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

from app.workbook.refs import num2col
from app.workbook.xmlread import read_values, is_error


class LimitExceeded(Exception):
    pass


CURRENCY_TOKENS = ('₹', '$', '€', '£', '¥', 'INR', 'Rs', 'USD', 'EUR')


def _rgb(color) -> str | None:
    try:
        if color is not None and color.type == 'rgb' and isinstance(color.rgb, str): return color.rgb[-6:].upper()
    except Exception:
        pass
    return None


def _fmt_kind(nf: str | None, is_date: bool) -> str | None:
    if not nf or nf == 'General': return None
    if is_date: return 'date'
    if '%' in nf: return 'percent'
    if any(t in nf for t in CURRENCY_TOKENS): return 'currency'
    return 'number'


def _plain(v):
    if isinstance(v, (datetime, date, dtime)): return v.isoformat()
    return v


_CELL = re.compile(rb'<(?:\w+:)?c\b[^>]*?(/?)>')
_FORMULA = re.compile(rb'<(?:\w+:)?f\b')
DECLARED_CELLS_FACTOR = 3          # formatted-but-empty cells also cost memory when loaded; allow 3x the populated limit


def precount(z: zipfile.ZipFile, limits: dict) -> dict:
    """Stream every worksheet part and count cells BEFORE anything is loaded into memory (Phase 6B: limits were checked only
    after openpyxl had built every cell object - 2.5 GB for a 6-million-cell upload). Constant memory, ~1 s per 100 MB of XML."""
    populated = declared = formulas = 0
    for info in z.infolist():
        if not (info.filename.startswith('xl/worksheets/') and info.filename.endswith('.xml')): continue
        tail = b''
        with z.open(info) as f:
            while chunk := f.read(1 << 20):
                buf = tail + chunk
                cut = buf.rfind(b'<')                             # never split a tag between chunks
                cut = cut if cut > 0 else len(buf)
                part, tail = buf[:cut], buf[cut:]
                for m in _CELL.finditer(part):
                    declared += 1
                    if not m.group(1): populated += 1
                formulas += len(_FORMULA.findall(part))
                if populated > limits['max_cells']:
                    raise LimitExceeded(f'more than {limits["max_cells"]} populated cells')
                if formulas > limits['max_formulas']:
                    raise LimitExceeded(f'more than {limits["max_formulas"]} formulas')
                if declared > limits['max_cells'] * DECLARED_CELLS_FACTOR:
                    raise LimitExceeded(f'more than {limits["max_cells"] * DECLARED_CELLS_FACTOR} cells (including formatted empty cells)')
            for m in _CELL.finditer(tail):
                declared += 1; populated += 0 if m.group(1) else 1
    return {'populated': populated, 'declared': declared, 'formulas': formulas}


def ingest(path, limits: dict) -> dict:
    with zipfile.ZipFile(path) as z:
        sheet_xml = sum(i.file_size for i in z.infolist() if i.filename.startswith('xl/worksheets/'))
        if sheet_xml > limits['max_sheet_xml_bytes']:
            raise LimitExceeded(f'worksheet data is {sheet_xml/1e6:.0f} MB uncompressed (limit {limits["max_sheet_xml_bytes"]/1e6:.0f} MB)')
        precount(z, limits)
        has_ext_parts = any(n.startswith('xl/externalLinks/') for n in z.namelist())
        pivots = sum(1 for n in z.namelist() if n.startswith('xl/pivotTables/'))
    wb = openpyxl.load_workbook(path, data_only=False, keep_links=True, keep_vba=False)
    if len(wb.worksheets) > limits['max_sheets']:
        raise LimitExceeded(f'{len(wb.worksheets)} worksheets (limit {limits["max_sheets"]})')
    cached = read_values(path, formulas_only=True)
    cells, sheets, unsupported = {}, [], []
    populated = formulas = 0
    for idx, ws in enumerate(wb.worksheets):
        s_pop = s_f = 0; max_r = max_c = 0
        for (r, c), cell in ws._cells.items():              # sparse: only cells present in the file
            v = cell.value
            if v is None or (isinstance(v, str) and v == '' and not cell.comment): continue
            k = f'{ws.title}!{num2col(c)}{r}'
            rec = {}
            if isinstance(v, ArrayFormula):
                rec['f'] = v.text; rec['array'] = v.ref
            elif isinstance(v, DataTableFormula):
                rec['f'] = None; rec['datatable'] = True
                unsupported.append({'feature': 'data_table', 'detail': f'What-if data table at {k}', 'cell': k})
            elif isinstance(v, str) and v.startswith('='):
                rec['f'] = v
            else:
                rec['v'] = _plain(v)
            if 'f' in rec and rec['f'] is not None:
                s_f += 1; c_val = cached.get(k)
                rec['c'] = (str(c_val) if is_error(c_val) else c_val) if k in cached else None
                if is_error(c_val): rec['ce'] = True
            nf = cell.number_format
            kind = _fmt_kind(nf, cell.is_date)
            if kind: rec['nf'] = nf; rec['nk'] = kind
            fc = _rgb(cell.font.color) if cell.font is not None else None
            if fc and fc != '000000': rec['fc'] = fc
            fl = _rgb(cell.fill.fgColor) if cell.fill is not None and cell.fill.fill_type == 'solid' else None
            if fl and fl != 'FFFFFF': rec['fl'] = fl
            if cell.comment is not None: rec['cm'] = cell.comment.text[:500]
            cells[k] = rec; s_pop += 1; max_r = max(max_r, r); max_c = max(max_c, c)
            if s_pop + populated > limits['max_cells']:
                raise LimitExceeded(f'more than {limits["max_cells"]} populated cells')
        populated += s_pop; formulas += s_f
        if formulas > limits['max_formulas']:
            raise LimitExceeded(f'more than {limits["max_formulas"]} formulas')
        hidden_rows = [r for r, d in ws.row_dimensions.items() if d.hidden][:500]
        hidden_cols = [c for c, d in ws.column_dimensions.items() if d.hidden][:200]
        tables = []
        for t in ws.tables.values():
            try: headers = [c.name for c in t.tableColumns]
            except Exception: headers = []
            tables.append({'name': t.name, 'ref': t.ref, 'headers': headers})
        dvs = [{'sqref': str(dv.sqref), 'type': dv.type, 'formula1': dv.formula1} for dv in ws.data_validations.dataValidation][:200]
        local_names = [{'name': n, 'scope': ws.title, 'refers_to': dn.attr_text} for n, dn in getattr(ws, 'defined_names', {}).items()]
        sheets.append({'name': ws.title, 'index': idx, 'state': ws.sheet_state, 'populated': s_pop, 'formulas': s_f,
                       'used_range': f'A1:{num2col(max_c)}{max_r}' if s_pop else None,
                       'merged': [str(m) for m in ws.merged_cells.ranges][:500], 'hidden_rows': hidden_rows, 'hidden_cols': hidden_cols,
                       'tables': tables, 'data_validations': dvs, 'local_names': local_names})
    names = [{'name': n, 'scope': None, 'refers_to': dn.attr_text, 'hidden': bool(dn.hidden)} for n, dn in wb.defined_names.items()]
    for s in sheets: names += [dict(x, hidden=False) for x in s.pop('local_names')]
    calc = wb.calculation
    calc_settings = {'calcMode': getattr(calc, 'calcMode', None), 'fullCalcOnLoad': getattr(calc, 'fullCalcOnLoad', None),
                     'iterate': bool(getattr(calc, 'iterate', False)), 'iterateCount': getattr(calc, 'iterateCount', None),
                     'iterateDelta': getattr(calc, 'iterateDelta', None)}
    ext_links = []
    for i, link in enumerate(getattr(wb, '_external_links', []) or [], start=1):
        try: target = link.file_link.Target
        except Exception: target = None
        ext_links.append({'index': i, 'target': target})
    if pivots: unsupported.append({'feature': 'other', 'detail': f'{pivots} pivot table(s): cached data only, never refreshed'})
    return {'schema': 'workbook-structure/1', 'sheets': sheets, 'cells': cells, 'defined_names': names, 'calc_settings': calc_settings,
            'external_links': ext_links, 'has_external_link_parts': has_ext_parts, 'unsupported': unsupported,
            'totals': {'sheets': len(sheets), 'hidden_sheets': sum(1 for s in sheets if s['state'] != 'visible'),
                       'populated_cells': populated, 'formula_cells': formulas,
                       'formulas_with_saved_value': sum(1 for c in cells.values() if 'f' in c and c.get('c') is not None),
                       'constants': populated - formulas}}
