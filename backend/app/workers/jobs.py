"""Registered job types. Only names in JOBS can run; there is no generic/arbitrary execution path.

'selftest' is a deterministic diagnostic (disabled by default). Workbook jobs live in app.workbook.ops.
"""
import time
from pathlib import Path


def selftest(params: dict, ctx: dict, workdir: Path) -> dict:
    mode = params.get('mode', 'succeed')
    (workdir / 'scratch.txt').write_text('temporary per-run file')     # proves per-run temp dir + cleanup
    if mode == 'allocate':                                                 # diagnostic: memory-limit check (values[0] = MB)
        hold = b'\x01' * int(float((params.get('values') or [100])[0]) * 1024 * 1024)
        time.sleep(float(params.get('seconds', 1.0)))
        mode = 'succeed'; del hold
    if mode == 'sleep':
        time.sleep(float(params.get('seconds', 1.0)))
        mode = 'succeed'
    if mode == 'fail':
        raise RuntimeError('diagnostic failure requested')
    if mode == 'large':                                                    # regression check for large results crossing the process pipe
        return {'status': 'succeeded', 'results': {'blob': 'x' * min(int(params.get('bytes', 1000)), 5_000_000)}}
    if mode == 'block':
        return {'status': 'blocked', 'blocking_issues': [{'code': 'INTERPRETATION_REQUIRED', 'message': 'diagnostic blocked run'}]}
    values = [float(v) for v in params.get('values', [1, 2, 3])]
    return {'status': 'succeeded', 'results': {'sum': sum(values), 'count': len(values), 'echo_tag': str(params.get('tag', ''))[:40]}}


from app.workbook import ops  # noqa: E402

JOBS = {'selftest': selftest, 'workbook_analysis': ops.workbook_analysis, 'baseline': ops.baseline,
        'scenario_batch': ops.scenario_batch, 'goal_seek': ops.goal_seek, 'correction_compare': ops.correction_compare,
        'semantic_analysis': ops.semantic_analysis}

from app.tender.ops import tender_analysis  # noqa: E402
from app.market.ops import market_analysis  # noqa: E402
from app.bid.simulate import bid_simulation  # noqa: E402

JOBS.update({'tender_analysis': tender_analysis, 'market_analysis': market_analysis, 'bid_simulation': bid_simulation})
