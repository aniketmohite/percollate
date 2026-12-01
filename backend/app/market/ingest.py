"""Generic auction-history ingestion (xlsx/xlsm/csv): table discovery, header detection, column mapping, normalisation with
traceability, and data-quality checks. Nothing is hardcoded to a particular file: tables are found by their headers, fields by
synonyms, units by header text and magnitude.

Material transformations (unit conversions, date reinterpretations, duplicate removal, bidder-name merging) are *proposed*
with evidence; they take effect only when the user accepts them (recorded decisions). Every normalised value keeps its source
sheet/row/column and original value.
"""
import csv, io, math, re, statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

FIELDS = {   # field -> (level, synonyms (regex, matched against normalised header))
    'auction_id': ('both', [r'^(tender|auction|rfs|bid)\s*(id|no|number|ref|reference|code)\b', r'^id$', r'^(tender|auction|rfs)$']),
    'tender_name': ('both', [r'^(tender|auction)\s*name', r'^name\s+of\s+(the\s+)?tender', r'^title$']),
    'agency': ('auction', [r'^(agency|issuer|procurer|authority|nodal agency|implementing agency)\b']),
    'category': ('both', [r'^(category|technology|type|segment|product)\b']),
    'rfs_date': ('auction', [r'^(rfs|nit|tender|issue)\s*(issue\s*)?date']),
    'auction_date': ('both', [r'^(e-?ra|auction|reverse auction|ra|bid|result)\s*date', r'^date$']),
    'capacity_offered_mw': ('auction', [r'^capacity\s*(offered|tendered)', r'^(tender|tendered|offered)\s*capacity', r'^total\s+capacity\s*\(?mw']),
    'capacity_unit': ('auction', [r'^(capacity\s*)?unit']),
    'ceiling_tariff': ('auction', [r'ceiling', r'^(max|maximum)\s*tariff', r'tariff\s*cap']),
    'total_bid_mw': ('auction', [r'^total\s*capacity\s*bid', r'^(bid|bids)\s*capacity\s*total', r'^capacity\s*bid']),
    'subscription': ('auction', [r'subscription', r'over.?subscri']),
    'bidder_count': ('auction', [r'(no|number|count)\.?\s*of\s*bidders', r'^bidders$']),
    'l1_tariff': ('auction', [r'^l1\b', r'lowest\s*tariff']),
    'highest_winning_tariff': ('auction', [r'highest\s*winning', r'clearing\s*tariff', r'^h\s*w\s*t']),
    'capacity_awarded_mw': ('both', [r'capacity\s*(awarded|allocated|allotted)', r'^(awarded|allocated|allotted)\s*(capacity|mw)']),
    'remarks': ('auction', [r'^(remarks?|notes?|comments?)$']),
    'bidder': ('bid', [r'^bidder\b', r'^(developer|company|bidder name|participant|firm)\b',
                       r'^name\s+of\s+(the\s+)?(successful\s+|selected\s+|shortlisted\s+)?(bidder|developer|company|firm|generator)s?\b',
                       r'^(successful|selected)\s+(bidder|developer)s?\b']),
    'quoted_capacity_mw': ('bid', [r'^(quoted|bid|offered)\s*(capacity|quantum)', r'capacity\s*quoted', r'^quantum\b', r'^capacity$']),
    'first_round_tariff': ('bid', [r'(financial\s*bid|first[\s-]*round|initial|opening|envelope)\s*(tariff|price|bid)', r'^financial\s*bid']),
    'final_tariff': ('bid', [r'final\s*(e-?ra\s*)?(tariff|price)', r'^(discovered|quoted)\s*tariff', r'^tariff\b',
                             r'^(discovered|quoted|winning|bid|last\s+quoted)\s*(rate|price)\b']),
    'successful': ('bid', [r'^successful', r'^(won|winner|result|status|outcome|award\s+status|bid\s+outcome|bid\s+result)\??$']),
}
TARIFF_FIELDS = {'ceiling_tariff', 'l1_tariff', 'highest_winning_tariff', 'first_round_tariff', 'final_tariff'}
CAP_FIELDS = {'capacity_offered_mw', 'total_bid_mw', 'capacity_awarded_mw', 'quoted_capacity_mw'}
DATE_FIELDS = {'rfs_date', 'auction_date'}
NAME_SUFFIX = re.compile(r'\b(limited|ltd|pvt|private|llp|inc|incorporated|co|company|corp|corporation|plc|india|the)\b\.?', re.I)


def _norm_header(h) -> str:
    s = str(h or '').strip().lower()
    s = re.sub(r'\s*\((.*?)\)\s*', ' ', s)          # unit in parentheses handled separately
    return re.sub(r'[^a-z0-9?\-/ ]+', ' ', s).strip()


def _header_unit(h) -> str | None:
    m = re.search(r'\(([^)]*)\)', str(h or ''))
    return m.group(1).strip() if m else None


# ------------------------------------------------------------------ reading
MAX_CSV_CELL = 1 << 20


def read_tables(path: Path, max_rows: int) -> tuple[list[dict], list[str]]:
    """Returns (sheets [{name, rows: [[cell...]], formulas: {(r,c): formula}}], free-text notes)."""
    if path.suffix.lower() == '.csv':
        raw = path.read_bytes()
        text = raw.decode('utf-8-sig', errors='replace')
        try: dialect = csv.Sniffer().sniff(text[:4096], delimiters=',;\t|')
        except csv.Error: dialect = csv.excel
        csv.field_size_limit(MAX_CSV_CELL)
        rows = []
        try:
            for r in csv.reader(io.StringIO(text), dialect):
                rows.append([_csv_cell(c) for c in r])
                if len(rows) > max_rows + 50: break
        except csv.Error as e:
            if 'field larger' in str(e): raise ValueError(f'a cell in the CSV is larger than {MAX_CSV_CELL >> 20} MB') from None
            raise ValueError(f'the CSV could not be read ({str(e)[:80]})') from None
        return [{'name': path.stem, 'rows': rows, 'formulas': {}}], []
    import openpyxl
    wb_v = openpyxl.load_workbook(path, data_only=True, read_only=True)
    wb_f = openpyxl.load_workbook(path, data_only=False, read_only=True)
    sheets = []
    for ws_v, ws_f in zip(wb_v.worksheets, wb_f.worksheets):
        rows, formulas = [], {}
        for ri, (rv, rf) in enumerate(zip(ws_v.iter_rows(values_only=True), ws_f.iter_rows(values_only=True))):
            if ri >= max_rows + 50: break
            rows.append(list(rv))
            for ci, f in enumerate(rf):
                if isinstance(f, str) and f.startswith('='): formulas[(ri, ci)] = f
        sheets.append({'name': ws_v.title, 'rows': rows, 'formulas': formulas})
    wb_v.close(); wb_f.close()
    return sheets, []


def _csv_cell(c: str):
    c = c.strip()
    if c == '': return None
    try:
        if re.fullmatch(r'-?\d+', c): return int(c)
        if re.fullmatch(r'-?\d*\.\d+|-?\d+\.\d*', c): return float(c)
    except ValueError: pass
    return c


# ------------------------------------------------------------------ discovery
def map_headers(header: list) -> dict:
    out, used = {}, defaultdict(list)
    for ci, h in enumerate(header):
        nh = _norm_header(h)
        if not nh: continue
        for f, (_, pats) in FIELDS.items():
            for pi, p in enumerate(pats):
                if re.search(p, nh):
                    used[f].append({'column': ci, 'header': str(h), 'unit': _header_unit(h), 'pattern_rank': pi, 'exact': bool(re.fullmatch(p.strip('^$'), nh))})
                    break
    for f, cs in used.items():
        cs.sort(key=lambda c: (c['pattern_rank'], not c['exact'], c['column']))
        out[f] = {**cs[0], 'confidence': 'high' if len(cs) == 1 else 'needs_confirmation', 'alternatives': cs[1:]}
    # one column cannot be two fields: keep the better-ranked field
    by_col = defaultdict(list)
    for f, m in out.items(): by_col[m['column']].append(f)
    for col, fs in by_col.items():
        if len(fs) > 1:
            fs.sort(key=lambda f: (out[f]['pattern_rank'], f))
            for f in fs[1:]:
                alts = [a for a in out[f]['alternatives'] if a['column'] != col]
                if alts: out[f] = {**alts[0], 'confidence': 'needs_confirmation', 'alternatives': alts[1:]}
                else: del out[f]
    return out


def discover(sheets: list[dict]) -> list[dict]:
    """Find tables: the header row is the first row (within the top 30) with >= 3 mapped fields; level is bid if bidder +
    a tariff are mapped, auction if capacity offered / L1 / winning tariff are mapped."""
    tables, notes = [], []
    for sh in sheets:
        rows = sh['rows']
        best = None
        for ri, r in enumerate(rows[:30]):
            m = map_headers(r)
            if len(m) >= 3 and (best is None or len(m) > len(best[1])): best = (ri, m, None)
            if ri > 0 and rows[ri - 1]:                       # two-row / merged headers: "Tariff (INR/kWh)" over "Financial bid | Final"
                above, fill = [], None
                for c in list(rows[ri - 1]) + [None] * max(0, len(r) - len(rows[ri - 1])):
                    if isinstance(c, str) and c.strip(): fill = c.strip()
                    above.append(fill)
                combo = []
                for i, c in enumerate(r):                      # per column: "parent child" or "child parent", whichever names a known field
                    par = above[i] if i < len(above) else None; ch = str(c).strip() if c is not None else None
                    a = ' '.join(x for x in (par, ch) if x) or None; b2 = ' '.join(x for x in (ch, par) if x) or None
                    def rank(t):                               # most specific synonym matched (lower = more specific); 99 = none
                        if not t: return 99
                        nh = _norm_header(t)
                        return min((i for _, pats in FIELDS.values() for i, pt in enumerate(pats) if re.search(pt, nh)), default=99)
                    unit = _header_unit(par) if par else None
                    pick = a if rank(a) <= rank(b2) else b2
                    if pick and unit and '(' not in (pick or ''): pick = f'{pick} ({unit})'
                    combo.append(pick)
                mc = map_headers(combo)
                if len(mc) >= 3 and len(mc) > len(m) and (best is None or len(mc) > len(best[1])): best = (ri, mc, combo)
            if best and ri > best[0] + 2: break
        if not best:
            text = [str(c) for r in rows[:60] for c in r if isinstance(c, str) and len(str(c)) > 20]
            if text: notes.append({'sheet': sh['name'], 'text': text[:40]})
            continue
        ri, m, combo = best
        if 'bidder' not in m and 'quoted_capacity_mw' in m and 'capacity_offered_mw' not in m:
            # one row per auction (no bidder column): its "Capacity" / "Offered capacity" is the capacity the auction offered,
            # not a bid's quoted capacity
            m['capacity_offered_mw'] = {**m.pop('quoted_capacity_mw'), 'reason': 'capacity column of an auction-level table (no bidder column)'}
        level = 'bid' if 'bidder' in m and ('final_tariff' in m or 'first_round_tariff' in m) else \
                'auction' if any(k in m for k in ('capacity_offered_mw', 'l1_tariff', 'highest_winning_tariff', 'bidder_count')) else 'unknown'
        data = []
        for i, r in enumerate(rows[ri + 1:], start=ri + 1):
            if r is None or all(c is None or (isinstance(c, str) and not c.strip()) for c in r): continue
            data.append((i, r))
        pre = ' '.join(str(c) for r in rows[:ri] for c in (r or []) if isinstance(c, str))
        tables.append({'sheet': sh['name'], 'preamble': pre[:2000], 'header_row': ri, 'header': [str(c) if c is not None else '' for c in (combo or rows[ri])], 'multi_row_header': combo is not None,
                       'level': level, 'mapping': m,
                       'rows': data, 'formulas': {k: v for k, v in sh['formulas'].items() if k[0] > ri}})
    return tables, notes


# ------------------------------------------------------------------ normalisation helpers
MONTHS = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], start=1)}


def parse_date(v, prefer_day_first: bool | None = None) -> tuple[date | None, str, bool]:
    """(date, format_label, ambiguous)."""
    if v is None or v == '': return None, 'missing', False
    if isinstance(v, datetime): return v.date(), 'excel_date', False
    if isinstance(v, date): return v, 'excel_date', False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if 20000 <= v <= 80000: return date(1899, 12, 30) + timedelta(days=int(v)), 'excel_serial', False
        return None, 'unparsed_number', False
    s = str(v).strip()
    m = re.fullmatch(r'(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?', s)
    if m: return _mk(int(m[1]), int(m[2]), int(m[3])), 'iso', False
    m = re.fullmatch(r'(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})', s)
    if m:
        a, b, y = int(m[1]), int(m[2]), int(m[3]); y += 2000 if y < 100 else 0
        sep = re.search(r'[./-]', s).group(0)
        label = {'.': 'dd.mm.yyyy', '-': 'dd-mm-yyyy', '/': 'dd/mm/yyyy'}[sep]
        if a > 12 >= b: return _mk(y, b, a), label, False
        if b > 12 >= a: return _mk(y, a, b), label.replace('dd', 'MM').replace('mm', 'dd').replace('MM', 'mm'), False
        amb = a != b
        return (_mk(y, b, a) if prefer_day_first is not False else _mk(y, a, b)), label, amb
    m = re.fullmatch(r'(\d{1,2})[\s-]([A-Za-z]{3,9})[\s,-]+(\d{2,4})', s)
    if m and m[2][:3].lower() in MONTHS:
        y = int(m[3]); y += 2000 if y < 100 else 0
        return _mk(y, MONTHS[m[2][:3].lower()], int(m[1])), 'dd-Mon-yy', False
    m = re.fullmatch(r'([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})', s)
    if m and m[1][:3].lower() in MONTHS: return _mk(int(m[3]), MONTHS[m[1][:3].lower()], int(m[2])), 'Mon dd yyyy', False
    return None, 'unparsed_text', False


def _mk(y, mo, d):
    try: return date(y, mo, d)
    except ValueError: return None


def num(v) -> float | None:
    if v is None or isinstance(v, bool): return None
    if isinstance(v, (int, float)): return float(v) if math.isfinite(v) else None
    s = str(v).strip().replace(',', '')
    s = re.sub(r'^(INR|Rs\.?|₹)\s*', '', s, flags=re.I)
    try: return float(s)
    except ValueError: return None


def name_key(n: str) -> str:
    s = NAME_SUFFIX.sub(' ', str(n or '').lower())
    s = re.sub(r'[^a-z0-9 ]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def name_family(k: str) -> str:
    """Looser grouping for possible SPV variants ('narmada clean energy three' ~ 'narmada clean energy')."""
    toks = [t for t in k.split() if t not in ('one', 'two', 'three', 'four', 'five', 'i', 'ii', 'iii', 'iv', 'v', 'spv', 'solar', 'renewables', 'energy', 'power', 'green')]
    return ' '.join(toks[:2]) if toks else k


# ------------------------------------------------------------------ build records
def build(path: Path, source_id: str, decisions: dict, max_rows: int = 200_000) -> dict:
    sheets, _ = read_tables(path, max_rows)
    tables, text_notes = discover(sheets)
    readme = ' '.join(' '.join(t['text']) for t in text_notes).lower() + ' ' + ' '.join(t.get('preamble', '') for t in tables).lower()
    for sh in sheets:          # free text in sheets that are not tables (README, notes)
        if not any(t['sheet'] == sh['name'] for t in tables):
            readme += ' ' + ' '.join(str(c) for r in sh['rows'][:80] for c in r if isinstance(c, str)).lower()
    synthetic = bool(re.search(r'synthetic|mock|fictional|dummy|illustrative|not real', readme))
    bid_t = [t for t in tables if t['level'] == 'bid']
    auc_t = [t for t in tables if t['level'] == 'auction']
    if bid_t and not any('auction_id' in t['mapping'] for t in bid_t + auc_t):
        return {'schema': 'market-dataset/1', 'source_id': source_id, 'synthetic_declared': synthetic, 'readme_excerpt': readme[:600] or None,
                'tables': [table_summary(t) for t in tables], 'counts': {'auctions': 0, 'bids': 0}, 'auctions': [], 'bids': [], 'proposals': [], 'issues': [],
                'quality': [], 'blocking': {'code': 'NO_AUCTION_ID', 'message': 'Bid rows were found but no column identifies the auction each bid belongs to '
                            '(for example "Tender ID", "Auction ref", "RfS No."). Replay needs bids grouped by auction; add such a column. ' + recognised_text(tables)}}
    total_rows = sum(len(t['rows']) for t in tables)
    if total_rows > max_rows:
        raise ValueError(f'the dataset has more than {max_rows} rows (the limit)')
    auctions, bids = {}, []
    for t in auc_t:
        m = t['mapping']
        for ri, r in t['rows']:
            rec = _rec(t, m, ri, r, source_id)
            aid = rec['auction_id']['original']
            if aid is None: continue
            auctions.setdefault(str(aid).strip(), rec)
    for t in bid_t:
        m = t['mapping']
        for ri, r in t['rows']:
            rec = _rec(t, m, ri, r, source_id)
            if rec.get('auction_id', {}).get('original') is None and rec.get('bidder', {}).get('original') is None: continue
            bids.append(rec)
    proposals, issues = [], []
    _normalise_dates(auctions, bids, proposals, issues, decisions)
    hu = {(t['sheet'], f): (mm.get('unit') or '') for t in tables for f, mm in t['mapping'].items()}
    _normalise_units(auctions, bids, proposals, issues, decisions, hu)
    _units_from_headers(tables, auctions, bids, proposals, issues, decisions)
    _duplicates(bids, proposals, decisions)
    _names(bids, proposals, decisions)
    quality = _quality(auctions, bids, issues, tables)
    for q in quality:
        q.setdefault('kind', KIND.get(q['check'], 'suspected'))
    return {'schema': 'market-dataset/1', 'source_id': source_id, 'synthetic_declared': synthetic,
            'readme_excerpt': readme[:600] if readme else None,
            'tables': [{'sheet': t['sheet'], 'header_row': t['header_row'] + 1, 'level': t['level'], 'rows': len(t['rows']),
                        'mapping': {f: {k: v for k, v in mm.items() if k != 'alternatives'} | {'alternatives': [a['header'] for a in mm.get('alternatives', [])]}
                                    for f, mm in t['mapping'].items()},
                        'unmapped_columns': [h for i, h in enumerate(t['header']) if h and i not in {mm['column'] for mm in t['mapping'].values()}],
                        'formula_columns': sorted({t['header'][c] for (_, c) in t['formulas'] if c < len(t['header'])})} for t in tables],
            'counts': {'auctions': len(auctions), 'bids': len(bids)}, 'auctions': list(auctions.values()), 'bids': bids,
            'proposals': proposals, 'issues': issues, 'quality': quality}


def table_summary(t):
    return {'sheet': t['sheet'], 'header_row': t['header_row'] + 1, 'level': t['level'], 'rows': len(t['rows']),
            'mapping': {f: {k: v for k, v in mm.items() if k != 'alternatives'} | {'alternatives': [a['header'] for a in mm.get('alternatives', [])]} for f, mm in t['mapping'].items()},
            'unmapped_columns': [h for i, h in enumerate(t['header']) if h and i not in {mm['column'] for mm in t['mapping'].values()}],
            'formula_columns': sorted({t['header'][c] for (_, c) in t['formulas'] if c < len(t['header'])})}


REQUIRED_BID_FIELDS = (('auction_id', 'auction identifier'), ('bidder', 'bidder'), ('final_tariff', 'final tariff'), ('quoted_capacity_mw', 'quoted capacity'))


def recognised_text(tables) -> str:
    """Which columns were recognised and which required ones were not (so the user can rename headers and retry)."""
    if not tables: return ''
    parts = []
    for t in tables[:4]:
        got = sorted(t['mapping']); miss = [n for f, n in REQUIRED_BID_FIELDS if f not in t['mapping']]
        un = [h for i, h in enumerate(t['header']) if h and i not in {mm['column'] for mm in t['mapping'].values()}][:8]
        parts.append(f'Sheet "{t["sheet"]}" (header row {t["header_row"] + 1}, {len(t["rows"])} data row(s)): recognised {", ".join(got) or "nothing"}'
                     + (f'; not recognised: {", ".join(miss)}' if miss else '') + (f'; unrecognised headers: {", ".join(map(str, un))}' if un else '') + '.')
    return ' '.join(parts)


def _rec(t, m, ri, r, source_id):
    rec = {'_ref': {'source_id': source_id, 'ref_type': 'table_row', 'sheet': t['sheet'], 'row_index': ri + 1}}
    for f, mm in m.items():
        c = mm['column']
        v = r[c] if c < len(r) else None
        if isinstance(v, str): v = v.strip() or None
        rec[f] = {'original': v if not isinstance(v, (datetime, date)) else v.isoformat(), 'column': mm['header'], 'unit_header': mm.get('unit')}
        if f in TARIFF_FIELDS or f in CAP_FIELDS or f in ('subscription', 'bidder_count'):
            rec[f]['value'] = num(v)
        elif f in DATE_FIELDS:
            d, fmt, amb = parse_date(v)
            rec[f].update(value=d.isoformat() if d else None, format=fmt, ambiguous=amb)
        elif f == 'successful':
            s = str(v or '').strip().lower()
            rec[f]['value'] = True if s in ('yes', 'y', 'true', '1', 'won', 'successful', 'winner') else False if s in ('no', 'n', 'false', '0', 'lost', 'unsuccessful') else None
        else:
            rec[f]['value'] = v
    return rec


def _decided(decisions, pid):
    return (decisions.get(pid) or {}).get('decision')     # 'accept' | 'reject' | None


def _normalise_dates(auctions, bids, proposals, issues, decisions):
    recs = list(auctions.values()) + bids
    for f in DATE_FIELDS:
        fmts = Counter(r[f]['format'] for r in recs if f in r)
        if len([k for k in fmts if k not in ('missing',)]) > 1:
            issues.append({'id': f'mixed_date_formats:{f}', 'check': 'mixed_date_formats', 'severity': 'medium', 'field': f, 'counts': dict(fmts),
                           'message': f'{f.replace("_", " ")} uses {len(fmts)} formats: ' + ', '.join(f'{k} ({v})' for k, v in fmts.items()) + '. All were parsed; text dates are listed below.',
                           'rows': [r['_ref'] | {'original': r[f]['original'], 'parsed': r[f]['value'], 'format': r[f]['format']} for r in recs
                                    if f in r and r[f]['format'] not in ('excel_date', 'excel_serial', 'missing')][:50]})
        amb = [r for r in recs if f in r and r[f].get('ambiguous')]
        if amb:
            pid = f'date_order:{f}'
            dec = _decided(decisions, pid)
            proposals.append({'id': pid, 'type': 'date_interpretation', 'material': True, 'status': {'accept': 'accepted', 'reject': 'rejected'}.get(dec, 'proposed'),
                              'description': f'{len(amb)} {f.replace("_", " ")} value(s) could be day-first or month-first; read as day-first (dd.mm).',
                              'rows': [r['_ref'] | {'original': r[f]['original']} for r in amb[:30]], 'count': len(amb)})
            if dec == 'reject':
                for r in amb:
                    d, _, _ = parse_date(r[f]['original'], prefer_day_first=False); r[f]['value'] = d.isoformat() if d else None
            elif dec != 'accept':
                for r in amb: r[f]['pending'] = pid


DECLARED_SCALE = re.compile(r'mwh|paise|paisa', re.I)


def _normalise_units(auctions, bids, proposals, issues, decisions, header_units=None):
    """Tariff magnitude: values > 20 in an INR/kWh field are very likely paise/kWh. Proposed per auction, with evidence.
    Columns whose header DECLARES the unit (per MWh, paise) are handled from the header instead (Phase 6A: an "Rs/MWh" column was
    proposed for ÷100 as if it were paise)."""
    hu = header_units or {}
    declared = lambda r, f: bool(DECLARED_SCALE.search(hu.get((r['_ref'].get('sheet'), f), '') or ''))
    by_auction = defaultdict(list)
    for b in bids: by_auction[str(b.get('auction_id', {}).get('original'))].append(b)
    flagged = set()
    for aid, a in auctions.items():
        vals = [a[f]['value'] for f in ('l1_tariff', 'highest_winning_tariff', 'ceiling_tariff') if f in a and a[f]['value'] is not None]
        bvals = [b[f]['value'] for b in by_auction.get(aid, []) for f in ('final_tariff', 'first_round_tariff') if f in b and b[f]['value'] is not None]
        remark = str((a.get('remarks') or {}).get('original') or '')
        if any(v > 20 for v in vals + bvals) or re.search(r'paise|paisa', remark, re.I):
            flagged.add(aid)
    for aid in sorted(set(by_auction) - set(auctions)):
        if any(b[f]['value'] > 20 for b in by_auction[aid] for f in ('final_tariff', 'first_round_tariff') if f in b and b[f]['value'] is not None): flagged.add(aid)
    for aid in sorted(flagged):
        a = auctions.get(aid, {}); bs = by_auction.get(aid, [])
        recs = ([a] if a else []) + bs
        cells = [(r, f) for r in recs for f in TARIFF_FIELDS if f in r and r[f]['value'] is not None and r[f]['value'] > 20 and not declared(r, f)]
        if not cells: continue
        pid = f'paise_to_inr:{aid}'
        dec = _decided(decisions, pid)
        remark = str((a.get('remarks') or {}).get('original') or '')
        proposals.append({'id': pid, 'type': 'unit_conversion', 'material': True, 'status': {'accept': 'accepted', 'reject': 'rejected'}.get(dec, 'proposed'),
                          'auction_id': aid, 'transformation': 'paise/kWh -> INR/kWh (÷100)', 'count': len(cells),
                          'description': f'{aid}: {len(cells)} tariff value(s) between {min(r[f]["value"] for r, f in cells):g} and {max(r[f]["value"] for r, f in cells):g} '
                                         f'in INR/kWh columns are about 100× typical values' + (f'; the remark says "{remark[:120]}"' if remark else '') + '. Proposed: divide by 100.',
                          'evidence': {'remark': remark[:200] or None, 'sample': [{'row': r['_ref'].get('row_index'), 'sheet': r['_ref'].get('sheet'), 'field': f,
                                                                                    'original': r[f]['original']} for r, f in cells[:6]]}})
        for r, f in cells:
            if dec == 'accept':
                r[f].update(value=r[f]['original'] / 100 if isinstance(r[f]['original'], (int, float)) else num(r[f]['original']) / 100,
                            transformation='paise/kWh -> INR/kWh (÷100)', status='applied', proposal=pid)
            else:
                r[f]['pending'] = pid if dec is None else None
                r[f]['implausible'] = True


KIND = {'duplicate_rows': 'structural', 'missing_final_tariff': 'structural', 'missing_quoted_capacity_mw': 'structural', 'award_above_quoted': 'structural',
        'negative_values': 'structural', 'zero_quoted_capacity': 'structural', 'invalid_numeric': 'structural', 'orphan_auction_ids': 'structural', 'awards_exceed_capacity': 'structural',
        'winners_only': 'structural', 'incomplete_auction': 'structural', 'non_inr_currency': 'structural', 'mixed_date_formats': 'info',
        'missing_ceiling_tariff': 'info', 'undersubscribed': 'info', 'no_rule_information': 'info', 'non_standard_capacity_unit': 'structural'}
CURRENCY_OK = re.compile(r'inr|rs\.?|₹|rupee', re.I)
FOREIGN = re.compile(r'\$|usd|eur|€|gbp|£|cents?\b', re.I)


def _units_from_headers(tables, auctions, bids, proposals, issues, decisions):
    """Header units decide currency / capacity units; nothing ambiguous is converted silently."""
    for t in tables:
        for f, mm in t['mapping'].items():
            unit = mm.get('unit') or ''
            recs = list(auctions.values()) if t['level'] == 'auction' else bids
            recs = [r for r in recs if r['_ref']['sheet'] == t['sheet'] and f in r]
            if f in TARIFF_FIELDS and re.search(r'mwh', unit, re.I) and not FOREIGN.search(unit):
                pid = f'mwh_column:{t["sheet"]}:{f}'
                dec = _decided(decisions, pid)
                proposals.append({'id': pid, 'type': 'unit_conversion', 'material': True, 'status': {'accept': 'accepted', 'reject': 'rejected'}.get(dec, 'proposed'),
                                  'auction_id': None, 'transformation': 'INR/MWh -> INR/kWh (÷1000)',
                                  'description': f'Column "{mm["header"]}" is per MWh. Proposed: divide by 1000 to obtain INR/kWh.'})
                for r in recs:
                    if r[f].get('value') is None: continue
                    if dec == 'accept': r[f].update(value=r[f]['value'] / 1000, transformation='INR/MWh -> INR/kWh (÷1000)', status='applied', proposal=pid)
                    elif dec is None: r[f]['pending'] = pid; r[f]['implausible'] = True
                continue
            if f in TARIFF_FIELDS:
                if FOREIGN.search(unit):
                    issues.append({'id': f'non_inr_currency:{t["sheet"]}:{f}', 'check': 'non_inr_currency', 'severity': 'high', 'kind': 'structural', 'field': f,
                                   'message': f'Column "{mm["header"]}" is in {unit}: not INR/kWh. No exchange-rate conversion is applied; these auctions are not comparable.',
                                   'auctions': sorted({str(r['auction_id']['original']) for r in recs if r.get('auction_id')}), 'rows': []})
                    for r in recs: r[f]['foreign_currency'] = unit
                elif not CURRENCY_OK.search(unit) and not re.search(r'paise|paisa', unit, re.I):
                    pid = f'assume_inr:{t["sheet"]}:{f}'
                    dec = _decided(decisions, pid)
                    vals = [r[f]['value'] for r in recs if r[f].get('value') is not None]
                    proposals.append({'id': pid, 'type': 'currency_assumption', 'material': True, 'status': {'accept': 'accepted', 'reject': 'rejected'}.get(dec, 'proposed'),
                                      'description': f'Column "{mm["header"]}" states no currency or unit' + (f' (values {min(vals):g}–{max(vals):g})' if vals else '') +
                                                     '. Proposed: treat as INR/kWh.', 'field': f, 'sheet': t['sheet']})
                    for r in recs:
                        if dec == 'reject': r[f]['foreign_currency'] = 'unknown currency (assumption rejected)'
                        elif dec != 'accept': r[f]['pending'] = pid
                elif re.search(r'paise|paisa', unit, re.I):
                    pid = f'paise_column:{t["sheet"]}:{f}'
                    dec = _decided(decisions, pid)
                    proposals.append({'id': pid, 'type': 'unit_conversion', 'material': True, 'status': {'accept': 'accepted', 'reject': 'rejected'}.get(dec, 'proposed'),
                                      'auction_id': None, 'transformation': 'paise/kWh -> INR/kWh (÷100)', 'description': f'Column "{mm["header"]}" is in paise/kWh. Proposed: divide by 100.'})
                    for r in recs:
                        if dec == 'accept' and r[f].get('value') is not None: r[f].update(value=r[f]['value'] / 100, transformation='paise/kWh -> INR/kWh (÷100)', status='applied', proposal=pid)
                        elif dec is None: r[f]['pending'] = pid
            if f in CAP_FIELDS and re.fullmatch(r'\s*(kw|kwac|gw)\s*', unit, re.I):
                factor = 1 / 1000 if unit.strip().lower().startswith('k') else 1000
                pid = f'capacity_unit:{t["sheet"]}:{f}'
                dec = _decided(decisions, pid)
                proposals.append({'id': pid, 'type': 'unit_conversion', 'material': True, 'status': {'accept': 'accepted', 'reject': 'rejected'}.get(dec, 'proposed'),
                                  'auction_id': None, 'transformation': f'{unit.strip()} -> MW (×{factor:g})', 'description': f'Column "{mm["header"]}" is in {unit.strip()}. Proposed: convert to MW (×{factor:g}).'})
                for r in recs:
                    if dec == 'accept' and r[f].get('value') is not None: r[f].update(value=r[f]['value'] * factor, transformation=f'{unit.strip()} -> MW', status='applied', proposal=pid)
                    elif dec is None: r[f]['pending'] = pid


def _row_key(r):
    return tuple((k, str(v.get('original'))) for k, v in sorted(r.items()) if not k.startswith('_') and isinstance(v, dict))


def _duplicates(bids, proposals, decisions):
    seen = {}
    dups = []
    for b in bids:
        k = _row_key(b)
        if k in seen: dups.append((seen[k], b))
        else: seen[k] = b
    for first, dup in dups:
        pid = f'drop_duplicate:{dup["_ref"]["sheet"]}:{dup["_ref"]["row_index"]}'
        dec = _decided(decisions, pid)
        proposals.append({'id': pid, 'type': 'duplicate_removal', 'material': True, 'status': {'accept': 'accepted', 'reject': 'rejected'}.get(dec, 'proposed'),
                          'description': f'Row {dup["_ref"]["row_index"]} of {dup["_ref"]["sheet"]} repeats row {first["_ref"]["row_index"]} exactly '
                                         f'({dup.get("auction_id", {}).get("original")}, {dup.get("bidder", {}).get("original")}). Proposed: count it once.',
                          'rows': [first['_ref'], dup['_ref']]})
        if dec == 'accept': dup['_dropped'] = pid
        elif dec is None: dup['_pending_duplicate'] = pid


def _names(bids, proposals, decisions):
    keys = defaultdict(set)
    for b in bids:
        n = (b.get('bidder') or {}).get('original')
        if n: keys[name_key(n)].add(str(n))
    for b in bids:
        n = (b.get('bidder') or {}).get('original')
        if n:
            k = name_key(n); b['bidder']['display'] = sorted(keys[k], key=len)[0] if keys[k] else n; b['bidder']['key'] = k
    exact = {k: sorted(v) for k, v in keys.items() if len(v) > 1}
    fam = defaultdict(set)
    for k in keys: fam[name_family(k)].add(k)
    for k, variants in sorted(exact.items()):
        proposals.append({'id': f'name_variants:{k}', 'type': 'name_normalisation', 'material': False, 'status': 'applied_for_display',
                          'description': f'{len(variants)} spellings of the same name: ' + ' / '.join(variants) + ' (display only; bids are not merged).',
                          'variants': variants})
    for f, ks in sorted(fam.items()):
        if len(ks) > 1:
            pid = f'merge_group:{f}'
            dec = _decided(decisions, pid)
            proposals.append({'id': pid, 'type': 'bidder_group_merge', 'material': True, 'status': {'accept': 'accepted', 'reject': 'rejected'}.get(dec, 'proposed'),
                              'description': f'Possibly one corporate group: ' + ' / '.join(sorted(ks)) + '. Merging affects competitor analysis only.',
                              'variants': sorted(ks), 'affects': ['competitor_analysis']})
            if dec == 'accept':
                for b in bids:
                    if (b.get('bidder') or {}).get('key') in ks: b['bidder']['group'] = f


def _quality(auctions, bids, issues, tables):
    live = [b for b in bids if not b.get('_dropped')]
    by_a = defaultdict(list)
    for b in live: by_a[str(b.get('auction_id', {}).get('original'))].append(b)
    q = []
    def add(check, sev, msg, rows=None, **kw):
        q.append({'id': f'{check}:{len(q)}', 'check': check, 'severity': sev, 'message': msg, 'rows': (rows or [])[:50], **kw})
    dups = [b for b in bids if b.get('_dropped') or b.get('_pending_duplicate')]
    if dups: add('duplicate_rows', 'high', f'{len(dups)} exact duplicate bid row(s).', [b['_ref'] for b in dups], count=len(dups))
    for f in ('ceiling_tariff', 'l1_tariff', 'capacity_offered_mw', 'auction_date'):
        miss = [a for a in auctions.values() if f in a and a[f].get('value') in (None, '')]
        if miss: add(f'missing_{f}', 'low' if f == 'ceiling_tariff' else 'medium', f'{len(miss)} of {len(auctions)} auctions have no {f.replace("_", " ")} (left unknown, never imputed).',
                     [a['_ref'] | {'auction_id': a['auction_id']['original']} for a in miss], count=len(miss))
    for f in ('final_tariff', 'quoted_capacity_mw'):
        miss = [b for b in live if f in b and b[f].get('value') is None]
        if miss: add(f'missing_{f}', 'high', f'{len(miss)} bid(s) have no {f.replace("_", " ")}.', [b['_ref'] for b in miss], count=len(miss))
    above, in_auctions = [], set()
    for aid, bs in by_a.items():
        a = auctions.get(aid)
        c = (a or {}).get('ceiling_tariff', {}).get('value')
        if c is None or (a or {}).get('ceiling_tariff', {}).get('implausible'): continue
        for b in bs:
            ft = (b.get('first_round_tariff') or b.get('final_tariff') or {}).get('value')
            if ft is not None and not (b.get('first_round_tariff') or {}).get('implausible') and ft > c + 1e-9: above.append(b); in_auctions.add(aid)
    if above: add('bid_above_ceiling', 'medium', f'{len(above)} bid(s) in {len(in_auctions)} auction(s) exceed that auction\'s stated ceiling: either the ceiling or the bids are wrong (not resolved automatically).',
                  [b['_ref'] | {'auction_id': (b.get('auction_id') or {}).get('original')} for b in above], count=len(above), auctions=sorted(in_auctions))
    nonstd = [a for a in auctions.values() if a.get('capacity_unit', {}).get('original') and not re.fullmatch(r'\s*MW\s*(\(?ac\)?)?\s*', str(a['capacity_unit']['original']), re.I)]
    if nonstd: add('non_standard_capacity_unit', 'medium', f'{len(nonstd)} auction(s) state capacity in a non-standard unit (' +
                   ', '.join(sorted({str(a["capacity_unit"]["original"]) for a in nonstd})) + '): not comparable with plain MW.',
                   [a['_ref'] | {'auction_id': a['auction_id']['original']} for a in nonstd], count=len(nonstd), auctions=[a['auction_id']['original'] for a in nonstd])
    under = []
    for aid, a in auctions.items():
        off = a.get('capacity_offered_mw', {}).get('value'); tb = a.get('total_bid_mw', {}).get('value')
        if tb is None and by_a.get(aid): tb = sum((b.get('quoted_capacity_mw') or {}).get('value') or 0 for b in by_a[aid])
        if off and tb is not None and tb < off - 1e-9: under.append(a)
    if under: add('undersubscribed', 'info', f'{len(under)} auction(s) received less capacity than offered: every bid could win, so they say little about competitiveness.',
                  [a['_ref'] | {'auction_id': a['auction_id']['original']} for a in under], count=len(under), auctions=[a['auction_id']['original'] for a in under])
    # reconciliation between auction-level and bid-level tables
    recon = []
    for aid, a in auctions.items():
        bs = by_a.get(aid, [])
        if not bs: continue
        checks = {'bidder_count': len(bs), 'total_bid_mw': sum((b.get('quoted_capacity_mw') or {}).get('value') or 0 for b in bs),
                  'capacity_awarded_mw': sum((b.get('capacity_awarded_mw') or {}).get('value') or 0 for b in bs),
                  'l1_tariff': min(((b.get('final_tariff') or {}).get('value') for b in bs if (b.get('final_tariff') or {}).get('value') is not None), default=None)}
        for f, v in checks.items():
            av = a.get(f, {}).get('value')
            if av is None or v is None: continue
            if abs(av - v) > 1e-6 * max(1, abs(av)): recon.append({'auction_id': aid, 'field': f, 'auction_table': av, 'from_bids': v})
    if recon: add('reconciliation_mismatch', 'medium', f'{len(recon)} auction-level value(s) do not match the bid rows.', [], mismatches=recon[:50], count=len(recon))
    orphans = sorted({aid for aid in by_a if aid not in auctions}) if auctions else []
    if orphans: add('orphan_auction_ids', 'medium', f'{len(orphans)} auction id(s) in the bids have no auction row.', [], auctions=orphans)
    over = [b for b in live if (b.get('capacity_awarded_mw') or {}).get('value') and (b.get('quoted_capacity_mw') or {}).get('value') is not None
            and b['capacity_awarded_mw']['value'] > b['quoted_capacity_mw']['value'] + 1e-9]
    if over: add('award_above_quoted', 'high', f'{len(over)} bid(s) were awarded more than they quoted.', [b['_ref'] for b in over], count=len(over))
    rise = [b for b in live if (b.get('final_tariff') or {}).get('value') is not None and (b.get('first_round_tariff') or {}).get('value') is not None
            and not b['final_tariff'].get('implausible') and b['final_tariff']['value'] > b['first_round_tariff']['value'] + 1e-9]
    if rise: add('final_above_first_round', 'medium', f'{len(rise)} bid(s) have a final tariff above their first-round tariff (not possible in a reverse auction).',
                 [b['_ref'] for b in rise], count=len(rise))
    neg = [b for b in live for f in ('final_tariff', 'quoted_capacity_mw') if (b.get(f) or {}).get('value') is not None and b[f]['value'] < 0]
    if neg: add('negative_values', 'high', f'{len(neg)} negative value(s).', [b['_ref'] for b in neg], count=len(neg))
    zero = [b for b in live if (b.get('quoted_capacity_mw') or {}).get('value') == 0]
    if zero: add('zero_quoted_capacity', 'high', f'{len(zero)} bid(s) quote zero capacity (not a valid bid).', [b['_ref'] for b in zero], count=len(zero))
    flag_mismatch = [b for b in live if (b.get('successful') or {}).get('value') is not None and (b.get('capacity_awarded_mw') or {}).get('value') is not None
                     and bool(b['successful']['value']) != (b['capacity_awarded_mw']['value'] > 0)]
    if flag_mismatch: add('success_flag_mismatch', 'medium', f'{len(flag_mismatch)} bid(s) have a success flag that disagrees with the awarded capacity.',
                          [b['_ref'] for b in flag_mismatch], count=len(flag_mismatch))
    implaus = [b for b in live for f in ('final_tariff', 'first_round_tariff') if (b.get(f) or {}).get('implausible')]
    if implaus: add('implausible_tariff_unconfirmed', 'high', f'{len(implaus)} tariff value(s) are implausible in INR/kWh until the proposed unit conversion is decided; '
                    'their auctions are excluded from comparables meanwhile.', [b['_ref'] for b in implaus][:20], count=len(implaus))
    # invalid numerics (text where a number is expected)
    inval = [b for b in live for f in ('final_tariff', 'first_round_tariff', 'quoted_capacity_mw', 'capacity_awarded_mw')
             if (b.get(f) or {}).get('original') not in (None, '') and (b.get(f) or {}).get('value') is None]
    if inval: add('invalid_numeric', 'high', f'{len(inval)} value(s) in numeric columns are not numbers.', [b['_ref'] | {'original': next((b[f]['original'] for f in ('final_tariff', 'first_round_tariff', 'quoted_capacity_mw', 'capacity_awarded_mw') if (b.get(f) or {}).get('original') not in (None, '') and b[f].get('value') is None), None)} for b in inval], count=len(inval))
    # potential duplicates / several bids by one bidder in one auction
    seen = defaultdict(list)
    for b in live:
        k = (str((b.get('auction_id') or {}).get('original')), (b.get('bidder') or {}).get('key'))
        if k[1]: seen[k].append(b)
    multi = [v for k, v in seen.items() if len(v) > 1 and not all(_row_key(x) == _row_key(v[0]) for x in v)]
    if multi: add('possible_duplicate', 'medium', f'{len(multi)} bidder(s) appear more than once in the same auction with different values (possible duplicate or several bids by one group).',
                  [x['_ref'] | {'auction_id': (x.get('auction_id') or {}).get('original')} for v in multi for x in v], count=len(multi))
    # awards above tender capacity
    over_cap = []
    for aid, a in auctions.items():
        off = (a.get('capacity_offered_mw') or {}).get('value')
        aw = sum((b.get('capacity_awarded_mw') or {}).get('value') or 0 for b in by_a.get(aid, []))
        if off and aw > off + 1e-6: over_cap.append({'auction_id': aid, 'offered': off, 'awarded': aw})
    if over_cap: add('awards_exceed_capacity', 'high', f'{len(over_cap)} auction(s) awarded more capacity than offered.', [], details=over_cap, count=len(over_cap),
                     auctions=[x['auction_id'] for x in over_cap])
    # winners-only / incomplete bid stacks
    has_loser = any(((b.get('capacity_awarded_mw') or {}).get('value') == 0) or ((b.get('successful') or {}).get('value') is False) for b in live)
    has_award_info = any('capacity_awarded_mw' in b or 'successful' in b for b in live)
    if live and has_award_info and not has_loser:
        add('winners_only', 'high', 'Every bid row is a winning bid: losing bids are not in the data, so competition cannot be replayed (losers are never inferred).', [],
            auctions=sorted(by_a), count=len(by_a))
    inc = []
    for aid, a in auctions.items():
        nb = (a.get('bidder_count') or {}).get('value')
        if nb and by_a.get(aid) and len(by_a[aid]) < nb: inc.append({'auction_id': aid, 'bidders': nb, 'bid_rows': len(by_a[aid])})
    if inc: add('incomplete_auction', 'high', f'{len(inc)} auction(s) list more bidders than there are bid rows: their bid stacks are incomplete.', [],
                details=inc, auctions=[x['auction_id'] for x in inc], count=len(inc))
    # unusual values (suspected, never removed): robust z-score of final tariffs
    vals = [(b, b['final_tariff']['value']) for b in live if (b.get('final_tariff') or {}).get('value') is not None and not b['final_tariff'].get('implausible')]
    if len(vals) >= 10:
        med = statistics.median(v for _, v in vals); mad = statistics.median(abs(v - med) for _, v in vals) or 1e-9
        odd = [b for b, v in vals if abs(v - med) / (1.4826 * mad) > 6]
        if odd: add('unusual_value', 'low', f'{len(odd)} final tariff(s) are far from the rest of the data (robust z > 6). Kept as recorded; review them.',
                    [b['_ref'] | {'auction_id': (b.get('auction_id') or {}).get('original'), 'original': b['final_tariff']['original']} for b in odd], count=len(odd))
    rule_cols = [f for t in tables for f in t['mapping'] if f in ('ceiling_tariff',)]
    add('no_rule_information', 'info', 'The dataset does not record the auction rules used (eligible capacity, price band, tie-breaks). '
        'Historical rules are not assumed to match the current tender.' + (' Ceiling tariffs are recorded where available.' if rule_cols else ''), [])
    return q + issues
