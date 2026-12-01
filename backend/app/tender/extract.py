"""Deterministic tender requirement extraction over a parsed document model (app.tender.document).

Pipeline: sentences (with page/clause provenance) -> catalogue candidates -> consolidation per concept (agreement, conflict,
illustrations excluded) -> missing items (searched, never defaulted) -> structural checks (cross-references, duplicate
labels, deferred information, referenced-but-absent documents, amendments) -> interpretations the user must confirm.
Every quotation is a verbatim substring of the document text and is re-verified with document.find_quote.
"""
import hashlib, re
from collections import defaultdict

from app.tender import catalog as C
from app.tender.document import clause_at, find_quote, norm_for_match

ABBR = re.compile(r'(?:\b(?:No|Nos|Rs|Cl|Sr|Dt|viz|vs|Ltd|Pvt|Co|Govt|approx|Annex|Fig|Vol|Sec|Art|i\.e|e\.g|etc|Mr|Ms|Dr|St|max|min)|\b[A-Z])\.$')
CLAUSE_REF = re.compile(r'\b(?:Clause|Cl\.?|Section|Para(?:graph)?|Article)\s+(?:No\.?\s*)?(\d{1,2}(?:\.\d{1,3}){1,3})\b')
ANNEX_REF = re.compile(r'\b(Annexure|Annex|Appendix|Schedule)[\s\-–]*([A-Z]|[IVX]{1,4})\b(?![a-z])')
EXTERNAL_AFTER = re.compile(r'\s*(?:\([^)]{0,30}\)\s*)?(?:["\u201c][^"\u201d]{0,80}["\u201d]\s*)?(?:of|in|under)\s+(?:the\s+)?'
                            r'(?:PPA|PSA|NIT|agreement|power\s+purchase|power\s+sale|guidelines|regulations?|act)\b', re.I)   # a clause of another document
TOC_LINE = re.compile(r'\.{4,}|…{2,}|\s\d{1,3}\s*$')


def _sid(*parts) -> str:
    return hashlib.sha1('|'.join(str(p) for p in parts).encode()).hexdigest()[:10]


# ------------------------------------------------------------------ sentences with provenance
def sentences(doc: dict, source: str = 'main') -> list[dict]:
    """Groups consecutive body lines of the same clause (also across a page break), then splits into sentences.
    Each sentence: text, page (where it starts), clause, spans_pages, source, and provenance flags: `ocr` (with mean/min
    confidence and suspicious tokens), `uncertain_order` (reading order not established) and `footnote` (non-normative)."""
    groups = []
    for p in doc['pages']:
        for l in p['lines']:
            if l.get('hf') or not l['text'].strip(): continue
            fn = bool(l.get('footnote'))
            g = groups[-1] if groups else None
            if g and g['clause'] == l.get('clause') and g['footnote'] == fn and (g['pages'][-1][0] in (p['page'], p['page'] - 1)):
                if g['pages'][-1][0] != p['page']: g['pages'].append((p['page'], len(g['text'])))
                g['marks'].append((len(g['text']) + 1, l)); g['text'] += ' ' + l['text']
            else:
                groups.append({'clause': None if fn else l.get('clause'), 'text': l['text'], 'pages': [(p['page'], 0)], 'footnote': fn, 'marks': [(0, l)]})
    out = []
    for g in groups:
        t = g['text']; start = 0
        cuts = []
        for m in re.finditer(r'[.;?!](?=\s+(?:[A-Z(•"“]|\d{1,2}(?:\.\d+)*\s+[A-Z]|[ivx]{1,4}[.)]\s))', t):
            if ABBR.search(t[max(0, m.start() - 8): m.end()]): continue
            cuts.append(m.end())
        cuts.append(len(t))
        for c in cuts:
            s = t[start:c].strip()
            if len(s) >= 12:
                off = start + (len(t[start:c]) - len(t[start:c].lstrip()))
                pg = max(pp for pp, o in g['pages'] if o <= off)
                last = max(pp for pp, o in g['pages'] if o < c)
                ls = [l for i, (o, l) in enumerate(g['marks']) if o < c and (i + 1 == len(g['marks']) or g['marks'][i + 1][0] > off)]
                ocr_ls = [l for l in ls if l.get('ocr')]
                sent = {'text': s, 'page': pg, 'clause': g['clause'], 'spans_pages': last != pg, 'source': source}
                if ocr_ls:
                    sent['ocr'] = {'only': len(ocr_ls) == len(ls), 'mean_conf': round(sum(l.get('conf') or 0 for l in ocr_ls) / len(ocr_ls), 1),
                                   'min_conf': min((l.get('min_conf') or 0) for l in ocr_ls), 'suspect': [x for l in ocr_ls for x in (l.get('suspect') or [])]}
                if any(l.get('uncertain_order') for l in ls): sent['uncertain_order'] = True
                if g['footnote']: sent['footnote'] = True
                out.append(sent)
            start = c
    return out


def _quote(sentence: str, spans: list[tuple[int, int]], limit: int = 420) -> str:
    lo = min(a for a, _ in spans); hi = max(b for _, b in spans)
    a = max(0, lo - 120); b = min(len(sentence), max(hi + 100, a + 60))
    if b - a > limit: a = max(0, hi - limit + 40); b = min(len(sentence), a + limit)
    while a > 0 and sentence[a - 1] not in ' (': a -= 1
    while b < len(sentence) and sentence[b] not in ' ,;)': b += 1
    return sentence[a:b].strip()


def _is_illustrative(s: dict, clause_titles: dict, value_pos: int) -> bool:
    """An example/illustration, not a requirement: the sentence introduces an example before the value, or it sits in an
    illustration clause without normative wording. A rule followed by a parenthetical example ("24 months (for e.g. ...)") is normative."""
    title = (clause_titles.get(s.get('clause')) or '')
    m = C.ILLUSTRATIVE.search(s['text'])
    if m and m.start() <= value_pos: return True
    return bool(re.search(r'illustrat|example', title, re.I) and not C.NORMATIVE.search(s['text']))


# ------------------------------------------------------------------ candidates
def candidates(doc: dict, sents: list[dict]) -> dict[str, list[dict]]:
    titles = {c['id']: c['title'] for c in doc['clauses']}
    out = defaultdict(list)
    for s in sents:
        txt = s['text']
        if TOC_LINE.search(txt[:200]) and len(txt) < 200 and re.search(r'\.{4,}', txt): continue
        for r in C.CATALOG:
            for trig_rx in r.triggers:
                trig = trig_rx.search(txt)
                if not trig: continue
                if any(x.search(txt[max(0, trig.start() - 200): trig.end() + 250]) for x in r.excludes): continue

                f = r.extract(txt, trig)
                if f is None: continue
                if r.plausible and isinstance(f.value, (int, float)) and not isinstance(f.value, bool) and not (r.plausible[0] <= f.value <= r.plausible[1]):
                    continue
                q = _quote(txt, [trig.span(), f.span])
                out[r.id].append({'value': f.value, 'unit': f.unit, 'detail': f.detail, 'quote': q, 'page': s['page'], 'clause': s.get('clause'),
                                  'source': s.get('source', 'main'), 'illustrative': _is_illustrative(s, titles, f.span[0]) or bool(s.get('footnote')),
                                  'footnote': bool(s.get('footnote')), 'ocr': s.get('ocr'), 'uncertain_order': bool(s.get('uncertain_order')),
                                  'condition': (lambda m: txt[:160] if m else None)(C.CONDITION.search(txt[:max(0, trig.start()) + 40] or txt[:60])),
                                  'sentence': txt[:900]})
                break
    return out


def _cell_label(text: str) -> str:
    t = re.sub(r'\s*\([^)]*\)\s*', ' ', str(text or ''))
    return re.sub(r'\s+', ' ', re.sub(r'[:*.]+$', '', t.strip())).strip().lower()


def table_rows(doc: dict):
    """(page, label, value, quote, verified) for each two-or-more-cell row of the document's tables. The quote is the row as it
    appears in the page text when it can be found there (verified), otherwise the row's cells joined."""
    for t in doc.get('tables') or []:
        for row in t.get('rows') or []:
            cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
            if len(cells) < 2: continue
            label, value = cells[0], ' '.join(cells[1:])
            quote, ok = f'{label} {value}', False
            for q in (f'{label} {value}', value):
                if find_quote(doc, q, t['page']): quote, ok = q, True; break
            yield t['page'], label, value, quote, ok


TABLE_RANGE = re.compile(r'\d\s*(?:MW|GW)?\s*(?:to|–|-|—|and)\s*\d|\b(?:minimum|maximum|min\.?|max\.?|per\s+bidder|up\s+to|upto|each)\b', re.I)


def table_candidates(doc: dict, source: str = 'main') -> tuple[dict, dict]:
    """Candidates from summary-table rows (same shape as prose candidates) and {concept: citation} for rows stating that a value
    is not given. Excludes are applied to the row's own value only: a neighbouring row is not context."""
    out, absent = defaultdict(list), {}
    for page, label, value, quote, ok in table_rows(doc):
        nl = _cell_label(label)
        for cid, pats in C.TABLE_LABELS.items():
            conf = next((c for rx, c in pats if rx.fullmatch(nl)), None)
            if conf is None: continue
            r = C.BY_ID[cid]
            if C.STATED_ABSENT.search(value):
                absent.setdefault(cid, {'page': page, 'quote': quote, 'verified': ok, 'source': source}); break
            if any(x.search(value) for x in r.excludes): break
            if cid == 'tender_capacity_mw' and len(C.MW.findall(value)) != 1: break          # a range or several capacities: not one total
            if cid == 'tender_capacity_mw' and conf == 'medium' and TABLE_RANGE.search(value): break
            text = f'{label} {value}'
            f = r.extract(text, re.match(re.escape(label), text))
            if f is None: continue
            if r.plausible and isinstance(f.value, (int, float)) and not isinstance(f.value, bool) and not (r.plausible[0] <= f.value <= r.plausible[1]): break
            det = {**f.detail, 'raw': f.detail.get('raw') or value, 'table_label': label, 'extraction': 'table_row', 'label_confidence': conf}
            out[cid].append({'value': f.value, 'unit': f.unit, 'detail': det, 'quote': quote, 'page': page, 'clause': clause_at(doc, page, quote),
                             'source': source, 'illustrative': False, 'footnote': False, 'ocr': None, 'uncertain_order': False, 'condition': None,
                             'sentence': text[:900], 'table': True, 'quote_found': ok})
            break
    return out, absent


def tender_product(doc: dict, title: str = '', header: str = '') -> dict:
    """The tender's product (technology, grid connection, offtake), normalised, with where it was read. Order: a summary-table
    row naming the technology; the document title; the running header; the first page's heading lines. Nothing found: unknown."""
    from app.market.product import normalize_product
    for page, label, value, quote, ok in table_rows(doc):
        if C.PRODUCT_LABEL.fullmatch(_cell_label(label)):
            p = normalize_product(value, short_label=False)
            if p['technology']:
                return {**p, 'method': 'table_row', 'page': page, 'excerpt': quote, 'verified': ok, 'confidence': 'medium' if p['uncertain'] else 'high'}
    first = next((pg for pg in doc['pages'] if pg['lines']), None)
    head_lines = ' '.join(l['text'] for l in (first or {}).get('lines', [])[:8] if not l.get('hf'))
    for method, text, page in (('title', title, None), ('running_header', header, None), ('first_page', head_lines, (first or {}).get('page'))):
        p = normalize_product(text, short_label=False)
        if p['technology']:
            return {**p, 'method': method, 'page': page, 'excerpt': text[:300], 'verified': method == 'first_page',
                    'confidence': 'medium' if p['uncertain'] else 'high' if method != 'first_page' else 'medium'}
    return {**normalize_product(''), 'method': None, 'page': None, 'excerpt': None, 'verified': False, 'confidence': 'low', 'uncertain': True,
            'reasons': ['the tender\'s technology could not be read']}


def _key(v):
    if isinstance(v, float): return round(v, 6)
    if isinstance(v, list): return tuple(v)
    return v


# ------------------------------------------------------------------ consolidation
def consolidate(docs: dict, cands: dict, source_ids: dict) -> list[dict]:
    """docs: {'main': doc, '<amendment source id>': doc}; cands from all documents; returns requirement dicts (contract-shaped)."""
    reqs = []
    for r in C.CATALOG:
        cs = cands.get(r.id, [])
        real = [c for c in cs if not c['illustrative']]
        conditional = [c for c in real if c.get('condition')]
        uncond = [c for c in real if not c.get('condition')]
        if conditional and uncond:
            # a conditional DIFFERENT value is a condition (recorded below), not a contradiction; a conditional statement of the SAME value
            # still takes part in consistency checks (e.g. "> 50 MW" in a special case vs "not less than 50 MW" in general)
            same = {_key(u['value']) for u in uncond}
            real = uncond + [c for c in conditional if _key(c['value']) in same]
        if r.id == 'tie_break' and real:                     # the order is spread across consecutive steps: merge by position
            seen, order = set(), []
            for c in sorted(real, key=lambda c: (c['page'], c['source'])):
                for x in c['value']:
                    if x not in seen: seen.add(x); order.append(x)
            reqs.append(_req(r, order, real[:4], docs, source_ids, 'explicit', 'high' if len(order) > 1 else 'medium'))
            continue
        if not real:
            if r.expect == 'usual':
                reqs.append(_missing(r, cs))
            continue
        by_val = defaultdict(list)
        for c in real: by_val[_key(c['value'])].append(c)
        main_vals = {k for k, v in by_val.items() if any(c['source'] == 'main' for c in v)}
        amend_vals = {k for k, v in by_val.items() if any(c['source'] != 'main' for c in v)} - main_vals
        if amend_vals and main_vals:                          # an amendment states a different value: user decides precedence
            rq = _req(r, real[0]['value'], real, docs, source_ids, 'conflicting', 'medium')
            rq['conflict'] = 'conflicting'; rq['interpretation_status'] = 'required'
            rq['interpretations'] = [_opt(f'value:{k}', f'{_fmt(k, r)} ({_where(v)})') for k, v in by_val.items()]
            rq['conflict_detail'] = {'type': 'amendment_changes_value', 'values': [{'value': k if not isinstance(k, tuple) else list(k), 'where': _where(v)} for k, v in by_val.items()]}
            reqs.append(rq); continue
        if len(by_val) == 1:
            val = real[0]['value']
            words_bad = any(c['detail'].get('words_disagree') for c in real)
            incl = {c['detail'].get('inclusive_of_threshold') for c in real if 'inclusive_of_threshold' in c['detail']}
            rq = _req(r, val, real, docs, source_ids, 'explicit', 'high' if len(real) >= 1 else 'medium')
            if words_bad:
                rq.update(kind='conflicting', conflict='conflicting', interpretation_status='required', confidence='low')
                rq['conflict_detail'] = {'type': 'figures_vs_words', 'values': [{'figures': c['value'], 'words': c['detail'].get('words_value'),
                                                                                 'where': _where([c])} for c in real if c['detail'].get('words_disagree')]}
                rq['interpretations'] = [_opt('figures', f'Use the figure {_fmt(val, r)}'), _opt('words', 'Use the amount written in words')]
            if len(incl) > 1:
                rq.update(kind='conflicting', conflict='conflicting', interpretation_status='required', confidence='medium')
                rq['conflict_detail'] = {'type': 'threshold_inclusivity', 'values': [{'comparator': c['detail'].get('comparator'), 'where': _where([c]),
                                                                                      'quote': c['quote']} for c in real]}
                u = f" {real[0]['unit']}" if real[0].get('unit') else ''
                rq['interpretations'] = [_opt('inclusive', f'A project of exactly {_fmt(val, r)}{u} is allowed (at least {_fmt(val, r)}{u})'),
                                         _opt('exclusive', f'A project must be more than {_fmt(val, r)}{u}')]
            reqs.append(rq)
        else:
            top = max(by_val.values(), key=len)
            rq = _req(r, top[0]['value'], real, docs, source_ids, 'conflicting', 'low')
            rq['conflict'] = 'conflicting'; rq['interpretation_status'] = 'required'
            rq['conflict_detail'] = {'type': 'different_values', 'values': [{'value': k if not isinstance(k, tuple) else list(k), 'where': _where(v)} for k, v in by_val.items()]}
            rq['interpretations'] = [_opt(f'value:{k}', f'{_fmt(k, r)} ({_where(v)})') for k, v in by_val.items()]
            reqs.append(rq)
    by = {r['id']: r for r in reqs}
    for rq in reqs:                                               # attach conditional values (exceptions) to their requirement
        vals = {_key(c['value']) for c in cands.get(rq['id'], []) if not c['illustrative'] and not c.get('condition')}
        cs = [c for c in cands.get(rq['id'], []) if not c['illustrative'] and c.get('condition') and _key(c['value']) not in vals]
        if cs and rq['kind'] != 'missing' and any(not c.get('condition') for c in cands.get(rq['id'], []) if not c['illustrative']):
            rq['conditions'] = [f"{c['value'] if not isinstance(c['value'], float) else f'{c["value"]:,.6g}'} {c.get('unit') or ''} when: {c['condition']} (p{c['page']})".strip()
                                for c in cs][:6]
            rq['detail']['conditional_values'] = [{'value': c['value'], 'page': c['page'], 'clause': c.get('clause'), 'condition': c['condition']} for c in cs][:6]
            rq['evidence'].append(f'{len(cs)} conditional value(s) recorded as conditions, not contradictions.')
    dec = by.get('tariff_decimals')
    if dec and dec['kind'] == 'explicit' and dec['detail'].get('precision_mode') and (by.get('tariff_precision_mode') or {}).get('kind', 'missing') == 'missing':
        r = C.BY_ID['tariff_precision_mode']                                       # same sentence states both (e.g. "...; further digits shall be ignored")
        pm = {**dec, 'id': r.id, 'concept': r.id, 'name': r.name, 'rule_field': r.rule_field, 'value': {**dec['value'], 'value': dec['detail']['precision_mode'],
              'original': dec['detail']['precision_mode']}, 'unit': None, 'interpretation_text': f"Extra tariff digits are {'ignored (truncated)' if dec['detail']['precision_mode'] == 'truncate' else 'rounded'}"}
        reqs = [x for x in reqs if x['id'] != r.id] + [pm]
    return reqs


def _where(cs):
    return ', '.join(sorted({f"p{c['page']}" + (f" cl {c['clause']}" if c.get('clause') else '') + ('' if c['source'] == 'main' else ' (amendment)') for c in cs}))


def _fmt(v, r):
    if isinstance(v, bool): return 'yes' if v else 'no'
    if isinstance(v, (int, float)):
        u = r.unit if hasattr(r, 'unit') else ''
        return f'{v:,.6g}'
    return str(v)


def _opt(oid, text, suggested=False):
    return {'option_id': oid, 'text': text, 'suggested': suggested}


def _req(r, value, cs, docs, source_ids, kind, confidence) -> dict:
    refs, verified = [], True
    for c in cs[:5]:
        d = docs[c['source']]
        hit = find_quote(d, c['quote'], c['page'])
        if not hit: verified = False
        pg = next((p for p in d['pages'] if p['page'] == c['page']), {})
        refs.append({'source_id': source_ids[c['source']], 'ref_type': 'pdf_clause' if c.get('clause') else 'pdf_page', 'page': c['page'],
                     'printed_page': pg.get('printed'), 'clause': c.get('clause'), 'excerpt': c['quote'][:600], 'extractor': 'tender-catalog@1'})
    unit = next((c['unit'] for c in cs if c.get('unit')), None)
    detail = {}
    for c in cs: detail.update({k: v for k, v in c['detail'].items() if k not in ('raw',)})
    native = [c for c in cs if not (c.get('ocr') or {}).get('only') and not c.get('uncertain_order')]
    weak = None
    if not native:                                           # only OCR text or rows with uncertain reading order support this value
        o = [c['ocr'] for c in cs if c.get('ocr')]
        weak = {'ocr': bool(o), 'uncertain_order': any(c.get('uncertain_order') for c in cs),
                'mean_conf': min((x['mean_conf'] for x in o), default=None), 'min_conf': min((x['min_conf'] for x in o), default=None),
                'suspect_tokens': sorted({t for x in o for t in x['suspect']})[:10]}
        detail['weak_evidence'] = weak
    rq = {'id': r.id, 'concept': r.id, 'name': r.name, 'category': r.category, 'original_clause': cs[0]['quote'][:1200],
            'value': {'original': cs[0]['detail'].get('raw', value) if not isinstance(value, list) else value, 'value': value, 'unit': unit,
                      'status': 'not_needed'},
            'unit': unit, 'currency': 'INR' if unit and 'INR' in unit else None, 'references': refs,
            'validation': 'quote_verified' if verified else 'unverified', 'conflict': 'none', 'interpretations': [],
            'kind': kind, 'extraction_method': 'deterministic', 'confidence': confidence if verified else 'low',
            'interpretation_status': 'not_needed', 'affects': r.affects, 'rule_field': r.rule_field, 'detail': detail,
            'evidence': [f"{len(cs)} statement(s): {_where(cs)}"], 'conditions': [], 'exceptions': [],
            'interpretation_text': _reading(r, value, detail, unit)}
    if weak:
        why = []
        if weak['ocr']: why.append(f"read by OCR from a scanned page (mean confidence {weak['mean_conf']}, lowest word {weak['min_conf']})" +
                                   (f"; suspicious characters: {', '.join(weak['suspect_tokens'])}" if weak['suspect_tokens'] else ''))
        if weak['uncertain_order']: why.append('taken from a row whose reading order could not be established')
        if detail.get('skipped_number'): why.append(f"the value was found after another unreadable number ({detail['skipped_number']})")
        if detail.get('currency_not_recognised'): why.append('the currency symbol was not recognised')
        rq.update(kind='suggested', extraction_method='ocr' if weak['ocr'] else 'deterministic', interpretation_status='suggested',
                  validation='ocr_text' if weak['ocr'] else rq['validation'],
                  confidence='low' if (weak['min_conf'] or 100) < 60 or weak['suspect_tokens'] or detail.get('skipped_number') or detail.get('currency_not_recognised') else 'medium')
        rq['evidence'].append('Not verified: ' + '; '.join(why) + '. Confirm the value against the page before it is used.')
    return rq


def _missing(r, cs) -> dict:
    terms = C.ABSENCE_TERMS.get(r.id, [p.pattern for p in r.triggers][:3])
    illus = [c for c in cs if c['illustrative']]
    return {'id': r.id, 'concept': r.id, 'name': r.name, 'category': r.category, 'original_clause': '',
            'value': {'original': None, 'value': None, 'status': 'not_needed', 'missing': True,
                      'missing_reason': 'Not stated in the document' + (' (only in an illustration/example)' if illus else '')},
            'unit': None, 'references': [], 'validation': 'unverified', 'conflict': 'missing', 'interpretations': [], 'kind': 'missing',
            'extraction_method': 'deterministic', 'confidence': 'high' if not illus else 'medium', 'interpretation_status': 'not_needed',
            'affects': r.affects, 'rule_field': r.rule_field, 'detail': {'searched_terms': terms, 'illustrative_mentions': len(illus)},
            'evidence': [f"Searched for: {', '.join(terms)}"], 'conditions': [], 'exceptions': [],
            'interpretation_text': f'{r.name}: not stated in the tender document. {r.description}'.strip()}


def _reading(r, v, detail, unit=None) -> str:
    if v is None: return ''
    if r.id.endswith('_per_mw') and isinstance(v, (int, float)):
        s = f'{r.name}: INR {v:,.0f} per MW'
        if detail.get('plus_taxes'): s += ' plus applicable taxes'
        return s
    if r.id == 'tie_break': return 'Ties broken by: ' + ' → '.join({'time_stamp': 'earlier time stamp', 'financial_bid': 'lower first-round (financial) bid',
                                                                       'capacity': 'larger capacity', 'lots': 'draw of lots'}.get(x, x) for x in v)
    if r.id == 'price_band_pct': return f'Successful bidders: final tariff up to L1 + {v:g}% of L1 (inclusive)'
    if r.id == 'effective_capacity_factor': return f'Capacity eligible for award: {v:g} × total qualified bid capacity (capped at the tendered capacity)'
    if r.id == 'tariff_precision_mode': return f"Extra tariff digits are {'ignored (truncated)' if v == 'truncate' else 'rounded'}"
    if r.id == 'era_extension_trigger': return {'zone_change': 'Auto-extension only when a bid changes the bidder\'s zone', 'any_bid': 'Auto-extension on any bid in the final minutes'}.get(v, str(v))
    if isinstance(v, bool): return f'{r.name}: {"yes" if v else "no"}'
    if isinstance(v, (int, float)):
        u = {'%': '%', None: ''}.get(unit, f' {unit}') if unit else ''
        if detail.get('comparator') and r.id == 'min_award_mw': return f'{r.name}: {v:g}{u} ("{detail["comparator"]}" in the text)'
        return f'{r.name}: {v:,.6g}{u}'
    return f'{r.name}: {v}'


# ------------------------------------------------------------------ structural checks
def structural(doc: dict, sents: list[dict], source_id: str) -> list[dict]:
    """Cross-references to clauses/annexes that do not exist, duplicate annex labels, deferred information, documents the
    tender relies on but does not contain, amendment mentions. Generic: derived from the document's own structure."""
    out = []
    ids = {c['id'] for c in doc['clauses']}
    tops = {c['id'].split('.')[0] for c in doc['clauses']}
    seen = set()
    for s in sents:
        for m in CLAUSE_REF.finditer(s['text']):
            ref = m.group(1)
            if re.search(r'regulation|standard|\bcode\b|\bact\b|guideline|\bIEC\b|\bIS\s*\d|CEA|CERC', s['text'][max(0, m.start() - 80): m.end() + 80], re.I) or \
                    EXTERNAL_AFTER.match(s['text'][m.end(): m.end() + 100]):
                continue                                                     # a clause of an external instrument
            if ref in ids or ref.split('.')[0] not in tops: continue          # unknown top-level: likely an external document's clause
            parent = '.'.join(ref.split('.')[:-1])
            if parent in ids and any(i.startswith(ref + '.') for i in ids): continue
            k = (ref, s['page'])
            if k in seen: continue
            seen.add(k)
            out.append(_struct('unresolved_reference', f'Reference to clause {ref} which does not exist in this document', s, source_id,
                               {'reference': ref, 'type': 'clause'}, 'The reference may be a numbering error; the intended clause is not known.'))
    # annex labels: referenced but absent, and duplicates
    kind = lambda w: {'ANNEX': 'Annexure', 'ANNEXURE': 'Annexure'}.get(w.upper(), w.capitalize())
    heads = defaultdict(list)
    for sec in doc['sections']:
        m = re.match(r'(ANNEXURE|ANNEX|APPENDIX|SCHEDULE)\s+([A-Z]|[IVX]{1,4})\b', sec['id'])
        if m and not TOC_LINE.search(sec['title'] or ''): heads[(kind(m.group(1)), m.group(2))].append(sec)
    for (knd, lab), secs in heads.items():
        titles = {norm_for_match(x['title'])[:40] for x in secs if x['title']}
        pages = sorted({x['page'] for x in secs})
        if len(titles) > 1 and len(pages) > 1 and pages[-1] - pages[0] >= 1:
            out.append({'id': f'duplicate_label:{lab}' if knd == 'Annexure' else f'duplicate_label:{knd}-{lab}', 'kind': 'conflicting', 'category': 'other',
                        'name': f'{knd} label {lab} used for different contents',
                        'references': [{'source_id': source_id, 'ref_type': 'pdf_page', 'page': x['page'], 'excerpt': f"{x['id']} {x['title']}"[:600]} for x in secs[:4]],
                        'detail': {'titles': [x['title'] for x in secs]}, 'affects': 'information',
                        'interpretation_text': f'The same {knd.lower()} label appears with different titles; references to it are ambiguous.'})
    cited = defaultdict(list)
    for s in sents:
        for m in ANNEX_REF.finditer(s['text']):
            cited[(kind(m.group(1)), m.group(2))].append(s)
    have_kinds = {k for k, _ in heads}
    for (knd, lab), ss in cited.items():
        if (knd, lab) not in heads and knd in have_kinds:
            out.append(_struct('unresolved_reference', f'{knd} {lab} is referred to but not present in this document', ss[0], source_id,
                               {'reference': f'{knd} {lab}', 'type': 'annex', 'mentions': len(ss)}, f'The referenced {knd.lower()} may be missing or mislabelled.'))
    # documents relied on but not included
    sec_titles = ' '.join(norm_for_match(x['title'] or '') for x in doc['sections'])
    for rd in doc['related_documents']:
        name = rd['document']
        if name in ('Guidelines', 'Corrigendum', 'Standard Bidding Document'): continue
        long = {'PPA': 'power purchase agreement', 'PSA': 'power sale agreement', 'NIT': 'notice inviting tender'}.get(name, name.lower())
        if rd['mentions'] >= 2 and long not in sec_titles:
            out.append({'id': f'referenced_document:{name}', 'kind': 'missing', 'category': 'other', 'name': f'{name} referred to but not included',
                        'references': [{'source_id': source_id, 'ref_type': 'pdf_page', 'page': p} for p in rd['pages'][:6]],
                        'detail': {'mentions': rd['mentions'], 'pages': rd['pages']}, 'affects': 'both',
                        'interpretation_text': f'The tender refers to the {name} {rd["mentions"]} times, but its terms are not part of this file. '
                                               f'Terms that live only in the {name} cannot be checked.'})
    deferred = [d for d in doc['deferred_references']]
    if deferred:
        by_target = defaultdict(list)
        for d in deferred:
            m = re.search(r'as per (?:the )?(\w+)', d['excerpt'], re.I)
            by_target[(m.group(1).upper() if m else 'LATER INTIMATION')].append(d)
        for tgt, ds in by_target.items():
            out.append({'id': f'deferred:{tgt.lower()}', 'kind': 'missing', 'category': 'timeline' if tgt == 'NIT' else 'other',
                        'name': f'Information deferred to {tgt}', 'references': [{'source_id': source_id, 'ref_type': 'pdf_page', 'page': d['page'],
                                                                                   'clause': d.get('clause'), 'excerpt': d['excerpt'][:600]} for d in ds[:6]],
                        'detail': {'count': len(ds)}, 'affects': 'information',
                        'interpretation_text': f'{len(ds)} statement(s) defer information to {tgt.lower() if tgt == "LATER INTIMATION" else tgt}; it is not in this file.'})
    return out


def _struct(kind, title, s, source_id, detail, reading):
    return {'id': f'{kind}:{_sid(title, s["page"])}', 'kind': kind, 'category': 'other', 'name': title,
            'references': [{'source_id': source_id, 'ref_type': 'pdf_clause' if s.get('clause') else 'pdf_page', 'page': s['page'], 'clause': s.get('clause'),
                            'excerpt': s['text'][:600]}], 'detail': detail, 'affects': 'information', 'interpretation_text': reading}


def amendments(docs: dict, source_ids: dict) -> dict:
    main = docs['main']
    mentions = main['revisions']
    issued = [m for m in mentions if m.get('number') or re.search(r'\bissued\b|\bvide\b|dated', m['excerpt'], re.I)]
    return {'amendment_documents': [{'source_id': source_ids[k], 'pages': d['page_count'], 'identifiers': d['identifiers'][:3], 'dates': d['dates'][:3]}
                                    for k, d in docs.items() if k != 'main'],
            'mentions_in_main': len(mentions), 'specific_mentions': issued[:20],
            'note': ('No amendment document was uploaded. The tender mentions amendments/corrigenda in general terms; any issued later must be '
                     'uploaded as a tender amendment before relying on these requirements.') if len(docs) == 1 else
                    f'{len(docs) - 1} amendment document(s) analysed. Where an amendment states a different value, you choose which applies.'}


# ------------------------------------------------------------------ interpretations derived from rule semantics
def rule_interpretations(reqs: list[dict], cands: dict, sents: list[dict]) -> list[dict]:
    by = {r['id']: r for r in reqs}
    out = []
    band = by.get('price_band_pct')
    if band and band['kind'] != 'missing':
        rounding_stated = [s for s in sents if re.search(r'\brange\b|\bL1\b', s['text']) and re.search(r'\bround|\btruncat', s['text'], re.I)
                           and not C.ILLUSTRATIVE.search(s['text'])]
        if not rounding_stated:
            evidence = _band_illustration(cands, sents, band['value']['value'])
            out.append({'id': 'price_band_rounding', 'question': 'How is the upper bound of the successful-bidder range (L1 + x%) rounded to the tariff precision?',
                        'reason': 'The tender states the percentage but not how the bound is rounded to the quoted precision.' + (f' {evidence["note"]}' if evidence else ''),
                        'options': [_opt('truncate', 'Truncate to the tariff precision (e.g. 1.683 → 1.68)'), _opt('round_half_up', 'Round to the nearest (e.g. 1.685 → 1.69)'),
                                    _opt('exact', 'No rounding: compare against the exact value')],
                        'affects': ['auction_simulation'], 'evidence': evidence, 'references': band['references'][:2], 'rule_field': 'price_band_rounding'})
    step = by.get('capacity_step_mw')
    if any(by.get(k) and by[k]['kind'] != 'missing' for k in ('partial_mandatory_acceptance_pct', 'partial_refuse_below_pct')):
        stated = [s for s in sents if re.search(r'partial', s['text'], re.I) and re.search(r'multiples?\s+of', s['text'], re.I)]
        if not stated:
            out.append({'id': 'partial_award_granularity', 'question': 'In what steps can a partial (balance) award be made to the last successful bidder?',
                        'reason': 'The tender allows partial awards but does not state their granularity.',
                        'options': [_opt('capacity_step', f"In multiples of the bid capacity step ({step['value']['value']:g} MW)" if step and step['kind'] != 'missing' else 'In multiples of the bid capacity step'),
                                    _opt('whole_mw', 'Any whole number of MW'), _opt('no_partial', 'No partial awards in simulation (full or nothing)')],
                        'affects': ['auction_simulation'], 'references': (by.get('partial_mandatory_acceptance_pct') or {}).get('references', [])[:2],
                        'rule_field': 'partial_award_step_mw'})
    ext = cands.get('era_extension_trigger', [])
    classes = {c['value'] for c in ext if not c['illustrative']}
    if len(classes) > 1:
        out.append({'id': 'era_extension_trigger', 'question': 'Which e-RA auto-extension trigger applies?',
                    'reason': 'Two statements describe the auto-extension trigger differently.',
                    'options': [_opt(v, {'zone_change': 'Only a bid that changes the bidder\'s zone extends the auction', 'any_bid': 'Any bid in the final minutes extends the auction'}.get(v, v)) for v in sorted(classes)],
                    'affects': ['information'], 'references': [{'page': c['page'], 'clause': c['clause'], 'excerpt': c['quote']} for c in ext[:4]],
                    'note': 'Historical replay uses final tariffs only, so this does not change simulated outcomes.'})
    band_cuf = by.get('cuf_band')
    if band_cuf and band_cuf['kind'] != 'missing' and re.search(r'of\s+(?:the\s+)?declared', band_cuf['original_clause'] + ' '.join(
            c['sentence'] for c in cands.get('cuf_band', [])), re.I):
        out.append({'id': 'cuf_band_basis', 'question': 'Is the CUF tolerance band relative to the declared CUF, or in absolute percentage points?',
                    'reason': 'The band is expressed as a percentage "of the declared value", which can be read either way.',
                    'options': [_opt('relative', 'Relative (e.g. -15% of 31% = 26.35%)'), _opt('absolute', 'Absolute points (e.g. 31% - 15 = 16%)')],
                    'affects': ['compliance'], 'references': band_cuf['references'][:2]})
    specific = {i['id'] for i in out}
    for r in reqs:
        if r['id'] in specific: continue                          # a specific interpretation already covers this concept
        if r.get('interpretation_status') == 'required' and r.get('interpretations'):
            out.append({'id': f'requirement:{r["id"]}', 'question': f'{r["name"]}: which statement applies?', 'reason': (r.get('conflict_detail') or {}).get('type', 'conflict'),
                        'options': r['interpretations'], 'affects': ['auction_simulation'] if r.get('rule_field') else [r.get('affects', 'information')],
                        'references': r['references'][:4], 'requirement_id': r['id'], 'rule_field': r.get('rule_field')})
    return out


def _band_illustration(cands, sents, pct):
    """If an illustration states both L1 and the range bound, report which rounding modes reproduce it (evidence, not a decision)."""
    for i, s in enumerate(sents):
        nxt = sents[i + 1] if i + 1 < len(sents) and sents[i + 1].get('clause') == s.get('clause') else None
        text = s['text'] + (' ' + nxt['text'] if nxt else '')          # an example may span two sentences
        if not C.ILLUSTRATIVE.search(text) and 'range' not in text.lower(): continue
        m1 = re.search(r'L1\s+tariff[^.]{0,40}?' + C.CUR + r'\s*(\d+\.\d+)', text, re.I)
        m2 = re.search(r'range[^:]{0,40}:\s*' + C.CUR + r'\s*(\d+\.\d+)', text, re.I) or \
             re.search(r'(?:up\s*to|not\s+exceeding|till|maximum\s+of)\s*' + C.CUR + r'\s*(\d+\.\d+)[^.]{0,60}?\b(?:eligible|successful|award)', text, re.I)
        if m1 and m2:
            from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
            l1, shown = Decimal(m1.group(1)), Decimal(m2.group(1))
            exact = l1 * (1 + Decimal(str(pct)) / 100)
            q = Decimal(1).scaleb(-len(m2.group(1).split('.')[1]))
            modes = {'truncate': exact.quantize(q, ROUND_DOWN), 'round_half_up': exact.quantize(q, ROUND_HALF_UP), 'exact': exact}
            ok = [k for k, v in modes.items() if v == shown]
            return {'page': s['page'], 'l1': str(l1), 'shown_bound': str(shown), 'exact_bound': str(exact), 'consistent_with': ok,
                    'note': f'The illustration on page {s["page"]} shows L1 {l1} and a bound of {shown} (exact {exact.normalize()}); it is consistent with '
                            f'{", ".join(ok) or "no simple rule"} and therefore does not settle the question on its own.' if len(ok) != 1 else
                            f'The illustration on page {s["page"]} (L1 {l1}, bound {shown}) is consistent only with "{ok[0]}"; please confirm.'}
    return None


ABSENT_OPTIONS = {   # material rule field -> options when the tender does not state it (the user chooses; nothing is assumed)
    'tariff_ceiling': [('none', 'No tariff ceiling applies (any tariff is eligible)')],
    'price_band_pct': [('none', 'No successful-bidder range: bids are filled in ascending order until the capacity is exhausted')],
    'effective_capacity_factor': [('full', 'The full tendered capacity is available for award (no reduction for subscription)')],
    'tie_break': [('unknown', 'Unknown: ties at the margin are shown as conditional outcomes (ranges)')],
    'min_award_mw': [('none', 'No minimum award size'), ('use_min_bid', 'The minimum award equals the minimum bid capacity')],
    'partial_mandatory_acceptance_pct': [('all_mandatory', 'Every partial award must be accepted'), ('all_optional', 'Partial awards may always be refused')],
    'min_bid_mw': [('none', 'No minimum bid capacity')], 'max_bid_mw': [('none', 'No maximum bid capacity')],
    'capacity_step_mw': [('none', 'No capacity multiple')],
    'tariff_decimals': [('default', 'Assume two decimals, extra digits truncated (application default)')],
}


def absence_interpretations(reqs, doc) -> list[dict]:
    by = {r['id']: r for r in reqs}
    weak_pages = sorted(set(doc.get('unreadable_pages', [])) | set(doc.get('ocr_pages', [])) | set(doc.get('layout_uncertain_pages', [])))
    out = []
    for field, opts in ABSENT_OPTIONS.items():
        rid = {'tariff_decimals': 'tariff_decimals'}.get(field, field)
        r = by.get(rid)
        if r is None or r['kind'] != 'missing': continue
        name = r.get('name') or field
        reason = f'The tender does not state {name.lower()}. A simulation needs an explicit choice; nothing is assumed.'
        if weak_pages: reason += (f' Pages {", ".join(map(str, weak_pages[:12]))} could not be read reliably (scanned, OCR or uncertain layout): the rule may be '
                                  'stated there. Check them, or upload a readable copy, before choosing.')
        out.append({'id': f'rule_absent:{field}', 'question': f'{name}: not stated in the tender. How should the simulation treat it?', 'reason': reason,
                    'options': [{'option_id': o, 'text': t, 'suggested': False} for o, t in opts], 'affects': ['auction_simulation', 'compliance'],
                    'references': [], 'rule_field': field, 'weak_pages': weak_pages})
    return out


# Mechanism classes the engine does not implement, recognised by what the sentence says about WHO IS PAID WHAT (or how bids are
# ranked), not by fixed phrases. Each class needs its semantic ingredients in one sentence; negated or non-tariff contexts
# (a fixed tariff, O&M escalation, a "uniform format") are excluded. Phase 6A: phrase-only matching missed 8/8 unseen phrasings.
_PAYV = r'(?:paid|payable|pay|apply|applies|applicable|receive|receives|settled|remunerated)'
_EVERY = r'(?:all|every|each|the\s+same|a\s+single|single|common|uniform)'
_MARGINAL = r'(?:highest|last|marginal|cut[- ]?off|clearing|most\s+expensive)'
_L1 = r'L\s*-?\s*1'
MECHANISM_CLASSES = [
    ('uniform/clearing price', [
        rf'\b{_EVERY}\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){{0,80}}\b(?:tariff|price|rate)\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){{0,120}}\b{_MARGINAL}\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){{0,40}}\b(?:accepted|winning|selected|successful|bid|offer|tariff|price)',
        rf'\b{_MARGINAL}\s+(?:accepted\s+|winning\s+)?(?:bid|tariff|price|rate|offer)\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){{0,140}}\b(?:all|every|each)\b',
        r'\birrespective\s+of\s+the\s+(?:tariff|price|rate)s?\s+(?:quoted|offered|bid)',
        r'\buniform[- ](?:price|tariff)\b(?!(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){0,40}\b(?:format|schedule|template|form|sheet)\b)', r'\bpay[- ]as[- ]clear\b',
        r'\bclearing\s+price\s+(?:shall|will)\s+(?:apply|be\s+paid)'], _PAYV),
    ('L1 matching', [
        rf'\b(?:match\w*|agree\w*|consent\w*|accept\w*|reduc\w*|lower\w*)\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){{0,80}}\b(?:to|at|with|for)\s+(?:the\s+)?(?:tariff\s+(?:discovered\s+)?(?:for|of)\s+)?{_L1}\b',
        rf'\b(?:offer\w*|allot\w*|award\w*|allocat\w*)\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){{0,80}}\bat\s+(?:the\s+)?{_L1}\s*(?:tariff|rate|price)',
        rf'\bat\s+(?:the\s+)?{_L1}\s+(?:tariff|rate|price)\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){{0,80}}\b(?:accept\w*|agree\w*|consent\w*)',
        r'\bbucket[- ]filling\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){0,120}\b(?:L\s*-?\s*1|lowest)\b', r'\bswiss\s+challenge\b', r'\b(?:L\s*-?\s*1|lowest)[- ]matching\b'], None),
    ('escalating or indexed tariff', [
        r'\btariff\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){0,80}\b(?:escalat\w*|increas\w*|ris(?:e|es|ing)|grow\w*|index\w*|revis\w*)\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){0,80}(?:per\s+annum|annual\w*|every\s+year|each\s+year|yearly|\d\s*%|percent|price\s+index|\bWPI\b|\bCPI\b|inflation)',
        r'(?:half|portion|part|share|\d+\s*%)\s+of\s+the\s+tariff\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){0,80}\b(?:index\w*|revis\w*|escalat\w*)',
        r'\bescalating\s+tariff\b', r'\btariff\s+escalation\s+of\b'], None),
    ('multi-attribute evaluation', [
        r'\b(?:combined|weighted|composite|total|overall)\s+(?:total\s+)?(?:score|marks|points)\b',
        r'\b(?:tariff|price)\b(?:[^.;]|(?<=\d)\.(?=\d)|(?<=\bRs)\.|(?<=\bNo)\.|(?<=\bCl)\.){0,40}\b(?:carries|accounts\s+for|has)\s+\d+\s*%\s+weight', r'\bmulti[- ]attribute\s+evaluation\b'], None),
    ('second price', [
        r'\b(?:second|next)[- ](?:lowest|best|ranked)\s+(?:quoted\s+)?(?:tariff|bid|price|offer)', r'\b(?:tariff|price)\s+quoted\s+by\s+the\s+(?:second|next)[- ](?:lowest|ranked)',
        r'\bvickrey\b', r'\bsecond[- ]price\b'], r'(?:paid|payable|pay|settled)'),
    ('other unsupported auction format', [r'\bdutch\s+auction\b'], None),
]
_MECH = [(name, [re.compile(p, re.I) for p in pats], re.compile(r'\b' + need + r'\b', re.I) if need else None) for name, pats, need in MECHANISM_CLASSES]
_NEGATED_TARIFF_CHANGE = re.compile(r'\b(?:fixed|firm|constant|no|without|not|never|neither)\b[^.;]{0,40}\b(?:escalat|index|increas|revis)', re.I)
_NON_TARIFF_SUBJECT = re.compile(r'\b(?:o\s*&\s*m|opex|operating|maintenance|cost|contracts?|wages?|insurance)\b[^.;]{0,30}\b(?:escalat|index|increas|inflat)', re.I)
_OWN_TARIFF = re.compile(r'\b(?:paid|payable|receive)\w*\s+(?:the\s+|at\s+the\s+)?(?:tariff|price|rate)\s+(?:quoted|offered|bid)\s+by\s+(?:it|them|that\s+bidder|the\s+bidder\s+itself)\b', re.I)


def mechanism_hits(text: str) -> list[tuple[str, str]]:
    """[(mechanism class, matched text)] for one sentence (empty when nothing unsupported is described)."""
    if C.ILLUSTRATIVE.search(text): return []
    out = []
    for name, pats, need in _MECH:
        if need is not None and not need.search(text): continue
        m = next((p.search(text) for p in pats if p.search(text)), None)
        if not m: continue
        if name == 'escalating or indexed tariff' and (_NEGATED_TARIFF_CHANGE.search(text) and not re.search(r'\d\s*%|percent', text)
                                                      or _NON_TARIFF_SUBJECT.search(text)):
            continue
        if name == 'uniform/clearing price' and _OWN_TARIFF.search(text): continue
        out.append((name, m.group(0)))
    return out


def unsupported_mechanisms(sents) -> list[dict]:
    found = [(s, mechanism_hits(s['text'])) for s in sents]
    hits = [s for s, h in found if h]
    if not hits: return []
    terms = sorted({f'{name}: "{txt.strip()[:60]}"' for _, h in found for name, txt in h})
    return [{'id': 'unsupported_mechanism', 'question': 'The tender describes an auction mechanism the simulation engine does not implement. How should it proceed?',
             'reason': f'Found: {", ".join(terms)}. The engine implements ascending-tariff allocation with a price band, eligible capacity, minimum award, partial '
                       'awards and tie-breaks; it does not fall back to a generic algorithm silently.',
             'options': [{'option_id': 'simulate_without', 'text': 'Simulate anyway; label every result "mechanism not modelled"', 'suggested': False}],
             'affects': ['auction_simulation'], 'rule_field': 'auction_mechanism',
             'references': [{'page': s['page'], 'clause': s.get('clause'), 'excerpt': s['text'][:400]} for s in hits[:4]]}]


STOP = set("""a an the of to in on for by with and or as at be is are was were shall will may must this that these those such any all each other its it their
their which who whom whose from under above below within without per said same such than then thereof therein hereby herein rfs clause clauses sub
section para paragraph provided provisions provision mentioned referred stated specified accordance mentioned also only not no case etc above below""".split())


def _stems(text):
    return {w[:5] for w in re.findall(r'[a-z]{3,}', text.lower()) if w not in STOP}


def reference_topics(doc, sents, source_id) -> list[dict]:
    """A reference whose surrounding words share nothing with the referenced clause may point to the wrong clause; the clause whose
    title and opening text match the topic best is suggested. Potential ambiguity only (never a blocker on its own)."""
    titles = {c['id']: c['title'] for c in doc['clauses']}
    body = defaultdict(str)
    for s in sents:
        if s.get('clause') and len(body[s['clause']]) < 600: body[s['clause']] += ' ' + s['text']
    target = {cid: _stems(titles.get(cid, '') + ' ' + body.get(cid, '')) for cid in titles}
    out, seen = [], set()
    for s in sents:
        for m in CLAUSE_REF.finditer(s['text']):
            ref = m.group(1)
            if ref not in target or len(target[ref]) < 5 or (ref, s['page']) in seen: continue
            if re.search(r'regulation|standard|\bact\b|guideline', s['text'][m.end(): m.end() + 60], re.I) or EXTERNAL_AFTER.match(s['text'][m.end(): m.end() + 100]): continue
            words = s['text'][max(0, m.start() - 160): m.start()] + ' ' + s['text'][m.end(): m.end() + 120]
            topic = _stems(words) - {'claus', 'bidde', 'proje', 'shall'}
            own_parent = '.'.join((s.get('clause') or '').split('.')[:-1])
            if own_parent and '.'.join(ref.split('.')[:-1]) == own_parent: continue        # sibling back-reference ("the event in 24.3")
            if len(topic) < 2 or s.get('clause') == ref or (s.get('clause') or '').startswith(ref + '.') or ref.startswith((s.get('clause') or '#') + '.'): continue
            if topic & target[ref]: continue
            own = s.get('clause') or '#'
            best = max(((cid, len(topic & st)) for cid, st in target.items() if cid not in (ref, own) and not own.startswith(cid + '.')),
                       key=lambda x: x[1], default=(None, 0))
            if best[1] < 1: continue
            seen.add((ref, s['page']))
            out.append({'id': f'reference_topic:{_sid(ref, s["page"])}', 'kind': 'unresolved_reference', 'category': 'other',
                        'name': f'Reference to clause {ref} may point to the wrong clause',
                        'references': [{'source_id': source_id, 'ref_type': 'pdf_clause' if s.get('clause') else 'pdf_page', 'page': s['page'], 'clause': s.get('clause'),
                                        'excerpt': s['text'][:600]}],
                        'detail': {'reference': ref, 'referenced_title': titles.get(ref), 'suggested_clause': best[0], 'suggested_title': titles.get(best[0]),
                                   'classification': 'potential_ambiguity'}, 'affects': 'information',
                        'interpretation_text': f'The words around this reference share nothing with clause {ref} ("{(titles.get(ref) or "")[:60]}"); clause {best[0]} '
                                               f'("{(titles.get(best[0]) or "")[:60]}") matches the topic better. Check which clause is meant.'})
    return out[:40]


def example_checks(reqs, sents, source_id) -> list[dict]:
    """Worked examples that contradict the formal rule (e.g. a range bound or a truncation example no reading of the rule reproduces)."""
    from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
    by = {r['id']: r for r in reqs}; out = []
    band = by.get('price_band_pct')
    if band and band['kind'] != 'missing' and isinstance(band['value'].get('value'), (int, float)):
        ev = _band_illustration({}, sents, band['value']['value'])
        if ev and not ev['consistent_with']:
            out.append({'id': 'example_conflicts_rule:price_band', 'kind': 'conflicting', 'category': 'auction_rule',
                        'name': 'Worked example contradicts the successful-bidder range rule',
                        'references': [{'source_id': source_id, 'ref_type': 'pdf_page', 'page': ev['page']}] + band['references'][:1],
                        'detail': {**ev, 'classification': 'confirmed_contradiction'}, 'affects': 'auction',
                        'interpretation_text': f'The example on page {ev["page"]} shows L1 {ev["l1"]} and a range bound of {ev["shown_bound"]}; the rule (L1 + '
                                               f'{band["value"]["value"]:g}%) gives {Decimal(ev["exact_bound"]).normalize()} before rounding. The formal rule is used; the example is not.'})
    dec = by.get('tariff_decimals'); mode = by.get('tariff_precision_mode')
    if dec and dec['kind'] != 'missing' and mode and mode['kind'] != 'missing':
        for s_ in sents:
            m = re.search(r'(?:INR|Rs\.?|₹)\s*(\d+\.\d{3,})[^.]{0,80}?(?:considered|taken|treated|read)\s+as\s+(?:INR|Rs\.?|₹)\s*(\d+\.\d+)', s_['text'], re.I)
            if not m: continue
            q = Decimal(1).scaleb(-int(dec['value']['value']))
            exp = Decimal(m.group(1)).quantize(q, ROUND_DOWN if mode['value']['value'] == 'truncate' else ROUND_HALF_UP)
            if exp != Decimal(m.group(2)):
                out.append({'id': f'example_conflicts_rule:precision:{s_["page"]}', 'kind': 'conflicting', 'category': 'auction_rule',
                            'name': 'Tariff-precision example contradicts the rule', 'references': [{'source_id': source_id, 'ref_type': 'pdf_page', 'page': s_['page'],
                                                                                                   'excerpt': s_['text'][:400]}],
                            'detail': {'example': m.group(0), 'rule_gives': str(exp), 'classification': 'confirmed_contradiction'}, 'affects': 'auction',
                            'interpretation_text': f'The example turns {m.group(1)} into {m.group(2)}, but the rule gives {exp}.'})
    return out


def all_interpretations(reqs, cands, sents, main_doc, carried=()) -> list[dict]:
    """Every decision the user must make, from one place (deterministic and AI-merged paths alike); one entry per id."""
    main_s = [x for x in sents if x['source'] == 'main']
    out = rule_interpretations(reqs, cands, sents) + list(carried) + absence_interpretations(reqs, main_doc) + unsupported_mechanisms(main_s)
    seen = set()
    return [i for i in out if not (i['id'] in seen or seen.add(i['id']))]


def run(docs: dict, source_ids: dict) -> dict:
    """docs: {'main': parsed_doc, <amendment key>: parsed_doc}; source_ids: same keys -> source uuid."""
    sents = []
    for k, d in docs.items(): sents += sentences(d, k)
    cands = defaultdict(list)
    absent = {}
    for k, d in docs.items():
        tab, ab = table_candidates(d, k)
        for cid, x in ab.items(): absent.setdefault(cid, x)
        prose = candidates(d, [s for s in sents if s['source'] == k])
        for cid in set(prose) | set(tab):
            # A table row and the run-on prose reading of the same row are one statement, not two: prose candidates on a page
            # where the table states the same value are dropped (no double counting); a different value is kept (a real conflict).
            tv = {(c['page'], _key(c['value'])) for c in tab.get(cid, [])}
            cands[cid] += tab.get(cid, []) + [c for c in prose.get(cid, []) if (c['page'], _key(c['value'])) not in tv]
    reqs = consolidate(docs, cands, source_ids)
    for rq in reqs:
        cs = [c for c in cands.get(rq['id'], []) if not c['illustrative']]
        if rq['kind'] != 'missing' and cs and all(c.get('table') for c in cs):
            rq['extraction_method'] = 'deterministic'
            rq['detail']['extraction'] = 'table_row'
            if any(c['detail'].get('label_confidence') == 'medium' for c in cs) and rq.get('confidence') == 'high':
                rq['confidence'] = 'medium'
                rq['evidence'].append(f"Read from a table row labelled \"{cs[0]['detail'].get('table_label')}\"; the label does not say explicitly that this is the tendered total.")
        a = absent.get(rq['id'])
        if rq['kind'] == 'missing' and a:
            d = docs[a['source']]
            rq['references'] = [{'source_id': source_ids[a['source']], 'ref_type': 'pdf_page', 'page': a['page'],
                                 'printed_page': next((p.get('printed') for p in d['pages'] if p['page'] == a['page']), None),
                                 'clause': clause_at(d, a['page'], a['quote']), 'excerpt': a['quote'][:600], 'extractor': 'tender-catalog@1'}]
            rq['validation'] = 'quote_verified' if a['verified'] else 'unverified'
            rq['value']['missing_reason'] = 'The tender states that it is not given'
            rq['detail']['stated_absent'] = True
            rq['evidence'] = [f"The tender says: \"{a['quote'][:200]}\" (p{a['page']})."]
    main_s = [x for x in sents if x['source'] == 'main']
    structure = structural(docs['main'], main_s, source_ids['main']) + example_checks(reqs, main_s, source_ids['main']) + \
        reference_topics(docs['main'], main_s, source_ids['main'])
    interps = all_interpretations(reqs, cands, sents, docs['main'])
    by = {r['id']: r for r in reqs}
    for i in interps:                                     # an absence the tender states in so many words is cited
        if i['id'].startswith('rule_absent:') and not i.get('references'):
            r = by.get(i['id'].split(':', 1)[1])
            if r and r['detail'].get('stated_absent'): i['references'] = r['references']
    return {'requirements': reqs, 'structural': structure, 'interpretations': interps, 'amendments': amendments(docs, source_ids),
            'candidate_counts': {k: len(v) for k, v in cands.items()}, 'sentence_count': len(sents),
            '_candidates': {k: [{x: c[x] for x in ('value', 'page', 'clause', 'quote', 'illustrative', 'source')} for c in v[:8]] for k, v in cands.items()}}
