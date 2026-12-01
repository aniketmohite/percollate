"""Read-only, stdlib-only XLSX inspector (Phase 0 analysis helper; not application code).
Usage: python3 -I xlsx_inspect.py <file.xlsx> <out.json>
Opens the file read-only via zipfile; never writes to the source."""
import sys, json, re, zipfile, posixpath
import xml.etree.ElementTree as ET

NS = {
    'm': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
    'rel': 'http://schemas.openxmlformats.org/package/2006/relationships',
}
M = '{%s}' % NS['m']
R = '{%s}' % NS['r']

BUILTIN_FMT = {0: 'General', 1: '0', 2: '0.00', 3: '#,##0', 4: '#,##0.00', 9: '0%', 10: '0.00%',
               11: '0.00E+00', 14: 'mm-dd-yy', 22: 'm/d/yy h:mm', 49: '@'}


def col2num(c):
    n = 0
    for ch in c:
        n = n * 26 + ord(ch) - 64
    return n


def num2col(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def split_ref(ref):
    m = re.match(r'([A-Z]+)(\d+)$', ref)
    return m.group(1), int(m.group(2))


def translate(f, dr, dc):
    out, i = [], 0
    pat = re.compile(r"\"[^\"]*\"|'[^']*'!|(\$?)([A-Z]{1,3})(\$?)(\d+)(?![\d(])")
    def sub(m):
        if m.group(0).startswith('"') or m.group(0).startswith("'"):
            return m.group(0)
        # avoid matching function names like LOG10( or sheet names – guarded by (?![\d(])
        start = m.start()
        if start > 0 and (f[start - 1].isalpha() or f[start - 1] == '_'):
            return m.group(0)
        cabs, col, rabs, row = m.groups()
        if not cabs:
            col = num2col(col2num(col) + dc)
        if not rabs:
            row = str(int(row) + dr)
        return cabs + col + rabs + row
    return pat.sub(sub, f)


def main(path, out):
    z = zipfile.ZipFile(path)
    names = z.namelist()
    res = {'file': path, 'parts': names}
    wb = ET.fromstring(z.read('xl/workbook.xml'))
    rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
    relmap = {r.get('Id'): r.get('Target') for r in rels}
    calc = wb.find(M + 'calcPr')
    res['calcPr'] = dict(calc.attrib) if calc is not None else None
    wbpr = wb.find(M + 'workbookPr')
    res['workbookPr'] = dict(wbpr.attrib) if wbpr is not None else None
    res['definedNames'] = [dict(name=d.get('name'), localSheetId=d.get('localSheetId'), hidden=d.get('hidden'),
                                ref=d.text) for d in wb.iter(M + 'definedName')]
    # shared strings
    sst = []
    if 'xl/sharedStrings.xml' in names:
        for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall(M + 'si'):
            sst.append(''.join(t.text or '' for t in si.iter(M + 't')))
    # styles -> numFmt per xf
    numfmts, xf_fmt = dict(BUILTIN_FMT), []
    if 'xl/styles.xml' in names:
        st = ET.fromstring(z.read('xl/styles.xml'))
        for nf in st.iter(M + 'numFmt'):
            numfmts[int(nf.get('numFmtId'))] = nf.get('formatCode')
        cx = st.find(M + 'cellXfs')
        fills = st.find(M + 'fills')
        fonts = st.find(M + 'fonts')
        for xf in (cx if cx is not None else []):
            fid = int(xf.get('numFmtId', 0))
            fill = None
            try:
                fe = fills[int(xf.get('fillId', 0))]
                fg = fe.find('.//' + M + 'fgColor')
                if fg is not None and fe.find(M + 'patternFill') is not None and fe.find(M + 'patternFill').get('patternType') == 'solid':
                    fill = fg.get('rgb') or ('theme' + str(fg.get('theme')))
            except Exception:
                pass
            font = None
            try:
                fo = fonts[int(xf.get('fontId', 0))]
                c = fo.find(M + 'color')
                font = {'bold': fo.find(M + 'b') is not None, 'color': (c.get('rgb') if c is not None else None)}
            except Exception:
                pass
            xf_fmt.append({'numFmt': numfmts.get(fid, f'id{fid}'), 'fill': fill, 'font': font})
    res['sheets'] = []
    for i, s in enumerate(wb.find(M + 'sheets')):
        rid = s.get(R + 'id')
        target = relmap[rid]
        part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
        sh = {'index': i, 'name': s.get('name'), 'state': s.get('state', 'visible'), 'part': part}
        x = ET.fromstring(z.read(part))
        dim = x.find(M + 'dimension')
        sh['dimension'] = dim.get('ref') if dim is not None else None
        sh['merged'] = [m.get('ref') for m in x.iter(M + 'mergeCell')]
        sh['dataValidations'] = [dict(dv.attrib, formula1=(dv.findtext(M + 'formula1')), formula2=dv.findtext(M + 'formula2'))
                                 for dv in x.iter(M + 'dataValidation')]
        sh['conditionalFormatting'] = [dict(sqref=cf.get('sqref'), rules=[dict(r.attrib, formula=[f.text for f in r.findall(M + 'formula')]) for r in cf.findall(M + 'cfRule')])
                                       for cf in x.iter(M + 'conditionalFormatting')]
        sh['tableParts'] = len(list(x.iter(M + 'tablePart')))
        sh['hyperlinks'] = len(list(x.iter(M + 'hyperlink')))
        sv = x.find('.//' + M + 'sheetView')
        sh['sheetView'] = dict(sv.attrib) if sv is not None else None
        cols = [dict(c.attrib) for c in x.iter(M + 'col')]
        sh['hiddenCols'] = [c for c in cols if c.get('hidden') in ('1', 'true')]
        sh['hiddenRows'] = []
        cells = []
        shared = {}
        for row in x.iter(M + 'row'):
            if row.get('hidden') in ('1', 'true'):
                sh['hiddenRows'].append(row.get('r'))
            for c in row.findall(M + 'c'):
                ref = c.get('r'); t = c.get('t', 'n'); sidx = int(c.get('s', 0))
                v = c.findtext(M + 'v')
                fe = c.find(M + 'f')
                formula = None; ftype = None
                if fe is not None:
                    ftype = fe.get('t', 'normal')
                    if ftype == 'shared':
                        si = fe.get('si')
                        if fe.text:
                            shared[si] = (ref, fe.text)
                            formula = fe.text
                        else:
                            bref, btext = shared[si]
                            bc, br = split_ref(bref); cc, cr = split_ref(ref)
                            formula = translate(btext, cr - br, col2num(cc) - col2num(bc))
                    else:
                        formula = fe.text
                    if ftype == 'array':
                        ftype = 'array:' + (fe.get('ref') or '')
                if t == 's' and v is not None:
                    val = sst[int(v)]
                elif t == 'inlineStr':
                    val = ''.join(tt.text or '' for tt in c.iter(M + 't'))
                elif t == 'b':
                    val = bool(int(v)) if v is not None else None
                elif t in ('str', 'e'):
                    val = v
                else:
                    val = float(v) if v not in (None, '') else None
                if val is None and formula is None:
                    continue
                st = xf_fmt[sidx] if sidx < len(xf_fmt) else {}
                cells.append({'ref': ref, 'type': t, 'value': val, 'formula': formula, 'ftype': ftype,
                              'numFmt': st.get('numFmt'), 'fill': st.get('fill'), 'font': st.get('font')})
        sh['cells'] = cells
        sh['cellCount'] = len(cells)
        sh['formulaCount'] = sum(1 for c in cells if c['formula'] is not None)
        sh['formulaNoCache'] = [c['ref'] for c in cells if c['formula'] is not None and c['value'] is None]
        sh['errors'] = [(c['ref'], c['value']) for c in cells if c['type'] == 'e']
        # comments
        srels = posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')
        sh['comments'] = []
        if srels in names:
            for r in ET.fromstring(z.read(srels)):
                if r.get('Type', '').endswith('/comments'):
                    tg = r.get('Target')
                    cp = tg.lstrip('/') if tg.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(part), tg))
                    cx = ET.fromstring(z.read(cp))
                    for cm in cx.iter(M + 'comment'):
                        sh['comments'].append({'ref': cm.get('ref'), 'text': ''.join(t.text or '' for t in cm.iter(M + 't'))})
        res['sheets'].append(sh)
    json.dump(res, open(out, 'w'), indent=1, default=str)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
