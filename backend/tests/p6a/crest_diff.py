import sys, tempfile, zipfile, re
from pathlib import Path
import openpyxl
from tests.p6a.workbooks import with_cache
def main(f):
    src = Path(f); out = with_cache(src, Path(tempfile.mkdtemp()))
    a = openpyxl.load_workbook(src, data_only=True); b = openpyxl.load_workbook(out, data_only=True); fwb = openpyxl.load_workbook(src)
    with zipfile.ZipFile(src) as z: wbx = z.read('xl/workbook.xml').decode()
    print('calcPr:', re.findall(r'<calcPr[^>]*>', wbx))
    diffs = []
    for ws in a:
        for row in ws.iter_rows():
            for c in row:
                v1 = c.value; v2 = b[ws.title][c.coordinate].value
                if isinstance(v1, (int, float)) and not isinstance(v1, bool):
                    if not isinstance(v2, (int, float)) or abs(v1 - v2) > 1e-6 * max(1, abs(v1)):
                        diffs.append((ws.title, c.coordinate, v1, v2, str(fwb[ws.title][c.coordinate].value)[:80]))
                elif v1 != v2 and v1 is not None and not isinstance(v1, str): diffs.append((ws.title, c.coordinate, v1, v2, str(fwb[ws.title][c.coordinate].value)[:80]))
    by = {}
    for d in diffs: by[d[0]] = by.get(d[0], 0) + 1
    print(len(diffs), by)
    rel = sorted(diffs, key=lambda d: -abs((d[2] - d[3]) / (abs(d[2]) or 1)) if isinstance(d[3], (int, float)) else 0)
    for d in rel[:12]: print('  ', d)
    fn = {}
    for d in diffs:
        for m in re.findall(r'([A-Z][A-Z0-9.]+)\(', d[4]): fn[m] = fn.get(m, 0) + 1
    print('functions in differing formulas', sorted(fn.items(), key=lambda x: -x[1])[:15])
if __name__ == '__main__': main(sys.argv[1])
