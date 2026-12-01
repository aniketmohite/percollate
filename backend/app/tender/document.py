"""Generic tender PDF ingestion with page-level provenance (no assumptions about a particular authority or layout).

Produces a document model: pages (physical number, printed label, body text without repeated headers/footers, status),
clauses (numbered headings with their page span), sections, tables (with cross-page continuation), metadata, identifiers,
dates, amendment/revision mentions and references to related documents. Unreadable pages are reported, never invented.

Runs inside a run child process (bounded by the run timeout). Optional local OCR: only when PERCOLLATE_OCR_ENABLED is true
AND a `tesseract` binary is installed; otherwise scanned pages are listed as unreadable with a request for a readable copy.
"""
import re, shutil, subprocess, time
from collections import Counter
from pathlib import Path

import pdfplumber

from app.tender import layout, ocr, pdfguard

CLAUSE_DOTTED = re.compile(r'^(\d{1,2}(?:\.\d{1,3}){1,4})\.?\s+(\S.{0,180})$')
CLAUSE_TOP = re.compile(r'^(\d{1,2})\.?\s+([A-Z][A-Za-z&/,()\-]+(?:\s+[A-Za-z&/,()\-]+){0,9})$')
SECTION = re.compile(r'^(SECTION|PART|CHAPTER)\s+([IVXLC\d]+)\b[.:\-]?\s*(.{0,120})$', re.I)
ANNEX = re.compile(r'^((?i:ANNEXURE|ANNEX|APPENDIX|SCHEDULE|FORMAT))[\s\-–]*([A-Z]{1,2}|[IVX]{1,5}|\d{1,2}(?:\.\d{1,3}[A-Z]?)?)(?![\w/])[.:\-–]?\s*((?![a-z(]).{0,100})$')
PRINTED = [re.compile(r'\bpage\s+(\d{1,4}|[ivxlcdm]{1,7})\s*(?:of\s+\d{1,4})?\b', re.I), re.compile(r'^\s*[-–]?\s*(\d{1,4})\s*[-–]?\s*$')]
ID_PATTERNS = [re.compile(r'\b(RfS|RFS|NIT|Tender|Bid|RFP|Ref(?:erence)?)\s*(?:No\.?|Number|ID|Code)\s*[:.\-]?\s*([A-Z][A-Za-z0-9/&\-_.]{5,60}[A-Za-z0-9])')]
DATE = re.compile(r'\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b')
DATED = re.compile(r'\bdated?\s*[:\-]?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})', re.I)
REVISION = re.compile(r'\b(corrigend(?:um|a)|amendment(?:s)?|addend(?:um|a)|revision|revised|erratum)\b(?:\s*(?:no\.?|number)\s*[:.]?\s*([\w/-]{1,20}))?', re.I)
RELATED = {'PPA': r'\bPPA\b|power purchase agreement', 'PSA': r'\bPSA\b|power sale agreement', 'NIT': r'\bNIT\b|notice inviting tender',
           'Guidelines': r'\bguidelines\b', 'Corrigendum': r'\bcorrigend', 'Standard Bidding Document': r'standard bidding'}
DEFERRED = re.compile(r'\bas per (?:the )?(PPA|PSA|NIT|guidelines|portal)\b|\bto be (?:intimated|notified|informed)\b|\bshall be intimated\b', re.I)


def _norm(s: str) -> str:
    s = s.replace('“', '"').replace('”', '"').replace('‘', "'").replace('’', "'").replace('–', '-').replace('—', '-')
    s = s.replace('\xa0', ' ').replace('­', '')
    return re.sub(r'\s+', ' ', s).strip()


def norm_for_match(s: str) -> str:
    """Comparison form for quote verification: punctuation variants and whitespace collapsed, case-insensitive."""
    s = _norm(s).lower()
    s = re.sub(r'-\s+', '-', s)
    return re.sub(r'[\s]+', ' ', s)


def parse_pdf(path: Path, workdir: Path, max_pages: int = 2000, tables: bool = True, ocr_timeout: float = 60.0) -> dict:
    """Decompression is bounded for the whole parse (pdfguard): a stream that expands beyond the limit raises StreamTooLarge
    (a ValueError, reported by the job as LIMIT_EXCEEDED) before the memory is committed."""
    with pdfguard.bounded():
        return _parse_pdf(path, workdir, max_pages, tables, ocr_timeout)


def _parse_pdf(path: Path, workdir: Path, max_pages: int, tables: bool, ocr_timeout: float) -> dict:
    t0 = time.perf_counter()
    pages, unreadable = [], []
    with pdfplumber.open(str(path)) as pdf:
        meta = {k: str(v)[:200] for k, v in (pdf.metadata or {}).items() if k in ('Title', 'Subject', 'CreationDate', 'ModDate', 'Producer', 'Keywords')}
        n = len(pdf.pages)
        if n > max_pages:
            raise ValueError(f'the document has {n} pages; the limit is {max_pages}')
        raw_tables = []
        for i, page in enumerate(pdf.pages, start=1):
            try:
                words = page.extract_words(keep_blank_chars=False, extra_attrs=['size'])
            except pdfguard.StreamTooLarge:
                raise
            except Exception:                                           # damaged page content stream
                pages.append({'page': i, 'status': 'unreadable', 'lines': [], 'reason': 'page content could not be decoded'}); unreadable.append(i); continue
            lines, lay = layout.analyse(words, float(page.width), float(page.height))
            two_col = lay['columns'] == 2
            img_area = sum(max(0.0, (im['x1'] - im['x0']) * (im['bottom'] - im['top'])) for im in (page.images or []))
            img_frac = img_area / (float(page.width) * float(page.height) or 1)
            big = max((max(0.0, (im['x1'] - im['x0']) * (im['bottom'] - im['top'])) for im in (page.images or [])), default=0.0) / (float(page.width) * float(page.height) or 1)
            chars = sum(len(l['text']) for l in lines)
            status = 'text'
            if chars < 20 and img_frac > 0.3: status = 'scanned'
            elif chars < 20: status = 'blank'
            elif img_frac > 0.5 and chars < 400: status = 'partially_scanned'
            elif big >= 0.85: status = 'image_text_layer'        # a scanned page carrying a scanner's (unverified) OCR text layer
            if status == 'text' and ocr.native_text_unreliable(lines): status = 'text_unreliable'
            entry = {'page': i, 'status': status, 'lines': lines, 'two_column': two_col, 'image_fraction': round(img_frac, 3),
                     'layout': {k: lay[k] for k in ('columns', 'gutter', 'uncertain', 'reason')}}
            if status in ('scanned', 'partially_scanned', 'text_unreliable', 'image_text_layer'):   # OCR only where native text is missing or unreliable
                o = ocr.ocr_page(page, workdir, ocr_timeout)
                if o:
                    if status in ('text_unreliable', 'image_text_layer'): entry['lines'] = []   # garbled / third-party OCR text is replaced, not mixed in
                    entry['ocr_lines'] = o['lines']
                    entry['ocr'] = {k: o[k] for k in ('rotation', 'skew_deg', 'mean_conf', 'low_confidence_words', 'dpi', 'engine')}
                    if status == 'image_text_layer': entry['ocr']['embedded_text_layer'] = 'replaced by local OCR'
                    entry['status'] = 'ocr' if status in ('scanned', 'text_unreliable', 'image_text_layer') else 'text+ocr'
                elif status == 'image_text_layer':
                    # no local OCR: the scanner's text layer is kept but treated as OCR-derived (values need confirmation)
                    entry['ocr_lines'] = [dict(l, conf=None) for l in entry['lines']]; entry['lines'] = []
                    entry['ocr'] = {'rotation': 0, 'skew_deg': 0.0, 'mean_conf': None, 'low_confidence_words': [], 'dpi': None,
                                    'engine': 'embedded text layer of a scanned page (unverified)', 'embedded_text_layer': 'kept, unverified'}
                    entry['status'] = 'ocr'
                elif status != 'text_unreliable':
                    unreadable.append(i)
                else:
                    entry['status'] = 'text_unreliable'; unreadable.append(i)
            if tables and status in ('text', 'partially_scanned'):
                try:
                    for ti, tb in enumerate(page.extract_tables()[:6]):
                        rows = [[_norm(c or '') for c in r][:12] for r in tb if r and any(c for c in r)][:60]
                        if len(rows) >= 2 or (rows and len(rows[0]) >= 3): raw_tables.append({'page': i, 'index': ti, 'rows': rows, 'columns': max(len(r) for r in rows)})
                except pdfguard.StreamTooLarge:
                    raise
                except Exception:
                    pass
            pages.append(entry)
            try: page.close()                                    # release the page's layout objects (bounded memory on long documents)
            except Exception: pass
    _strip_headers_footers(pages)
    for p in pages:
        p['printed'] = _printed_label(p)
    clauses, sections = _clauses(pages)
    _link_tables(raw_tables)
    text_all = '\n'.join(l['text'] for p in pages for l in _body(p))
    doc = {'schema': 'tender-document/1', 'page_count': len(pages), 'metadata': meta, 'pages': [_compact_page(p) for p in pages], 'clauses': clauses,
           'sections': sections, 'tables': raw_tables, 'unreadable_pages': unreadable,
           'identifiers': _identifiers(pages), 'dates': _dates(pages), 'revisions': _revisions(pages), 'related_documents': _related(pages),
           'deferred_references': _deferred(pages), 'two_column_pages': [p['page'] for p in pages if p.get('two_column')],
           'ocr_pages': [p['page'] for p in pages if p.get('ocr')], 'layout_uncertain_pages': [p['page'] for p in pages if (p.get('layout') or {}).get('uncertain')],
           'characters': len(text_all), 'timings_ms': {'parse': int((time.perf_counter() - t0) * 1000)}}
    doc['printed_offset'] = _printed_offset(doc['pages'])
    return doc


def _body(p):
    return [l for l in (p.get('lines') or []) + (p.get('ocr_lines') or []) if not l.get('hf')]


def _strip_headers_footers(pages):
    """Lines repeated (digits ignored) at the top/bottom of many pages are running headers/footers."""
    text_pages = [p for p in pages if p['lines']]
    if len(text_pages) < 4: return
    key = lambda t: re.sub(r'\d+', '#', t.lower())
    cnt = Counter()
    for p in text_pages:
        edge = p['lines'][:3] + p['lines'][-4:]
        cnt.update({key(l['text']) for l in edge})
    thresh = max(3, int(0.3 * len(text_pages)))
    rep = {k for k, c in cnt.items() if c >= thresh and len(k) >= 2}
    for p in text_pages:
        n = len(p['lines'])
        for idx, l in enumerate(p['lines']):
            if (idx < 3 or idx >= n - 4) and key(l['text']) in rep: l['hf'] = True


def _printed_label(p):
    for l in [x for x in p.get('lines', []) if x.get('hf')] + p.get('lines', [])[-3:] + p.get('lines', [])[:2]:
        for rx in PRINTED:
            m = rx.search(l['text'])
            if m: return m.group(1)
    return None


def _printed_offset(pages):
    diffs = Counter(int(p['printed']) - p['page'] for p in pages if p.get('printed') and str(p['printed']).isdigit())
    return diffs.most_common(1)[0][0] if diffs else None


def _clauses(pages):
    clauses, sections, current = [], [], None
    for p in pages:
        for idx, l in enumerate(_body(p)):
            t = l['text']
            m = SECTION.match(t) or ANNEX.match(t)
            if m and re.match(r'(of|as|in|shall|under|per)\b', m.group(3).strip()) or (m and m.group(3).strip().endswith('.')):
                m = None                                                                  # "Annexure-A of the RfS ..." is a reference, not a heading
            if m and len(t) <= 110 and not re.search(r'\.{4,}|\s\d{1,3}$', t):         # headings, not TOC lines or sentences
                body = _body(p)
                title = m.group(3).strip() or (body[idx + 1]['text'][:120] if idx + 1 < len(body) else '')
                sections.append({'id': f'{m.group(1).upper()} {m.group(2)}', 'title': title[:120], 'page': p['page']})
            m = CLAUSE_DOTTED.match(t)
            if not m:
                mt = CLAUSE_TOP.match(t)
                if mt and len(t) <= 80 and not re.search(r'\b(MW|kWh|INR|Rs|%|days?|months?|years?)\b', t): m = mt
            if m:
                current = {'id': m.group(1), 'title': m.group(2)[:140], 'page': p['page'], 'line': idx}
                clauses.append(current)
            l['clause'] = current['id'] if current else None
    for i, c in enumerate(clauses):
        nxt = clauses[i + 1] if i + 1 < len(clauses) else None
        c['end_page'] = nxt['page'] if nxt else pages[-1]['page'] if pages else c['page']
    return clauses, sections


def _link_tables(tables):
    """A table at the top of a page continuing one at the bottom of the previous page (same column count)."""
    by_page: dict[int, list] = {}
    for t in tables: by_page.setdefault(t['page'], []).append(t)
    for t in tables:
        prev = by_page.get(t['page'] - 1)
        if t['index'] == 0 and prev and prev[-1]['columns'] == t['columns']:
            t['continues_from'] = {'page': prev[-1]['page'], 'index': prev[-1]['index']}


def _compact_page(p):
    keep = lambda l: {k: l[k] for k in ('col', 'footnote', 'conf', 'min_conf', 'suspect', 'uncertain_order') if l.get(k) is not None}
    lines = [{'text': l['text'], 'clause': l.get('clause'), **({'hf': True} if l.get('hf') else {}), **keep(l)} for l in (p.get('lines') or [])]
    ocr_ = [{'text': l['text'], 'clause': l.get('clause'), 'ocr': True, **keep(l)} for l in (p.get('ocr_lines') or [])]
    lay = p.get('layout') or {}
    return {'page': p['page'], 'printed': p.get('printed'), 'status': p['status'], 'lines': lines + ocr_, 'two_column': p.get('two_column', False),
            **({'layout_uncertain': True, 'layout_reason': lay.get('reason')} if lay.get('uncertain') else {}),
            **({'ocr': p['ocr']} if p.get('ocr') else {}), **({'reason': p['reason']} if p.get('reason') else {})}


def _identifiers(pages):
    out = []
    for p in pages[:4]:
        for l in _body(p):
            for rx in ID_PATTERNS:
                for m in rx.finditer(l['text']):
                    out.append({'label': m.group(1), 'value': m.group(2).rstrip('.,'), 'page': p['page'], 'excerpt': l['text'][:200]})
    seen, uniq = set(), []
    for o in out:
        if o['value'] not in seen: seen.add(o['value']); uniq.append(o)
    return uniq[:10]


def _dates(pages):
    out = []
    for p in pages[:4]:
        for l in _body(p):
            for m in DATED.finditer(l['text']):
                out.append({'kind': 'issue_date', 'value': m.group(1), 'page': p['page'], 'excerpt': l['text'][:200]})
    return out[:10]


def _revisions(pages):
    out = []
    for p in pages:
        for l in _body(p):
            for m in REVISION.finditer(l['text']):
                out.append({'term': m.group(1).lower(), 'number': m.group(2), 'page': p['page'], 'clause': l.get('clause'), 'excerpt': l['text'][:220]})
    return out[:200]


def _related(pages):
    found = {}
    for p in pages:
        for l in _body(p):
            for name, rx in RELATED.items():
                if re.search(rx, l['text'], re.I):
                    e = found.setdefault(name, {'document': name, 'mentions': 0, 'pages': []})
                    e['mentions'] += 1
                    if p['page'] not in e['pages'] and len(e['pages']) < 30: e['pages'].append(p['page'])
    return list(found.values())


def _deferred(pages):
    out = []
    for p in pages:
        for l in _body(p):
            m = DEFERRED.search(l['text'])
            if m: out.append({'page': p['page'], 'clause': l.get('clause'), 'excerpt': l['text'][:240]})
    return out[:300]


# ------------------------------------------------------------------ quote verification (used for every extracted requirement)
def page_text(doc: dict, page: int) -> str:
    p = next((x for x in doc['pages'] if x['page'] == page), None)
    return ' '.join(l['text'] for l in (p or {}).get('lines', []) if not l.get('hf'))


def find_quote(doc: dict, quote: str, page: int | None = None) -> dict | None:
    """Locate a quotation in the document (optionally on a given page, spanning a page break). Returns page/clause or None.
    Used to reject any extracted requirement whose quotation does not actually exist."""
    q = norm_for_match(quote)
    if len(q) < 8: return None
    cands = [page] if page else [p['page'] for p in doc['pages']]
    for pg in cands:                                                   # single-page matches first
        if pg is not None and q in norm_for_match(page_text(doc, pg)):
            return {'page': pg, 'clause': clause_at(doc, pg, quote), 'spans_pages': False}
    for pg in cands:                                                   # then a quote broken across a page boundary
        if pg is not None and q in norm_for_match(page_text(doc, pg) + ' ' + page_text(doc, pg + 1)):
            return {'page': pg, 'clause': clause_at(doc, pg, quote), 'spans_pages': True}
    return None


def clause_at(doc: dict, page: int, quote: str) -> str | None:
    p = next((x for x in doc['pages'] if x['page'] == page), None)
    if not p: return None
    q = norm_for_match(quote)[:40]
    last = None
    for l in p['lines']:
        if l.get('clause'): last = l['clause']
        if q and q[:25] in norm_for_match(l['text']): return l.get('clause') or last
    return last
