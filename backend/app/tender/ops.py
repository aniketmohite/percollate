"""tender_analysis job (run child process): parse the main tender + amendments, deterministic extraction, optional staged AI
extraction with quote verification, persistence of the document model and results to the source's analysis directory."""
import hashlib, json, time
from pathlib import Path

from app.tender import document, extract


def _verified_path(path: str, sha: str) -> Path:
    p = Path(path)
    if hashlib.sha256(p.read_bytes()).hexdigest() != sha: raise RuntimeError('source integrity check failed (hash mismatch)')
    return p


def tender_analysis(params, ctx, workdir):
    t0 = time.perf_counter()
    docs, ids, meta = {}, {'main': ctx['source_id']}, {}
    lim = int(params.get('max_pages', 2000))
    try:
        docs['main'] = document.parse_pdf(_verified_path(ctx['source_path'], ctx['sha256']), workdir, lim)
        for x in ctx.get('extra_sources') or []:
            docs[x['source_id']] = document.parse_pdf(_verified_path(x['source_path'], x['sha256']), workdir, lim); ids[x['source_id']] = x['source_id']
    except ValueError as e:
        return {'status': 'blocked', 'blocking_issues': [{'code': 'LIMIT_EXCEEDED', 'message': f'Tender document too large to analyse: {e}.'}]}
    main = docs['main']
    if main['characters'] < 200:
        return {'status': 'blocked', 'blocking_issues': [{'code': 'NO_TEXT', 'message': 'No readable text was found in the tender PDF '
                f'({len(main["unreadable_pages"])} of {main["page_count"]} pages are scanned images or unreadable). Upload a text-based PDF, or enable local OCR.',
                'unreadable_pages': main['unreadable_pages'][:200]}]}
    t1 = time.perf_counter()
    res = extract.run(docs, ids)
    t2 = time.perf_counter()
    ai = {'applied': False, 'reason': 'AI extraction not requested or no AI configuration; deterministic extraction only'}
    if params.get('use_llm'):
        sec = ctx.get('secrets') or {}
        if not sec.get('llm_config'):
            ai = {'applied': False, 'error': {'code': 'LLM_UNAVAILABLE', 'message': 'The AI configuration was not available to this run; deterministic extraction only.'}}
        else:
            from app.llm import LLMError, ProviderConfig, build_provider
            from app.tender import llm_extract
            try:
                provider = build_provider(ProviderConfig(**sec['llm_config']))
                out = llm_extract.run(provider, main, res['requirements'], sec.get('llm_pricing'))
                provider.close()
            except LLMError as e:
                out = {'applied': False, 'error': {'code': e.code, 'message': e.message}}
            if out.get('applied'):
                ok, rej = llm_extract.verify(main, out['items'], ctx['source_id'])
                iss_ok, iss_rej = llm_extract.verify_issues(main, out['issues'])
                reqs, stats = llm_extract.merge(res['requirements'], ok, ctx['source_id'], main)
                res['requirements'] = reqs
                sents_all = [x for k, d in docs.items() for x in extract.sentences(d, k)]
                carried = [i for i in res['interpretations'] if i['id'].startswith(('era_extension', 'cuf_band'))]   # need candidate context
                res['interpretations'] = extract.all_interpretations(reqs, {}, sents_all, main, carried)
                res['ai_issues'] = iss_ok
                ai = {'applied': True, 'provider': out['provider'], 'model': out['model'], 'calls': out['calls'], 'cost_usd': out.get('cost_usd'),
                      'context_chars': out['context_chars'], 'pages_in_context': out['pages_in_context'], 'items_returned': len(out['items']),
                      'items_verified': len(ok), 'items_rejected': rej[:40], 'issues_verified': len(iss_ok), 'issues_rejected': iss_rej[:20], 'merge': stats,
                      'review_error': out.get('review_error')}
            else:
                ai = {k: v for k, v in out.items() if k in ('applied', 'error', 'provider', 'model', 'calls')}
    t3 = time.perf_counter()
    summary = {'page_count': main['page_count'], 'printed_offset': main['printed_offset'], 'unreadable_pages': main['unreadable_pages'],
               'two_column_pages': main['two_column_pages'][:50], 'tables': len(main['tables']), 'clauses': len(main['clauses']), 'sections': main['sections'][:120],
               'identifiers': main['identifiers'], 'dates': main['dates'], 'metadata': {k: v for k, v in main['metadata'].items() if k in ('Title', 'Subject', 'CreationDate')},
               'scanned_pages': [p['page'] for p in main['pages'] if p['status'] in ('scanned', 'ocr', 'partially_scanned', 'text+ocr')][:200],
               'ocr_pages': [p['page'] for p in main['pages'] if p['status'] in ('ocr', 'text+ocr')][:200],
               'layout_uncertain_pages': main.get('layout_uncertain_pages', [])[:200],
               'ocr_detail': {p['page']: p['ocr'] for p in main['pages'] if p.get('ocr')},
               'amendment_documents': [{'source_id': k, 'page_count': d['page_count'], 'identifiers': d['identifiers'][:3]} for k, d in docs.items() if k != 'main']}
    out_dir = Path(ctx['analysis_dir']); out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'tender_doc.json').write_text(json.dumps(main))
    for k, d in docs.items():
        if k != 'main': (out_dir / f'amendment_{k.replace("-", "")}.json').write_text(json.dumps(d))
    title = next((i['value'] for i in main['identifiers']), None)
    first = ' '.join(l['text'] for p in main['pages'][:2] for l in p['lines'] if not l.get('hf'))[:400]
    import re
    from collections import Counter
    from app.market.comparables import TECH
    headers = Counter(l['text'] for p in main['pages'] for l in p['lines'] if l.get('hf'))
    head_text = ' '.join(t for t, _ in headers.most_common(3))
    body = ' '.join(l['text'] for p in main['pages'] for l in p['lines'] if not l.get('hf'))
    terms = {k: len(rx.findall(body)) for k, rx in TECH.items()}
    product = extract.tender_product(main, main['metadata'].get('Title') or '', head_text)
    results = {'title': (main['metadata'].get('Title') or first[:200]), 'running_header': head_text[:300], 'technology_terms': terms, 'product': product, 'identifier': title, 'summary': summary, 'requirements': res['requirements'],
               'structural': res['structural'], 'interpretations': res['interpretations'], 'amendments': res['amendments'], 'ai_issues': res.get('ai_issues', []),
               'ai_extraction': ai, 'candidate_counts': res['candidate_counts'], 'sentence_count': res['sentence_count'],
               'timings_ms': {'parse': int((t1 - t0) * 1000), 'deterministic': int((t2 - t1) * 1000), 'ai': int((t3 - t2) * 1000), 'total': int((t3 - t0) * 1000)}}
    return {'status': 'succeeded', 'results': results}
