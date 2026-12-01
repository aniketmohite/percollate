"""Reading order for PDF pages from word positions (no fixed layout assumptions).

A page is a sequence of rows. A candidate column gutter is a vertical band (>= 10 pt wide) in the middle of the page that no word
of a row crosses. Consecutive rows that do not cross the gutter form a two-column region, read left column then right column;
rows that cross it (full-width headings, page headers/footers, full-width tables, single-column paragraphs) stay in place. Regions
whose two sides are short aligned cells are tables and keep row order. Small-font lines at the bottom are footnotes.
If split and crossing rows alternate too often to establish a reading order, the page is marked `uncertain`: its text is kept,
but requirements taken from it need confirmation (never silently trusted).
"""
import re
import statistics


def _norm(s: str) -> str:
    s = s.replace('“', '"').replace('”', '"').replace('‘', "'").replace('’', "'").replace('–', '-').replace('—', '-')
    s = s.replace('\xa0', ' ').replace('­', '')
    return re.sub(r'\s+', ' ', s).strip()


def rows_of(words, tol: float = 3.0) -> list[list[dict]]:
    rows: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (round(w['top'], 1), w['x0'])):
        if rows and abs(rows[-1][0]['top'] - w['top']) <= tol: rows[-1].append(w)
        else: rows.append([w])
    for r in rows: r.sort(key=lambda w: w['x0'])
    return rows


VALUE_TOKEN = re.compile(r'(?:INR|Rs\.?|₹)\s*\d|\d[\d,.]*\s*(?:MW|%|months?|years?|days?|lakh|crore|/kWh|/MW)\b', re.I)


def _line(ws, col, width=None):
    out = {'text': _norm(' '.join(w['text'] for w in ws)), 'top': ws[0]['top'], 'x0': ws[0]['x0'], 'x1': max(w['x1'] for w in ws),
           'size': max((w.get('size') or 0) for w in ws), 'col': col}
    if 'conf' in ws[0]:                                  # OCR words carry recognition confidence
        cs = [w['conf'] for w in ws]; out.update(ocr=True, conf=round(sum(cs) / len(cs), 1), min_conf=round(min(cs), 1))
    if width and col in ('F', 'T') and len(ws) > 1:
        # a merged row whose two halves (split at a wide gap in the middle of the page) both carry values: order uncertain
        gaps = [(ws[i + 1]['x0'] - ws[i]['x1'], i) for i in range(len(ws) - 1)
                if 0.3 * width <= (ws[i]['x1'] + ws[i + 1]['x0']) / 2 <= 0.7 * width and ws[i + 1]['x0'] - ws[i]['x1'] >= 10]
        if gaps:
            _, i = max(gaps)
            left = ' '.join(w['text'] for w in ws[:i + 1]); right = ' '.join(w['text'] for w in ws[i + 1:])
            if VALUE_TOKEN.search(left) and VALUE_TOKEN.search(right): out['uncertain_order'] = True
    return out


def _classify(row, x, half=5.0):
    if any(w['x0'] < x + half and w['x1'] > x - half for w in row): return 'cross'
    l = any(w['x1'] <= x for w in row); r = any(w['x0'] >= x for w in row)
    return 'both' if l and r else 'left' if l else 'right'


def _runs(kinds, tops=None, max_gap=None):
    """Maximal runs of non-crossing rows, also broken at large vertical gaps: [(start, end_exclusive, n_both)]."""
    out, i = [], 0
    while i < len(kinds):
        if kinds[i] == 'cross': i += 1; continue
        j = i + 1
        while j < len(kinds) and kinds[j] != 'cross' and not (max_gap and tops and tops[j] - tops[j - 1] > max_gap): j += 1
        out.append((i, j, sum(1 for k in kinds[i:j] if k == 'both'))); i = j
    return out


def analyse(words, width: float, height: float) -> tuple[list[dict], dict]:
    rows = rows_of(words)
    info = {'columns': 1, 'gutter': None, 'uncertain': False, 'regions': [], 'reason': None}
    if not rows: return [], info
    best = None
    tops = [r[0]['top'] for r in rows]
    gaps = sorted(b - a for a, b in zip(tops, tops[1:]) if b > a)
    max_gap = 1.8 * gaps[len(gaps) // 2] if gaps else None
    if len(words) >= 30:
        for x in range(int(width * 0.3), int(width * 0.7), 2):
            kinds = [_classify(r, x) for r in rows]
            runs = _runs(kinds, tops, max_gap)
            score = sum(e_ - s_ for s_, e_, b in runs if e_ - s_ >= 3 and b >= 2)
            short = sum(1 for s_, e_, b in runs if e_ - s_ < 3 and b >= 1)
            if score and (best is None or score > best[1] or (score == best[1] and abs(x - width / 2) < abs(best[0] - width / 2))):
                best = (x, score, kinds, runs, short)
    if best is None or best[1] < 4:
        lines = [_line(r, 'F', width) for r in rows]
        if sum(1 for l in lines if l.get('uncertain_order')) >= 2:
            info.update(uncertain=True, reason='rows combine separate value-bearing blocks side by side: the reading order cannot be established reliably')
        return lines, info
    x, score, kinds, runs, short = best
    valid = [(s, e) for s, e, b in runs if e - s >= 3 and b >= 2]
    lines, regions = [], []
    i = 0
    for s, e in valid + [(len(rows), len(rows))]:
        for k in range(i, s): lines.append(_line(rows[k], 'F', width))                     # full-width rows before this region
        if s == e: break
        reg = rows[s:e]
        lefts = [[w for w in r if w['x1'] <= x] for r in reg]; rights = [[w for w in r if w['x0'] >= x] for r in reg]
        lx0 = min(w['x0'] for ws in lefts for w in ws) if any(lefts) else 0
        rx1 = max(w['x1'] for ws in rights for w in ws) if any(rights) else width
        def prose_share(seglist, x0, x1):
            segs = [ws for ws in seglist if ws]
            if not segs: return 0.0
            ok = sum(1 for ws in segs if len(ws) >= 4 and (max(w['x1'] for w in ws) - min(w['x0'] for w in ws)) / max(1, x1 - x0) >= 0.55)
            return ok / len(segs)
        pl = prose_share(lefts, lx0, x); pr = prose_share(rights, x, rx1)
        prose = pl >= 0.6 and pr >= 0.6
        tableish = not prose
        if prose:
            for ws in lefts:
                if ws: lines.append(_line(ws, 'L'))
            for ws in rights:
                if ws: lines.append(_line(ws, 'R'))
            regions.append({'rows': [s, e], 'kind': 'two_column', 'prose_share': [round(pl, 2), round(pr, 2)]})
        else:
            for r in reg: lines.append(_line(r, 'T', width))
            regions.append({'rows': [s, e], 'kind': 'table', 'prose_share': [round(pl, 2), round(pr, 2)]})
        i = e
    two = any(r['kind'] == 'two_column' for r in regions)
    info.update(columns=2 if two else 1, gutter=x if two else None, regions=regions)
    risky = sum(1 for l in lines if l.get('uncertain_order'))
    if risky >= 2:
        info.update(uncertain=True, reason=f'{risky} row(s) combine separate value-bearing blocks side by side: the reading order cannot be established reliably')
    # footnotes: small font near the bottom of the page
    sizes = [l['size'] for l in lines if l['size']]
    med = statistics.median(sizes) if sizes else 0
    for l in lines:
        if med and l['size'] and l['size'] < 0.85 * med and l['top'] > 0.72 * height: l['footnote'] = True
    return [l for l in lines if l['text']], info
