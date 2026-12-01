"""Generic, deterministic model-health detectors. Nothing here knows any sample workbook.

Every finding: stable id (uuid5 of source+detector+location), detector category, severity, cell references, evidence,
issue_class (confirmed_defect = provable from structure; suspected_issue = needs business judgement), impact, suggestion,
and the operations it blocks. Detectors report evidence; they never modify the workbook.
"""
import re, uuid
from collections import Counter, defaultdict

from openpyxl.formula.translate import Translator

from app.contracts.models import ErrorCode, IssueClass, Severity, SourceReference, ValidationIssue
from app.workbook.graph import Graph
from app.workbook.refs import divides_by_100, key, num2col, parse, parse_key, to_relative
from app.workbook.xmlread import is_error

NS = uuid.UUID('6f1c1b8e-0b4e-4f5e-9a51-3c6c8d2a7b10')
AGG = {'SUM', 'AVERAGE', 'MIN', 'MAX', 'IRR', 'NPV', 'XIRR', 'XNPV', 'MIRR', 'COUNT', 'SUMPRODUCT', 'PRODUCT', 'AVERAGEA', 'MEDIAN'}
INPUT_FONT, INPUT_FILL = {'0000FF'}, {'FFFF00', 'FFF2CC', 'FFFFCC'}
STOP = {'the', 'of', 'and', 'a', 'per', 'in', 'for', 'to', 'yr', 'year', 'p', 'a', 'pa'}
PCT_WORDS = re.compile(r'%|percent|\bpct\b', re.I)


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class Ctx:
    def __init__(self, structure: dict, graph: Graph, source_id: str):
        self.s, self.g, self.src = structure, graph, uuid.UUID(source_id)
        self.counts, self.overflow = {}, {}                 # findings per kind (MAX_FINDINGS_PER_KIND)
        self.cells = structure['cells']
        self.state = {sh['name']: sh['state'] for sh in structure['sheets']}
        self.grid = defaultdict(dict)                      # sheet -> (r, c) -> rec
        for k, rec in self.cells.items():
            sh, r, c = parse_key(k); self.grid[sh][(r, c)] = rec
        self.out: list[ValidationIssue] = []

    def text(self, sheet, r, c):
        rec = self.grid[sheet].get((r, c))
        v = rec.get('v') if rec else None
        return v.strip() if isinstance(v, str) and v.strip() and not re.fullmatch(r'[\d.,%\-\s]+', v) else None

    def label(self, sheet, r, c):
        """Leftmost text in the same row block (row labels), else a column header just above (horizontal input tables)."""
        found = None
        for cc in range(c - 1, max(0, c - 7), -1):
            t = self.text(sheet, r, cc)
            if t: found = t
            elif (r, cc) in self.grid[sheet] and _num(self.grid[sheet][(r, cc)].get('v')): break
        if found: return found
        for rr in (r - 1, r - 2):
            t = self.text(sheet, rr, c)
            if t: return t
        return None

    def unit(self, sheet, r, c):
        for cc in (c + 1, c + 2):
            t = self.text(sheet, r, cc)
            if t and len(t) <= 30: return t
        t = self.text(sheet, r + 1, c)                       # horizontal tables: a units row below the values
        if t and len(t) <= 30 and (r + 2, c) not in self.grid[sheet]: return t
        return None

    def value(self, k):
        rec = self.cells.get(k, {})
        return rec.get('v') if 'v' in rec else rec.get('c')

    def add(self, detector, sev, cls, desc, cells, evidence=None, impact=None, suggestion=None, blocks=(), code=None, sub=''):
        n = self.counts.get(detector, 0); self.counts[detector] = n + 1
        if n >= MAX_FINDINGS_PER_KIND:                  # bounded memory and artefact size; the total is reported (see scan)
            self.overflow.setdefault(detector, [sev, cls, 0])[2] += 1
            return
        iid = uuid.uuid5(NS, f'{self.src}|{detector}|{sub}|{",".join(cells)}')
        refs = []
        for k in cells[:20]:
            sh, r, c = parse_key(k)
            ex = self.cells.get(k, {}).get('f') or self.cells.get(k, {}).get('v')
            refs.append(SourceReference(source_id=self.src, ref_type='cell', sheet=sh, cell=f'{num2col(c)}{r}',
                                        excerpt=str(ex)[:300] if ex is not None else None, extractor=f'health:{detector}@1'))
        self.out.append(ValidationIssue(id=iid, severity=sev, category=f'model_health.{detector}', code=code, issue_class=cls,
                                        description=desc, references=refs, evidence=evidence or {}, impact=impact,
                                        suggested_resolution=suggestion, blocks=list(blocks)))


# ---------------------------------------------------------------- D: formula errors (saved / structural)
def detect_errors(x: Ctx):
    for k, f in x.g.issues['error_literal']:
        x.add('formula_errors', Severity.high, IssueClass.confirmed_defect, 'Formula contains a broken reference (#REF!).', [k],
              {'formula': f}, 'Any result depending on this cell is invalid.', 'Restore the intended reference.', ['scenario'], ErrorCode.CALC_ERROR_VALUE, 'ref')
    saved = {k for k, rec in x.cells.items() if rec.get('ce')}
    for k in sorted(saved):
        roots = [p for p in x.g.prec.get(k, ()) if p in saved]
        code = str(x.cells[k].get('c'))
        if roots:
            continue                                             # propagated: reported via its root
        downstream = len([d for d in _reach(x.g.dep, k) if d in saved])
        x.add('formula_errors', Severity.high, IssueClass.confirmed_defect,
              f'Saved value is an error ({code}). This is the value stored in the file, not a fresh calculation.', [k],
              {'saved_error': code, 'propagates_to': downstream, 'provenance': 'saved'}, 'Dependent results inherit the error.',
              'Recalculate to confirm, then fix the root cell.', ['scenario'], ErrorCode.CALC_ERROR_VALUE, 'saved')
    for k, what in x.g.issues['unresolved'][:50]:
        x.add('formula_errors', Severity.medium, IssueClass.suspected_issue, f'Reference could not be resolved: {what}.', [k],
              {'unresolved': what}, 'The formula may evaluate to #NAME? or #REF!.', 'Check the name, table or sheet exists.', (), None, 'unresolved')


def errors_from_fresh(x: Ctx, fresh: dict):
    errs = {k for k, v in fresh.items() if is_error(v)}
    for k in sorted(errs):
        if any(p in errs for p in x.g.prec.get(k, ())): continue
        x.add('formula_errors', Severity.high, IssueClass.confirmed_defect,
              f'Recalculation produced an error ({fresh[k]}) — as reported by LibreOffice; codes may differ from Excel.', [k],
              {'fresh_error': str(fresh[k]), 'saved_value': x.cells.get(k, {}).get('c'), 'provenance': 'fresh',
               'propagates_to': len([d for d in _reach(x.g.dep, k) if d in errs])},
              'Dependent results are not computable.', 'Inspect the formula and its inputs.', ['scenario'], ErrorCode.CALC_ERROR_VALUE, 'fresh')


def _reach(edges, start, cap=100_000):
    seen, stack = set(), [start]
    while stack and len(seen) < cap:
        for m in edges.get(stack.pop(), ()):
            if m not in seen: seen.add(m); stack.append(m)
    return seen


# ---------------------------------------------------------------- A: disconnected assumptions
def _in_sequence(x: Ctx, sh, r, c):
    g = x.grid[sh]; v = g[(r, c)].get('v')
    if not _num(v) or float(v) != int(v): return False
    for dr, dc in ((0, 1), (1, 0)):
        run = [v]
        for sgn in (1, -1):
            k = 1
            while True:
                nv = g.get((r + sgn * dr * k, c + sgn * dc * k), {}).get('v')
                if _num(nv) and nv == v + sgn * k: run.append(nv); k += 1
                else: break
        if len(run) >= 3: return True
    return False


def detect_disconnected(x: Ctx):
    complete = x.g.coverage['status'] == 'complete'
    for k, rec in x.cells.items():
        v = rec.get('v')
        if not _num(v) or 'f' in rec: continue
        sh, r, c = parse_key(k)
        if x.state.get(sh) != 'visible' or x.g.dep.get(k): continue
        lab = x.label(sh, r, c)
        if not lab or _in_sequence(x, sh, r, c): continue
        styled = rec.get('fc') in INPUT_FONT or rec.get('fl') in INPUT_FILL
        unit = x.unit(sh, r, c)
        if not (styled or unit): continue                     # require some evidence that it is an assumption, not a note
        x.add('disconnected_assumption', Severity.medium if complete else Severity.low, IssueClass.suspected_issue,
              f'"{lab}" ({v}{" " + unit if unit else ""}) is not used by any formula, so changing it has no effect.', [k],
              {'label': lab, 'unit': unit, 'value': v, 'styled_as_input': styled,
               'structurally_disconnected': 'confirmed' if complete else 'unknown (dependency coverage partial)', 'comment': rec.get('cm')},
              'If the model is meant to use it, results omit this assumption.', 'Confirm whether it should feed the calculation.', (), None, 'unused')


# ---------------------------------------------------------------- B: inconsistent formula patterns
def _series_lines(x: Ctx):
    for sh, g in x.grid.items():
        rows, cols = defaultdict(list), defaultdict(list)
        for (r, c) in g: rows[r].append(c); cols[c].append(r)
        for r, cs in rows.items(): yield sh, [(r, c) for c in sorted(cs)], 'row'
        for c, rs in cols.items(): yield sh, [(r, c) for r in sorted(rs)], 'col'


def detect_patterns(x: Ctx):
    for sh, line, orient in _series_lines(x):
        g = x.grid[sh]
        pats = {(r, c): to_relative(g[(r, c)]['f'], r, c) for (r, c) in line if g[(r, c)].get('f')}
        if len(pats) < 4: continue
        dom, n = Counter(pats.values()).most_common(1)[0]
        if n < 4 or n < 0.6 * len(pats): continue
        dom_pos = [p for p, q in pats.items() if q == dom]
        idx = (lambda p: p[1]) if orient == 'row' else (lambda p: p[0])
        lo, hi = min(map(idx, dom_pos)), max(map(idx, dom_pos))
        anchor = dom_pos[0]; anchor_f = g[anchor]['f']
        for pos in range(lo + 1, hi):
            rc = (line[0][0], pos) if orient == 'row' else (pos, line[0][1])
            k = key(sh, *rc)
            exp = Translator(anchor_f, origin=key(sh, *anchor).split('!')[1]).translate_formula(k.split('!')[1])
            rec = g.get(rc)
            ev = {'series': f'{key(sh, *[(line[0][0], lo), (lo, line[0][1])][orient == "col"])}…{num2col(rc[1]) if orient == "row" else rc[0]}',
                  'pattern_cells': n, 'expected_formula': exp, 'orientation': orient}
            if rec is None:
                x.add('formula_pattern', Severity.medium, IssueClass.suspected_issue,
                      f'Missing formula inside a repeated calculation series ({n} cells share one pattern).', [k], ev,
                      'The period is blank where neighbours calculate a value.', f'Expected something like {exp}.', (), None, 'missing')
            elif 'f' not in rec and _num(rec.get('v')):
                ev['found_value'] = rec['v']
                x.add('formula_pattern', Severity.high, IssueClass.confirmed_defect,
                      f'Hardcoded value {rec["v"]} inside a repeated formula series ({n} cells share one pattern on both sides).', [k], ev,
                      'This period ignores changes to its inputs; scenarios will be wrong for it.',
                      f'Review; the series formula here would be {exp}. Not applied automatically.', (), None, 'hardcode')
            elif rec.get('f') and pats.get(rc) != dom:
                ev['found_formula'] = rec['f']
                x.add('formula_pattern', Severity.medium, IssueClass.suspected_issue,
                      'Formula differs from the surrounding series.', [k], ev,
                      'May be intentional (special period) or a broken reference.', f'Compare with {exp}.', (), None, 'differs')


# ---------------------------------------------------------------- C: suspicious calculation ranges
def detect_ranges(x: Ctx):
    for k, rec in x.cells.items():
        f = rec.get('f')
        if not f: continue
        p = parse(f)
        if not (p.functions & AGG): continue
        here, _, _ = parse_key(k)
        for ref in p.refs:
            if ref.kind != 'range': continue
            sh = ref.sheet or here; g = x.grid.get(sh, {})
            horiz = ref.r1 == ref.r2 and ref.c2 > ref.c1
            vert = ref.c1 == ref.c2 and ref.r2 > ref.r1
            if not (horiz or vert) or (ref.c2 - ref.c1 + ref.r2 - ref.r1) < 2: continue
            omitted = []
            nxt = (ref.r1, ref.c2 + 1) if horiz else (ref.r2 + 1, ref.c1)
            while nxt in g and len(omitted) < 1000:
                nrec = g[nxt]; nk = key(sh, *nxt)
                if nk == k or not (_num(nrec.get('v')) or nrec.get('f')): break
                if nrec.get('f') and parse(nrec['f']).functions & AGG and any(
                        rr.kind == 'range' and (rr.sheet or sh) == sh and (
                            (horiz and rr.r1 == rr.r2 == ref.r1 and rr.c2 >= ref.c2 and rr.c1 <= ref.c2) or
                            (vert and rr.c1 == rr.c2 == ref.c1 and rr.r2 >= ref.r2 and rr.r1 <= ref.r2))
                        for rr in parse(nrec['f']).refs):
                    break                                         # a total over the same series ending here: legitimate
                omitted.append(nk)
                nxt = (nxt[0], nxt[1] + 1) if horiz else (nxt[0] + 1, nxt[1])
            if omitted:
                sib = _sibling_extent(x, k, ref, horiz)
                x.add('calculation_range', Severity.medium, IssueClass.suspected_issue,
                      f'{"/".join(sorted(p.functions & AGG))} range {ref.text} stops before {len(omitted)} adjacent populated cell(s) '
                      f'({omitted[0].split("!")[1]}{"…" if len(omitted) > 1 else ""}).', [k] + omitted[:3],
                      {'formula': f, 'range': ref.text, 'omitted_cells': omitted[:20], 'comparable_formulas': sib},
                      'If unintended, the result excludes part of the data (e.g. a final period).',
                      'Confirm the intended range; business intent cannot be inferred structurally.', (), None, ref.text)


def _sibling_extent(x: Ctx, k, ref, horiz):
    out = []
    sh0, r0, c0 = parse_key(k)
    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nk = key(sh0, r0 + dr, c0 + dc); f = x.cells.get(nk, {}).get('f')
        if f:
            for rr in parse(f).refs:
                if rr.kind == 'range' and (rr.r1 == rr.r2) == horiz: out.append({'cell': nk, 'range': rr.text})
    return out[:4]


# ---------------------------------------------------------------- E: percentage conventions
def detect_percent(x: Ctx):
    fraction_inputs = [k for k, rec in x.cells.items() if 'v' in rec and _num(rec['v']) and rec.get('nk') == 'percent' and abs(rec['v']) <= 1]
    for k, rec in x.cells.items():
        v = rec.get('v')
        if not _num(v) or 'f' in rec: continue
        sh, r, c = parse_key(k)
        lab, unit, cm = x.label(sh, r, c) or '', x.unit(sh, r, c) or '', rec.get('cm') or ''
        text = f'{lab} {unit} {cm}'
        if rec.get('nk') == 'percent' and abs(v) > 1:
            x.add('units_percent', Severity.medium, IssueClass.suspected_issue, f'Percent-formatted value {v} displays as {v*100:g}%.', [k],
                  {'value': v, 'number_format': rec.get('nf'), 'label': lab}, 'May be a whole number entered into a % cell.',
                  'Confirm the intended rate.', (), ErrorCode.UNIT_AMBIGUOUS, 'pctfmt'); continue
        if rec.get('nk') != 'percent' and 1 < abs(v) <= 100 and PCT_WORDS.search(text):
            consumers = sorted(x.g.dep.get(k, ()))
            div100 = [d for d in consumers if divides_by_100(x.cells[d].get('f'), k, parse_key(d)[0])]
            sev = Severity.medium if div100 else Severity.high
            x.add('units_percent', sev, IssueClass.suspected_issue,
                  f'"{lab}" stores {v} as a whole-number percentage{" (consumers divide by 100)" if div100 else " but no consumer divides by 100"}.',
                  [k], {'value': v, 'label': lab, 'unit': unit, 'number_format': rec.get('nf'), 'consumers': consumers[:10],
                        'consumers_dividing_by_100': div100[:10], 'workbook_has_fraction_percent_inputs': len(fraction_inputs),
                        'comment': cm[:200] or None},
                  'Editing this as a fraction (e.g. 0.0925) would silently change results by 100x.' if div100
                  else 'If consumers treat it as a fraction the effect is 100x too large.',
                  'Keep the stored convention when entering scenario values; do not normalise silently.', (), ErrorCode.UNIT_AMBIGUOUS, 'whole')


# ---------------------------------------------------------------- F: hidden / competing assumptions
def _tokens(label: str) -> set[str]:
    label = re.sub(r'\(.*?\)', ' ', label.lower())
    return {t for t in re.findall(r'[a-z&]+', label) if t not in STOP and len(t) > 1}


def detect_competing(x: Ctx):
    hidden = [sh for sh, st in x.state.items() if st != 'visible']
    if not hidden: return
    visible = []
    for k, rec in x.cells.items():
        sh, r, c = parse_key(k)
        if x.state.get(sh) != 'visible': continue
        val = rec.get('v') if 'v' in rec else rec.get('c')
        if not _num(val): continue
        lab = x.label(sh, r, c)
        if lab: visible.append((k, lab, _tokens(lab), val, 'f' not in rec))
    for k, rec in x.cells.items():
        sh, r, c = parse_key(k)
        if sh not in hidden or not _num(rec.get('v')): continue
        lab = x.label(sh, r, c)
        if not lab: continue
        ht = _tokens(lab)
        if not ht: continue
        best = None
        for vk, vl, vt, vv, is_const in visible:
            if not vt: continue
            j = len(ht & vt) / len(ht | vt)
            if (j >= 0.5 or ht <= vt or vt <= ht) and abs(float(vv) - float(rec['v'])) > 1e-9 * max(1, abs(float(vv))):
                score = (is_const, j)                                    # prefer visible constant inputs over calculated rows
                if best is None or score > best[0]: best = (score, vk, vl, vv)
        if best:
            live = bool(x.g.dep.get(k))
            x.add('competing_assumption', Severity.high if live else Severity.low, IssueClass.suspected_issue,
                  f'Hidden sheet "{sh}" holds "{lab}" = {rec["v"]}, while visible "{best[2]}" = {best[3]}'
                  f'{"; the hidden value IS used by formulas" if live else "; the hidden value is not used"}.', [k, best[1]],
                  {'hidden_value': rec['v'], 'visible_value': best[3], 'label_similarity': round(best[0][1], 2), 'hidden_used_by_formulas': live},
                  'Risk that someone reads or links the wrong (possibly superseded) assumption.',
                  'Confirm which value is current; archive superseded inputs.', (), None, 'competing')


# ---------------------------------------------------------------- circular / external
def detect_structural(x: Ctx):
    iterate = x.s.get('calc_settings', {}).get('iterate')
    for comp in x.g.cycles()[:20]:
        if iterate:
            x.add('circular_reference', Severity.info, IssueClass.suspected_issue,
                  f'Iterative calculation loop across {len(comp)} cells (the workbook enables iterative calculation).', comp[:20],
                  {'cells': comp[:50], 'iterate': True}, 'Results depend on convergence settings.', 'Confirm convergence.', (), None, 'iter')
        else:
            x.add('circular_reference', Severity.high, IssueClass.confirmed_defect,
                  f'Circular reference across {len(comp)} cells and iterative calculation is off.', comp[:20], {'cells': comp[:50]},
                  'Affected outputs cannot be calculated.', 'Break the loop or enable iteration deliberately.', ['scenario'],
                  ErrorCode.CIRCULAR_REFERENCE, 'circ')
    ext = x.g.issues['external']
    if ext or x.s.get('external_links') or x.s.get('has_external_link_parts'):
        cells = sorted({k for k, _ in ext})[:20]
        x.add('external_reference', Severity.high, IssueClass.confirmed_defect,
              'The workbook refers to other files. Links are never followed; calculation is blocked for this workbook.', cells or [],
              {'formulas': [t for _, t in ext[:20]], 'external_links': x.s.get('external_links', [])[:10]},
              'Values from the other files are unknown.', 'Replace links with values, or upload a self-contained copy.',
              ['scenario', 'goal_seek', 'sensitivity', 'baseline'], ErrorCode.EXTERNAL_REFERENCE, 'ext')


MAX_FINDINGS_PER_KIND = 500      # Phase 6B: a large repetitive workbook produced ~300k findings (~1.5 GB, 11 s)


def scan(structure: dict, graph: Graph, source_id: str) -> list[dict]:
    x = Ctx(structure, graph, source_id)
    for d in (detect_errors, detect_structural, detect_disconnected, detect_patterns, detect_ranges, detect_percent, detect_competing):
        d(x)
    for det, (sev, cls, extra) in x.overflow.items():
        x.out.append(ValidationIssue(id=uuid.uuid5(NS, f'{x.src}|{det}|overflow'), severity=sev, category=f'model_health.{det}', code=None,
                                     issue_class=cls, description=f'{extra} more findings of this kind are not listed (at most '
                                     f'{MAX_FINDINGS_PER_KIND} are listed per kind). Review the listed ones; the same pattern probably repeats.',
                                     references=[SourceReference(source_id=x.src, ref_type='derived', extractor=f'health:{det}@1')],
                                     evidence={'not_listed': extra, 'listed': MAX_FINDINGS_PER_KIND}, impact=None,
                                     suggested_resolution='Fix the listed cases and re-run the analysis to see any remaining ones.', blocks=[]))
    order = {'critical': 0, 'high': 1, 'medium': 2, 'low': 3, 'info': 4}
    return sorted((i.model_dump(mode='json') for i in x.out), key=lambda i: (order[i['severity']], i['category']))
