"""Measure Phase 3 workbook operations directly (no HTTP/DB). Usage: uv run python scripts/benchmark_workbook.py <xlsx> <input> <output> <target>
Prints JSON timings. Uses copies in a temp dir; never writes the source."""
import hashlib, json, resource, shutil, sys, tempfile, time, uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.calc import libreoffice as lo
from app.workbook import ops


def main(src, inp, out, target):
    st = lo.self_check(); assert st['available'], st
    td = Path(tempfile.mkdtemp(prefix='bench-')); work = td / 'w'; work.mkdir()
    copy = td / 'src.xlsx'; shutil.copyfile(src, copy)
    ctx = {'source_id': str(uuid.uuid4()), 'sha256': hashlib.sha256(copy.read_bytes()).hexdigest(), 'source_path': str(copy), 'analysis_dir': str(td / 'a')}
    lim = {'limits': dict(max_sheet_xml_bytes=300e6, max_sheets=200, max_cells=1_000_000, max_formulas=300_000)}
    r = {}
    t = time.perf_counter(); a = ops.workbook_analysis(lim, ctx, work); r['analysis_total_ms'] = int((time.perf_counter() - t) * 1000)
    r['analysis_breakdown_ms'] = a['results']['timings_ms']; r['totals'] = a['results']['totals']; r['issues'] = a['results']['issue_count']
    t = time.perf_counter(); b = ops.baseline({'timeout_s': 300}, ctx, work); r['baseline_ms'] = int((time.perf_counter() - t) * 1000)
    r['baseline_verification'] = b['results']['verification']
    base_v = json.loads((td / 'a' / 'baseline.json').read_text())['fresh'][inp] if False else None
    t = time.perf_counter(); ops.scenario_batch({'scenarios': [{'id': '1', 'inputs': {inp: 1.0}}], 'outputs': [out], 'timeout_s': 300}, ctx, work)
    r['single_scenario_ms'] = int((time.perf_counter() - t) * 1000)
    t = time.perf_counter(); ops.scenario_batch({'scenarios': [{'id': str(i), 'inputs': {inp: 1.0 + i / 10}} for i in range(10)], 'outputs': [out], 'timeout_s': 300}, ctx, work)
    r['batch_10_ms'] = int((time.perf_counter() - t) * 1000)
    if target is not None:
        t = time.perf_counter()
        g = ops.goal_seek({'input': inp, 'output': out, 'target': target, 'lower': 2.0, 'upper': 3.5, 'tolerance': 1e-7, 'max_iterations': 60, 'timeout_s': 300}, ctx, work)
        r['goal_seek_ms'] = int((time.perf_counter() - t) * 1000); r['goal_seek'] = {k: g['results'].get(k) for k in ('outcome', 'solution', 'iterations', 'residual')}
    r['peak_rss_mb_self'] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1e6 if sys.platform == 'darwin' else 1e3), 1)
    r['peak_rss_mb_libreoffice'] = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / (1e6 if sys.platform == 'darwin' else 1e3), 1)
    shutil.rmtree(td)
    print(json.dumps(r, indent=1))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4] != '-' else None)
