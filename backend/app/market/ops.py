"""market_analysis job (run child process): generic ingestion, normalisation (with the user's recorded decisions), quality checks."""
import hashlib, json, time
from pathlib import Path

from app.market.ingest import build, recognised_text


def market_analysis(params, ctx, workdir):
    p = Path(ctx['source_path'])
    if hashlib.sha256(p.read_bytes()).hexdigest() != ctx['sha256']: raise RuntimeError('source integrity check failed (hash mismatch)')
    t0 = time.perf_counter()
    try:
        ds = build(p, ctx['source_id'], params.get('decisions') or {}, int(params.get('max_rows', 50_000)))
    except ValueError as e:
        return {'status': 'blocked', 'blocking_issues': [{'code': 'LIMIT_EXCEEDED', 'message': f'The dataset cannot be analysed: {e}.'}]}
    if ds.get('blocking'):
        return {'status': 'blocked', 'blocking_issues': [ds['blocking']]}
    if not ds['tables']:
        return {'status': 'blocked', 'blocking_issues': [{'code': 'NO_TABLES', 'message': 'No auction table was recognised (no header row with auction/bid columns). '
                                                          'Check that the file has a header row such as tender id, bidder, capacity, tariff.'}]}
    if not ds['bids']:
        rows = sum(t['rows'] if isinstance(t['rows'], int) else len(t['rows']) for t in ds['tables'])
        if rows == 0:
            return {'status': 'blocked', 'blocking_issues': [{'code': 'NO_ROWS', 'message': 'A header row was found but the table has no data rows. ' + recognised_text(_raw_tables(p))}]}
        levels = {t['level'] for t in ds['tables']}
        msg = ('Auction-level rows were found but no bid-level rows; replay needs individual bids. ' if levels == {'auction'} else
               'No table has the columns a bid needs (bidder and final tariff). ')
        return {'status': 'blocked', 'blocking_issues': [{'code': 'NO_BIDS', 'message': msg + recognised_text(_raw_tables(p))}]}
    out = Path(ctx['analysis_dir']); out.mkdir(parents=True, exist_ok=True)
    (out / 'market_dataset.json').write_text(json.dumps(ds, default=str))
    return {'status': 'succeeded', 'results': {k: ds[k] for k in ('tables', 'counts', 'proposals', 'quality', 'synthetic_declared', 'readme_excerpt')}
            | {'timings_ms': {'build': int((time.perf_counter() - t0) * 1000)}, 'decisions_applied': params.get('decisions') or {}}}


def _raw_tables(p):
    from app.market.ingest import discover, read_tables
    try: return discover(read_tables(p, 200_000)[0])[0]
    except Exception: return []
