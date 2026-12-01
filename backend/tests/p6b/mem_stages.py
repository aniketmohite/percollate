import resource, sys, tempfile, time, os, subprocess
from pathlib import Path
from tests.p6b import fixtures as F
from app.workbook.ingest import ingest
from app.workbook.graph import Graph
from app.workbook import health
def rss(): return int(subprocess.run(['ps','-o','rss=','-p',str(os.getpid())],capture_output=True,text=True).stdout)>>10
cells, every = int(sys.argv[1]), int(sys.argv[2])
d = Path(tempfile.mkdtemp()); p = d / 'w.xlsx'
p.write_bytes(F.package({'xl/worksheets/sheet1.xml': F.huge_cells_sheet(cells, formulas_every=every)}))
t=time.time(); s = ingest(p, {'max_sheet_xml_bytes': 3e8, 'max_sheets': 200, 'max_cells': 2_000_000, 'max_formulas': 1_000_000}); print('ingest', round(time.time()-t,1),'s rss', rss(), 'peak', resource.getrusage(resource.RUSAGE_SELF).ru_maxrss>>20)
t=time.time(); g = Graph(s); print('graph', round(time.time()-t,1),'s rss', rss(), 'peak', resource.getrusage(resource.RUSAGE_SELF).ru_maxrss>>20)
t=time.time(); iss = health.scan(s, g, '0123456789abcdef0123456789abcdef'); print('health', round(time.time()-t,1),'s rss', rss(), 'peak', resource.getrusage(resource.RUSAGE_SELF).ru_maxrss>>20, 'issues', len(iss))
