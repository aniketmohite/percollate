import json, resource, sys, tempfile, time
from pathlib import Path
from tests.p6b import fixtures as F
from app.workbook import ops
cells, every = int(sys.argv[1]), int(sys.argv[2])
d = Path(tempfile.mkdtemp()); p = d / 'w.xlsx'
p.write_bytes(F.package({'xl/worksheets/sheet1.xml': F.huge_cells_sheet(cells, formulas_every=every)}))
import hashlib
ctx = {'source_path': str(p), 'sha256': hashlib.sha256(p.read_bytes()).hexdigest(), 'source_id': '0123456789abcdef0123456789abcdef', 'analysis_dir': str(d / 'a')}
t = time.time()
try:
    r = ops.workbook_analysis({'limits': {'max_sheet_xml_bytes': 3e8, 'max_sheets': 200, 'max_cells': 1_000_000, 'max_formulas': 300_000}}, ctx, d)
    st = r.get('status')
except Exception as e:
    st = type(e).__name__ + str(e)[:80]
print(cells, every, st, 'seconds', round(time.time() - t, 1), 'maxrss_mb', resource.getrusage(resource.RUSAGE_SELF).ru_maxrss >> 20)
