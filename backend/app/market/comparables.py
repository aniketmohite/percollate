"""Comparable-auction selection and market statistics over a normalised dataset (app.market.ingest).

Selection is explained: each auction is included or excluded with a reason. Defaults come from the tender profile (technology
keywords) and are user-adjustable. Statistics are counts and ranges over the selected auctions ("k of n"), never probabilities.
"""
import re, statistics
from collections import defaultdict

from app.market.product import ISTS, CNI, TECH_PATTERNS, compare, normalize_product, tags as product_tags

# Whole-word term patterns (counted in the tender text as a fallback when its product cannot be read from a table or heading).
TECH = {**TECH_PATTERNS, 'cni': CNI, 'ists': ISTS}


def tech_tags(text: str) -> set:
    return product_tags(normalize_product(text))


def tender_profile(tender_kb: dict | None) -> dict:
    """The current tender's normalised product (technology, grid connection, offtake), read from its summary table, title or
    heading (see app.tender.extract.tender_product). For tenders analysed before products were recorded: from the title and
    running header, then from terms used at least 3 times in the text (uncertain)."""
    if not tender_kb: return {'tags': [], 'product': None, 'source': 'no tender analysed'}
    prod = tender_kb.get('product')
    terms = tender_kb.get('technology_terms') or {}
    if not prod or not prod.get('technology'):
        head = ' '.join(str(tender_kb.get(k) or '') for k in ('title', 'running_header', 'identifier'))
        prod = {**normalize_product(head, short_label=False), 'method': 'title_or_header', 'excerpt': head[:300]}
        if not prod['technology']:
            used = [k for k in ('solar', 'wind', 'storage', 'hybrid', 'fdre') if terms.get(k, 0) >= 3]
            if used:
                prod = {**normalize_product(' '.join(used) + (' ISTS' if terms.get('ists', 0) >= 3 else ''), short_label=False),
                        'method': 'term_counts', 'excerpt': None}
                prod['uncertain'] = True; prod['reasons'] = prod['reasons'] + ['technology inferred from how often terms appear in the text']
    tags = product_tags(prod)
    if terms.get('cni', 0) >= 3: tags.add('cni')                         # C&I offtake named repeatedly (not only in the heading)
    if terms.get('ists', 0) >= 3 and not prod.get('connection'): tags.add('ists')
    return {'tags': sorted(tags), 'product': prod, 'title': tender_kb.get('title'), 'header': tender_kb.get('running_header'), 'term_counts': terms,
            'source': {'table_row': 'the technology row of the tender\'s summary table', 'title': 'the tender title', 'running_header': 'the tender\'s running header',
                       'first_page': 'the tender\'s first page', 'title_or_header': 'the tender title / running header',
                       'term_counts': 'terms used at least 3 times in the tender text'}.get(prod.get('method'), 'unknown')}


def _v(rec, f):
    x = rec.get(f) or {}
    return x.get('value')


def stacks(dataset: dict) -> dict:
    """auction_id -> bids usable for replay (dropped duplicates removed; values as normalised)."""
    out = defaultdict(list)
    for b in dataset['bids']:
        if b.get('_dropped'): continue
        aid = str((b.get('auction_id') or {}).get('original'))
        out[aid].append(b)
    return out


def select(dataset: dict, profile: dict, flt: dict | None = None) -> dict:
    flt = flt or {}
    st = stacks(dataset)
    auctions = {str(a['auction_id']['original']): a for a in dataset['auctions']}
    for aid in st:                                          # bid-only datasets: synthesise auction records from the bids
        if aid not in auctions:
            b0 = st[aid][0]
            auctions[aid] = {'auction_id': {'original': aid}, 'category': b0.get('category') or {}, 'auction_date': b0.get('auction_date') or {}, '_ref': b0['_ref'], '_derived': True}
    tags = set(profile.get('tags') or [])
    tprod = profile.get('product') or normalize_product(' '.join(sorted(tags)), short_label=False)
    want_cats = flt.get('categories')
    quality = {q['check']: q for q in dataset['quality']}
    nonstd = set((quality.get('non_standard_capacity_unit') or {}).get('auctions') or [])
    under = set((quality.get('undersubscribed') or {}).get('auctions') or [])
    pending = {p['auction_id']: p['id'] for p in dataset['proposals'] if p['type'] == 'unit_conversion' and p['status'] != 'accepted' and p.get('auction_id')}
    col_pending = sorted({p['id'] for p in dataset['proposals'] if p['type'] in ('currency_assumption', 'unit_conversion') and not p.get('auction_id') and p['status'] == 'proposed'})
    structural = {}
    for chk in ('winners_only', 'incomplete_auction', 'non_inr_currency', 'awards_exceed_capacity'):
        for q in dataset['quality']:
            if q['check'] == chk:
                for a in q.get('auctions') or []: structural.setdefault(a, []).append(chk.replace('_', ' '))
    pend_dup = {str((b.get('auction_id') or {}).get('original')): b['_pending_duplicate'] for b in dataset['bids'] if b.get('_pending_duplicate')}
    rows, included = [], []
    for aid, a in sorted(auctions.items()):
        cat = str((a.get('category') or {}).get('original') or '')
        name = str((a.get('tender_name') or {}).get('original') or '')
        aprod = normalize_product(cat, short_label=True)
        if not aprod['technology'] and name: aprod = {**normalize_product(cat + ' ' + name, short_label=False), 'original': cat or name}
        elif not aprod['connection'] and name:                 # the category names the technology only; the tender name may give the connection
            n2 = normalize_product(name, short_label=False)
            if n2['connection'] and n2['technology'] in (None, aprod['technology']): aprod = {**aprod, 'connection': n2['connection'], 'connection_from': 'tender name'}
        ctags = product_tags(aprod)
        reasons, blockers, unsure = [], [], []
        if want_cats is not None:
            ok_cat = cat in want_cats
            if not ok_cat: reasons.append(f'category "{cat}" not selected')
        elif not tprod.get('technology'):
            ok_cat = False; reasons.append('the tender technology is unknown')
        else:
            ok_cat, why, unsure = compare(tprod, aprod)
            reasons += why
        d = _v(a, 'auction_date')
        if flt.get('date_from') and d and d < flt['date_from']: reasons.append('before the date range')
        if flt.get('date_to') and d and d > flt['date_to']: reasons.append('after the date range')
        if aid in nonstd: reasons.append('capacity unit is not plain MW')
        if not st.get(aid): reasons.append('no bid rows')
        if flt.get('exclude_undersubscribed') and aid in under: reasons.append('undersubscribed')
        if aid in (flt.get('exclude_ids') or []): reasons.append('excluded by you')
        if aid in pending: blockers.append(pending[aid])
        blockers += col_pending
        if aid in structural: reasons.append('data problem: ' + ', '.join(structural[aid]))
        if aid in pend_dup: blockers.append(pend_dup[aid])
        bad = [b for b in st.get(aid, []) if _v(b, 'final_tariff') is None or _v(b, 'quoted_capacity_mw') is None]
        if bad: reasons.append(f'{len(bad)} bid(s) without tariff or capacity')
        cap = _v(a, 'capacity_offered_mw'); cap_src = 'dataset'
        if cap is None and st.get(aid):
            aw = sum(_v(b, 'capacity_awarded_mw') or 0 for b in st[aid])
            if aw > 0: cap, cap_src = aw, 'derived: total awarded MW (capacity offered not in the data)'
        if cap is None and not reasons: reasons.append('capacity offered unknown')
        row = {'auction_id': aid, 'category': cat, 'auction_date': d, 'capacity_offered_mw': cap, 'capacity_source': cap_src, 'bids': len(st.get(aid, [])),
               'included': not reasons and not blockers, 'reasons': reasons, 'pending_decisions': blockers, 'undersubscribed': aid in under,
               'tags': sorted(ctags), 'derived_auction_record': bool(a.get('_derived')),
               'product': {k: aprod.get(k) for k in ('original', 'technology', 'connection', 'product')}, 'uncertain': unsure}
        if ok_cat and blockers and not [r for r in reasons if not r.startswith('category')]:
            row['would_be_included_after_decisions'] = True
        rows.append(row)
        if row['included']: included.append(aid)
    blocking = sorted({p for r in rows if r.get('would_be_included_after_decisions') for p in r['pending_decisions']})
    cats = sorted({r['category'] for r in rows})
    cni_present = any('cni' in tech_tags(c) for c in cats)
    unsure_conn = [r['auction_id'] for r in rows if r['included'] and r['uncertain']]
    derived = [r['auction_id'] for r in rows if r['included'] and r['capacity_source'] != 'dataset']
    return {'included': included, 'n': len(included), 'rows': rows, 'capacities': {r['auction_id']: r['capacity_offered_mw'] for r in rows if r['included']},
            'derived_capacity_auctions': derived, 'criteria': _criteria(tags, flt), 'categories_available': cats,
            'blocking_decisions': blocking, 'cni_examples_present': cni_present, 'tender_tags': sorted(tags),
            'like_for_like': bool(cni_present or 'cni' not in tags),
            'tender_product': {k: tprod.get(k) for k in ('original', 'technology', 'connection', 'offtake', 'product', 'uncertain', 'reasons', 'method', 'page', 'excerpt')},
            'notes': (['The tender technology is unknown (analyse the tender or choose categories): no auction is selected automatically.']
                      if want_cats is None and not tprod.get('technology') else [])
                     + ([f'{len(unsure_conn)} included auction(s) do not state their grid connection: they are compared on technology only.'] if unsure_conn else [])
                     + ([f'The tender\'s product is uncertain ({"; ".join(tprod.get("reasons") or [])}).'] if want_cats is None and tprod.get('technology') and tprod.get('uncertain') else [])
                     + ([] if cni_present or 'cni' not in tags else ['The tender is for C&I offtake, but the dataset has no C&I auctions: the closest comparables are not the same product.'])
                     + ([f'{len(derived)} auction(s) have no capacity offered in the data; their total awarded MW is used as the auction capacity.'] if derived else [])
                     + (['The dataset declares itself synthetic/mock: results describe this dataset, not the real market.'] if dataset.get('synthetic_declared') else [])}


def _criteria(tags, flt):
    c = [f'categories: {", ".join(flt["categories"])}' if flt.get('categories') is not None else f'same technology as the tender ({", ".join(sorted(tags)) or "unknown"})',
         *([] if flt.get('categories') is not None or 'ists' not in tags else ['same grid connection as the tender (ISTS)']),
         'capacity in plain MW', 'tariffs in INR/kWh (unit conversions decided by you)', 'bid rows with tariff and capacity']
    if flt.get('date_from') or flt.get('date_to'): c.append(f'auction date {flt.get("date_from") or "…"} to {flt.get("date_to") or "…"}')
    if flt.get('exclude_undersubscribed'): c.append('fully subscribed auctions only')
    return c


def market_stats(dataset: dict, sel: dict) -> dict:
    st = stacks(dataset)
    auctions = {str(a['auction_id']['original']): a for a in dataset['auctions']}
    per = []
    for aid in sel['included']:
        bs = st[aid]
        fin = [_v(b, 'final_tariff') for b in bs if _v(b, 'final_tariff') is not None]
        won = [b for b in bs if (_v(b, 'capacity_awarded_mw') or 0) > 0 or (_v(b, 'capacity_awarded_mw') is None and _v(b, 'successful') is True)]
        clearing = max((_v(b, 'final_tariff') for b in won), default=None) if won else None
        a = auctions.get(aid, {})
        drops = [(_v(b, 'first_round_tariff') - _v(b, 'final_tariff')) for b in bs if _v(b, 'first_round_tariff') is not None and _v(b, 'final_tariff') is not None]
        qbid = sum(_v(b, 'quoted_capacity_mw') or 0 for b in bs)
        per.append({'auction_id': aid, 'date': _v(a, 'auction_date') or _v(bs[0], 'auction_date'), 'capacity_offered_mw': _v(a, 'capacity_offered_mw'),
                    'bidders': len(bs), 'bid_mw': qbid, 'l1': min(fin) if fin else None, 'clearing': clearing,
                    'subscription': round(qbid / _v(a, 'capacity_offered_mw'), 3) if _v(a, 'capacity_offered_mw') else None,
                    'mean_drop_first_to_final': round(statistics.mean(drops), 4) if drops else None, 'ceiling': _v(a, 'ceiling_tariff')})
    cl = [p['clearing'] for p in per if p['clearing'] is not None]
    by_year = defaultdict(list)
    for p in per:
        if p['clearing'] is not None and p['date']: by_year[p['date'][:4]].append(p['clearing'])
    grid = sorted({round(x, 2) for x in cl})
    at_or_above = [{'tariff': g, 'k': sum(1 for c in cl if c >= g - 1e-9), 'n': len(cl)} for g in grid]
    return {'per_auction': per, 'n': len(per),
            'clearing': {'min': min(cl) if cl else None, 'max': max(cl) if cl else None, 'mean': round(statistics.mean(cl), 4) if cl else None,
                         'median': statistics.median(cl) if cl else None, 'sd': round(statistics.stdev(cl), 4) if len(cl) > 1 else None},
            'clearing_by_year': {y: {'n': len(v), 'mean': round(statistics.mean(v), 4)} for y, v in sorted(by_year.items())},
            'cleared_at_or_above': at_or_above,
            'wording': 'Counts of comparable historical auctions; they are not probabilities of winning.'}


def dataset_summary(dataset: dict) -> dict:
    """Whole-dataset descriptive counts (normalised values; dropped duplicates excluded)."""
    from collections import Counter
    st = stacks(dataset)
    auctions = dataset['auctions']
    cats = Counter(str((a.get('category') or {}).get('original') or 'unknown') for a in auctions) if auctions else \
        Counter(str((bs[0].get('category') or {}).get('original') or 'unknown') for bs in st.values())
    agencies = Counter(str((a.get('agency') or {}).get('original') or 'unknown') for a in auctions)
    years = Counter(str(_v(a, 'auction_date') or '')[:4] or 'unknown' for a in auctions)
    caps = sorted(_v(a, 'capacity_offered_mw') for a in auctions if _v(a, 'capacity_offered_mw') is not None)
    won, lost = [], []
    part = Counter(); quoted = awarded = 0.0
    for aid, bs in st.items():
        seen = set()
        for b in bs:
            t = _v(b, 'final_tariff'); aw = _v(b, 'capacity_awarded_mw')
            if t is not None and not (b.get('final_tariff') or {}).get('implausible'):
                (won if (aw or 0) > 0 or (b.get('successful') or {}).get('value') else lost).append(t)
            quoted += _v(b, 'quoted_capacity_mw') or 0; awarded += aw or 0
            k = (b.get('bidder') or {}).get('group') or (b.get('bidder') or {}).get('display')
            if k and k not in seen: part[k] += 1; seen.add(k)
    q = lambda xs: {'n': len(xs), 'min': min(xs), 'median': statistics.median(xs), 'max': max(xs)} if xs else {'n': 0}
    return {'auctions': len(auctions) or len(st), 'bids': sum(len(v) for v in st.values()), 'categories': dict(cats), 'agencies': dict(agencies),
            'auctions_by_year': dict(sorted(years.items())), 'capacity_offered_mw': q(caps), 'winning_final_tariffs': q(won), 'losing_final_tariffs': q(lost),
            'quoted_mw_total': quoted, 'awarded_mw_total': awarded,
            'bidder_participation': [{'bidder': k, 'auctions': v} for k, v in part.most_common(15)],
            'note': 'Tariffs awaiting a unit decision are left out of the tariff distributions; bidder names are display-normalised (groups only if you merged them).'}
