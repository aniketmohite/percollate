"""Deterministic semantic discovery: candidate cells for each supported concept, scored from structural evidence.

Evidence used: row labels (leftmost text), column headers incl. multi-row/merged headers, unit cells, comments, defined
names, sheet names and visibility, constant/formula role, live dependents, expected functions (IRR/NPV/MIN...), number
formats, value plausibility (with whole-number-percent detection), and series shape. Nothing here uses workbook-specific
locations. Status rules: auto_resolved only with strong, unambiguous, checked evidence; otherwise needs_confirmation with
alternatives; not_found when no plausible candidate exists. Unfamiliar labelled inputs are preserved as custom concepts.
"""
import re
from collections import defaultdict

from app.semantic.catalog import BY_ID, CONCEPTS, GENERIC_IRR, detect_units
from app.workbook.graph import Graph
from app.workbook.health import Ctx
from app.workbook.refs import divides_by_100, key, num2col, parse, parse_key
from app.workbook.xmlread import is_error

AUTO_SCORE, MARGIN, MIN_CANDIDATE = 1.2, 0.3, 0.6
DRIVER_FN = {'INDEX', 'VLOOKUP', 'HLOOKUP', 'XLOOKUP', 'CHOOSE', 'MATCH'}
INPUT_SHEET = re.compile(r'input|assumption|driver|setup|parameter', re.I)
OUTPUT_SHEET = re.compile(r'return|summary|output|result|kpi|dashboard', re.I)


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


UNIT_WORD = re.compile(r'^\(?\s*(?:years?|yrs?|months?|days?|%|%\s*/\s*yr|x|times|kw\w*|mw\w*|gw\w*|mu|gwh|mwh|kwh|\$|usd|inr|rs\.?|₹|€|eur|¢|cents?|lakh|crore|paise)\b', re.I)


def _unit_like(t) -> bool:
    if not t: return False
    u = detect_units(t)
    return bool(u.get('unit') or u.get('currency') or u.get('scale')) or bool(UNIT_WORD.search(t.strip()))


def _unit_conflict(kind, units, unit_text) -> str | None:
    """A unit that contradicts the concept's kind (a duration labelled tariff, a cost labelled generation, a kW capacity...)."""
    u = units or {}; unit = u.get('unit'); cur = u.get('currency') or (re.search(r'\$|¢|\bcents?\b', unit_text or '') and 'currency')
    ut = unit_text or ''
    years = (unit == 'years' and not re.search(r'(?:/|\bper\s+|\bp\.?\s*a\b)\s*(?:years?|yrs?|annum)', ut, re.I)) or \
            bool(re.fullmatch(r'\(?\s*(?:years?|yrs?|months?)\s*\)?', ut.strip(), re.I))      # a duration, not a rate "per year"
    if kind == 'tariff' and (years or unit in ('%', 'MW', 'MWp', 'kW', 'GW', 'MU', 'GWh')): return unit or 'years'
    if kind in ('energy', 'power') and (cur or years or unit in ('%', 'per kWh', 'per MWh')): return cur or unit or 'years'
    if kind == 'years' and (cur or unit == '%'): return cur or unit
    if kind == 'percent' and (cur or years): return cur or 'years'
    if kind == 'ratio' and cur: return cur
    return None


class Discovery:
    def __init__(self, structure: dict, graph: Graph, issues: list[dict], fresh: dict | None = None, source_id: str = '00000000-0000-0000-0000-000000000000'):
        self.s, self.g, self.fresh = structure, graph, fresh or {}
        self.x = Ctx(structure, graph, source_id)
        self.state = {sh['name']: sh['state'] for sh in structure['sheets']}
        self.names_by_cell = defaultdict(list)
        for n in structure.get('defined_names', []):
            p = parse('=' + (n['refers_to'] or ''))
            for r in p.refs:
                if r.kind == 'cell' and r.sheet: self.names_by_cell[key(r.sheet, r.r1, r.c1)].append(n['name'])
        self.whole_pct = {f"{r['sheet']}!{r['cell']}" for i in issues if i['category'] == 'model_health.units_percent' and 'whole' in i['id'] or
                          (i['category'] == 'model_health.units_percent' and i['evidence'].get('consumers_dividing_by_100'))
                          for r in i['references'][:1]}
        self.merged = defaultdict(list)
        for sh in structure['sheets']:
            for m in sh['merged']:
                try:
                    a, b = m.split(':'); _, r1, c1 = parse_key(f"x!{a}"); _, r2, c2 = parse_key(f"x!{b}")
                    self.merged[sh['name']].append((r1, c1, r2, c2))
                except Exception: pass

    # ------------------------------------------------------------------ context for one cell
    def headers(self, sh, r, c):
        out = []
        for rr in range(r - 1, max(0, r - 4), -1):
            t = self.x.text(sh, rr, c)
            if t: out.append(t)
        for (r1, c1, r2, c2) in self.merged[sh]:                 # merged header spanning this column
            if c1 <= c <= c2 and r1 < r:
                t = self.x.text(sh, r1, c1)
                if t and t not in out: out.append(t)
        return out[:3]

    def _in_series(self, k):
        sh, r, c = parse_key(k)
        f = lambda rr, cc: bool((self.s['cells'].get(f'{sh}!{num2col(cc)}{rr}') or {}).get('f')) if cc >= 1 and rr >= 1 else False
        return sum(f(r, c + d) for d in (-2, -1, 1, 2)) >= 2 or sum(f(r + d, c) for d in (-2, -1, 1, 2)) >= 2

    def _cell_text(self, sh, r, c):
        if c < 1: return None
        rec = self.s['cells'].get(f'{sh}!{num2col(c)}{r}') or {}
        v = rec.get('v') if 'v' in rec else rec.get('c')
        return v.strip() if isinstance(v, str) and v.strip() and len(v.strip()) <= 30 else None

    def context(self, k):
        sh, r, c = parse_key(k)
        rec = self.s['cells'][k]
        label = self.x.label(sh, r, c) if any(self.x.text(sh, r, cc) for cc in range(max(1, c - 6), c)) else None
        unit = self.x.unit(sh, r, c) or ''
        # label | unit | value layouts: the unit sits between the label and the value (possibly a formula such as
        # =IF(..,"kW dc","kW ac")); a cell to the right that is not a unit (e.g. a "?" help marker) must not hide it (Phase 6A)
        left = self._cell_text(sh, r, c - 1)
        if left and left != label and _unit_like(left) and not _unit_like(unit): unit = left
        elif unit and not _unit_like(unit) and len(unit) <= 2: unit = ''
        hdr = self.headers(sh, r, c)
        names = self.names_by_cell.get(k, [])
        comment = rec.get('cm') or ''
        txt = ' '.join([label or '', unit, ' '.join(hdr), comment, rec.get('nf') or ''])
        return {'label': label, 'unit_text': unit, 'headers': hdr, 'names': names, 'comment': comment[:200], 'units': detect_units(txt)}

    # ------------------------------------------------------------------ candidate cells
    def labelled_cells(self):
        """Numeric constants and formula cells that carry some text context (row label, header, name or comment)."""
        out = []
        for k, rec in self.s['cells'].items():
            if 'v' in rec and not _num(rec['v']): continue
            if 'f' not in rec and 'v' not in rec: continue
            out.append(k)
        return out

    def series_rows(self):
        """Formula series (horizontal rows or vertical columns) with >= 3 formula cells:
        {(sheet, 'row'|'col', index): [positions]} - positions are columns for rows and rows for columns."""
        rows, cols = defaultdict(list), defaultdict(list)
        for k, rec in self.s['cells'].items():
            if rec.get('f'):
                sh, r, c = parse_key(k); rows[(sh, r)].append(c); cols[(sh, c)].append(r)
        out = {(sh, 'row', r): sorted(v) for (sh, r), v in rows.items() if len(v) >= 3}
        out.update({(sh, 'col', c): sorted(v) for (sh, c), v in cols.items() if len(v) >= 3})
        return out

    def value_of(self, k):
        rec = self.s['cells'].get(k, {})
        if 'v' in rec: return rec['v'], 'workbook_constant'
        if k in self.fresh and not is_error(self.fresh[k]): return self.fresh[k], 'fresh_recalculation'
        return rec.get('c'), 'saved_value'

    def classify(self, k):
        rec = self.s['cells'][k]
        if 'f' not in rec: return 'input' if self.g.dep.get(k) else 'unused_constant'
        return 'output' if not self.g.dep.get(k) else 'intermediate'

    def normalise(self, k, concept, value):
        if concept.kind != 'percent' or not _num(value): return {'value': value, 'transformation': None, 'status': 'not_needed'}
        rec = self.s['cells'][k]
        div100 = any(divides_by_100(self.s['cells'].get(d, {}).get('f'), k, parse_key(d)[0]) for d in self.g.dep.get(k, ()))
        if div100 and rec.get('nk') != 'percent' and abs(value) <= 100:
            return {'value': value / 100, 'transformation': 'percent-points->fraction (/100); consumers divide by 100', 'status': 'applied',
                    'representation': 'percent_points'}
        if rec.get('nk') == 'percent' or abs(value) <= 1:
            return {'value': value, 'transformation': None, 'status': 'not_needed', 'representation': 'fraction'}
        if 1 < abs(value) <= 100:
            if div100:
                return {'value': value / 100, 'transformation': 'percent-points->fraction (/100); consumers divide by 100', 'status': 'applied',
                        'representation': 'percent_points'}
            return {'value': None, 'transformation': 'ambiguous: stored as a whole number but no consumer divides by 100', 'status': 'proposed',
                    'representation': 'ambiguous', 'candidate_value': value / 100}
        return {'value': value, 'transformation': None, 'status': 'not_needed', 'representation': 'unknown'}

    # ------------------------------------------------------------------ scoring
    def score(self, concept, k, ctx, series=None, orient='row'):
        rec = self.s['cells'][k]; sh, r, c = parse_key(k)
        label = '' if orient == 'col' else (ctx['label'] or '')          # column series are labelled by their header only
        text_full = f"{label} {ctx['unit_text']}".strip()
        feats, flags, sc = [], [], 0.0
        def hit(text, pats): return any(p.search(text) for p in pats)
        if label and hit(text_full, concept.excludes): return None
        if label and hit(text_full, concept.patterns): sc += 1.0; feats.append(f'row label "{label}" matches {concept.name}')
        elif ctx['headers'] and not label and any(hit(h, concept.patterns) and not hit(h, concept.excludes) for h in ctx['headers']):
            sc += 1.0; feats.append(f'column header "{ctx["headers"][0]}" matches (no row label)')
        elif any(hit(n.replace('_', ' '), concept.patterns) for n in ctx['names']): sc += 0.7; feats.append(f'defined name {ctx["names"]} matches')
        elif concept.id in ('equity_irr', 'project_irr') and (label or (ctx['headers'][0] if ctx['headers'] else '')) and \
                GENERIC_IRR.match(label or ctx['headers'][0]) and not hit(label or ctx['headers'][0], concept.excludes):
            sc += 0.6; feats.append(f'generic label "{label or ctx["headers"][0]}" could be project or equity IRR')
        elif (label or ctx['headers']) and hit(label or ' '.join(ctx['headers']), concept.weak) and \
                (concept.weak_unit is None or concept.weak_unit.search(f"{ctx['unit_text']} {' '.join(ctx['headers'])} {label}")):
            sc += 0.5; feats.append(f'weak label match "{label or ctx["headers"][0]}"')
        elif ctx['comment'] and hit(ctx['comment'], concept.patterns): sc += 0.3; feats.append('comment mentions the concept')
        else: return None
        bad_unit = _unit_conflict(concept.kind, ctx['units'], ctx['unit_text'])
        if bad_unit: return {'reject': f'{k}: unit "{ctx["unit_text"] or bad_unit}" is not compatible with {concept.name}'}
        lbl_or_hdr = label or (ctx['headers'][0] if ctx['headers'] else '')
        generic = concept.id in ('equity_irr', 'project_irr') and lbl_or_hdr and GENERIC_IRR.match(lbl_or_hdr) and not hit(lbl_or_hdr, concept.patterns)
        cls = self.classify(k)
        fns = parse(rec['f']).functions if rec.get('f') else set()
        if concept.role == 'input':
            if 'f' not in rec:
                if cls == 'input': sc += 0.35; feats.append(f'constant input feeding {len(self.g.dep.get(k, ()))} formula(s)')
                else: sc += 0.05; flags.append('disconnected'); feats.append('constant with no dependents')
            else:
                if fns & DRIVER_FN or re.fullmatch(r"=\s*[\w'!$. ]+", rec['f']):
                    sc += 0.1; flags.append('driven_by_formula'); feats.append('formula-driven assumption (lookup or link)')
                elif concept.derived_ok:
                    sc += 0.2; feats.append('calculated amount (normal for this concept)')
                else:
                    sc -= 0.1; flags.append('calculated'); feats.append('calculated value, not a direct input')
        elif concept.role == 'output':
            if 'f' not in rec:
                return {'reject': f'{k} is a constant: a target or hardcoded value cannot be the calculated {concept.name}'}
            if concept.functions and fns & concept.functions: sc += 0.4; feats.append(f'formula uses {sorted(fns & concept.functions)}')
            elif concept.functions: sc -= 0.3; flags.append('unexpected_function'); feats.append(f'formula does not use {sorted(concept.functions)}')
            else: sc += 0.1
        elif concept.role == 'series':
            if series and len(series) >= 3: sc += 0.35; feats.append(f'{len(series)}-period formula series')
            else: sc -= 0.2
        val, prov = self.value_of(k)
        norm = self.normalise(k, concept, val)
        nv = norm.get('value')
        if norm.get('representation') == 'ambiguous': flags.append('unit_ambiguous'); feats.append(norm['transformation'])
        elif norm.get('representation') == 'percent_points': flags.append('whole_number_percent'); feats.append('stored as whole-number percent (consumers divide by 100)')
        if _num(nv) and concept.role != 'series':
            if (concept.lo is not None and nv < concept.lo) or (concept.hi is not None and nv > concept.hi):
                sc -= 0.5; flags.append('implausible_value'); feats.append(f'value {nv} outside the plausible range {concept.lo}..{concept.hi}')
            elif concept.lo is not None or concept.hi is not None:
                sc += 0.15; feats.append('value in plausible range')
        if self.state.get(sh) != 'visible': sc -= 0.6; flags.append('hidden_sheet'); feats.append(f'on hidden sheet "{sh}"')
        if concept.role == 'input' and INPUT_SHEET.search(sh): sc += 0.05
        if concept.role == 'output' and OUTPUT_SHEET.search(sh): sc += 0.05
        if generic: flags.append('generic_label')
        cand = {'cell': k, 'sheet': sh, 'label': label or (ctx['headers'][0] if ctx['headers'] else None), 'headers': ctx['headers'],
                'unit_text': ctx['unit_text'] or None, 'units': ctx['units'], 'value': val, 'value_provenance': prov,
                'number_format': rec.get('nf'), 'normalized': norm, 'classification': cls, 'formula': rec.get('f'),
                'dependents': len(self.g.dep.get(k, ())), 'score': round(sc, 3), 'evidence': feats, 'flags': flags,
                'defined_names': ctx['names'], 'comment': ctx['comment'] or None}
        if series:
            cand['range'] = (f"{sh}!{num2col(series[0])}{r}:{num2col(series[-1])}{r}" if orient == 'row'
                             else f"{sh}!{num2col(c)}{series[0]}:{num2col(c)}{series[-1]}")
            cand['periods'] = len(series); cand['orientation'] = orient
        return cand

    # ------------------------------------------------------------------ main
    def run(self, decisions: dict | None = None) -> dict:
        decisions = decisions or {}
        cells = self.labelled_cells(); series = self.series_rows()
        ctx_cache = {}
        def ctx(k):
            if k not in ctx_cache: ctx_cache[k] = self.context(k)
            return ctx_cache[k]
        cands, rejected = defaultdict(list), defaultdict(list)
        for concept in CONCEPTS:
            if concept.role == 'series':
                for (sh, orient, idx), pos in series.items():
                    k = key(sh, idx, pos[0]) if orient == 'row' else key(sh, pos[0], idx)
                    c = self.score(concept, k, ctx(k), pos, orient)
                    if c and 'reject' not in c and c['score'] >= MIN_CANDIDATE: cands[concept.id].append(c)
                continue
            for k in cells:
                if concept.role == 'output' and 'f' not in self.s['cells'][k] and not self._label_hit(concept, ctx(k)): continue
                c = self.score(concept, k, ctx(k))
                if not c: continue
                if 'reject' in c: rejected[concept.id].append(c['reject']); continue
                if c['score'] >= MIN_CANDIDATE: cands[concept.id].append(c)
        concepts = {}
        for concept in CONCEPTS:
            lst = sorted(cands[concept.id], key=lambda c: -c['score'])
            concepts[concept.id] = self.decide(concept, lst, rejected[concept.id], decisions.get(concept.id))
        self._cross_concept(concepts)
        self._relationships(concepts)
        return {'concepts': concepts, 'custom_concepts': self.custom(concepts), 'sheet_roles': self.sheet_roles(),
                'overview': self.overview(concepts)}

    def _feeds(self, src, dst, depth=4):
        frontier, seen = {src}, set()
        for _ in range(depth):
            nxt = set()
            for k in frontier:
                for d in self.g.dep.get(k, ()):
                    if d == dst: return True
                    if d not in seen: seen.add(d); nxt.add(d)
            frontier = nxt
            if not frontier: break
        return False

    def _combines(self, cell, component):
        """True when cell's value combines `component` with at least one OTHER constant input (base + margin), i.e. it is a
        different number, not a link or a per-period copy of the component."""
        try: leaves = set(self.g.leaf_inputs(cell, limit=200))
        except Exception: return False
        return component in leaves and len(leaves - {component}) >= 1 and not re.fullmatch(r"=\s*[\w'!$. ]+", self.s['cells'][cell].get('f') or '')

    def _label_hit(self, concept, c):
        t = f"{c['label'] or ''} {' '.join(c['headers'])}"
        return any(p.search(t) for p in concept.patterns)

    def decide(self, concept, lst, rejects, decision):
        base = {'concept': concept.id, 'name': concept.name, 'role': concept.role}
        alts = lst[:5]
        if decision and decision.get('status') in ('confirmed', 'rejected', 'not_present'):
            sel = next((c for c in lst if c['cell'] == decision.get('cell')), None) or decision.get('selected')
            return {**base, 'status': decision['status'], 'selected': sel if decision['status'] == 'confirmed' else None,
                    'alternatives': alts, 'reasons': ['user decision'], 'decided_by': decision.get('decided_by'),
                    'decided_at': decision.get('decided_at'), 'rejected_candidates': rejects[:5]}
        if not lst:
            return {**base, 'status': 'not_found', 'selected': None, 'alternatives': [], 'reasons': ['no cell with sufficient evidence'],
                    'rejected_candidates': rejects[:5]}
        top = lst[0]; reasons = []
        visible_alts = [c for c in lst[1:] if 'hidden_sheet' not in c['flags'] and c['cell'] != top['cell']]
        if top['score'] < AUTO_SCORE: reasons.append('weak_evidence')
        if visible_alts and top['score'] - visible_alts[0]['score'] < MARGIN: reasons.append('multiple_candidates')
        for f in ('unit_ambiguous', 'implausible_value', 'hidden_sheet', 'generic_label', 'calculated', 'unexpected_function'):
            if f in top['flags']: reasons.append(f)
        live_competitors = [c for c in lst[1:] if c['classification'] == 'input' and c['cell'] != top['cell'] and _num(c['value']) and _num(top['value'])
                            and abs(float(c['value']) - float(top['value'])) > 1e-9 * max(1, abs(float(top['value']))) and c['score'] >= AUTO_SCORE - 0.2]
        if live_competitors and concept.role == 'input': reasons.append('competing_versions')
        # the top constant is only a COMPONENT of another candidate for the same concept (e.g. a base lending rate feeding an
        # "all-in interest" formula): the value the model actually uses is the derived cell, so the mapping must be confirmed
        if concept.role == 'input' and 'f' not in self.s['cells'][top['cell']]:
            derived = [c for c in visible_alts if c['cell'] != top['cell'] and self.s['cells'].get(c['cell'], {}).get('f') and self._label_hit(concept, c)
                       and not c.get('periods') and not c.get('range') and not self._in_series(c['cell'])   # a scalar, not a per-period line
                       and self._feeds(top['cell'], c['cell']) and self._combines(c['cell'], top['cell'])]
            if derived:
                reasons.append('component_of_derived')
                top = dict(top, evidence=top['evidence'] + [f'{top["cell"]} feeds {derived[0]["cell"]} ("{derived[0]["label"]}"), which the model uses as the {concept.name.lower()}'])
        shadow = [c['cell'] for c in lst[1:] if 'hidden_sheet' in c['flags'] and c['classification'] != 'input']
        status = 'auto_resolved' if not reasons else 'needs_confirmation'
        return {**base, 'status': status, 'selected': top if status == 'auto_resolved' else None, 'recommended': top,
                'alternatives': alts, 'reasons': reasons, 'shadow_versions': shadow[:5], 'rejected_candidates': rejects[:5]}

    def _cross_concept(self, concepts):
        """A cell can represent one concept: if two concepts auto-select the same cell, both need confirmation."""
        owner = defaultdict(list)
        for cid, e in concepts.items():
            if e['status'] in ('auto_resolved', 'confirmed') and e['selected']: owner[e['selected']['cell']].append(cid)
        for cell, cids in owner.items():
            if len(cids) > 1:
                for cid in cids:
                    if concepts[cid]['status'] == 'auto_resolved':
                        concepts[cid].update(status='needs_confirmation', selected=None)
                        concepts[cid]['reasons'] = concepts[cid]['reasons'] + [f'cell {cell} also matches {", ".join(c for c in cids if c != cid)}']

    def _relationships(self, concepts):
        resolved = {cid: e['selected']['cell'] for cid, e in concepts.items() if e['status'] in ('auto_resolved', 'confirmed') and e.get('selected')}
        inputs = {cid: c for cid, c in resolved.items() if BY_ID[cid].role == 'input'}
        for cid, cell in resolved.items():
            if BY_ID[cid].role != 'output': continue
            leaves = set(self.g.leaf_inputs(cell, limit=100_000))
            concepts[cid]['drivers'] = sorted(i for i, c in inputs.items() if c in leaves)
            concepts[cid]['leaf_input_count'] = len(leaves)
        for cid, cell in inputs.items():
            concepts[cid]['feeds'] = sorted(o for o in resolved if BY_ID[o].role == 'output' and cid in concepts[o].get('drivers', []))

    def custom(self, concepts):
        """Labelled live inputs that match no supported concept are preserved, not forced into a category."""
        taken = {e['selected']['cell'] for e in concepts.values() if e.get('selected')} | {e['recommended']['cell'] for e in concepts.values() if e.get('recommended')}
        out = []
        for k, rec in self.s['cells'].items():
            if 'v' not in rec or not _num(rec['v']) or k in taken or not self.g.dep.get(k): continue
            sh, r, c = parse_key(k)
            if self.state.get(sh) != 'visible': continue
            lab = self.x.label(sh, r, c)
            if not lab or re.fullmatch(r'[\d\s.,%-]+', lab): continue
            if any(self.x.text(sh, r, cc) is None and (r, cc) in self.x.grid[sh] for cc in range(c + 1, c + 3)) and len(self.g.dep[k]) == 0: continue
            out.append({'concept': 'custom:' + re.sub(r'[^a-z0-9]+', '_', lab.lower()).strip('_')[:40], 'label': lab, 'cell': k, 'value': rec['v'],
                        'unit_text': self.x.unit(sh, r, c), 'dependents': len(self.g.dep[k]), 'status': 'unmapped'})
        return out[:200]

    def sheet_roles(self):
        out = []
        series = self.series_rows()
        for sh in self.s['sheets']:
            n = sh['name']; cells = {k: v for k, v in self.s['cells'].items() if k.startswith(n + '!')}
            consts = sum(1 for v in cells.values() if 'v' in v and _num(v['v'])); texts = sum(1 for v in cells.values() if isinstance(v.get('v'), str))
            forms = sum(1 for v in cells.values() if v.get('f')); srows = sum(1 for (s_, _o, _i) in series if s_ == n)
            outfn = sum(1 for k, v in cells.items() if v.get('f') and parse(v['f']).functions & {'IRR', 'XIRR', 'NPV', 'XNPV'})
            ev = [f'{consts} numeric constants, {forms} formulas, {texts} text cells, {srows} formula series']
            if sh['state'] != 'visible': role = 'hidden / archive'
            elif srows >= 3 and forms > consts: role = 'calculation (time series)'
            elif outfn and forms < 40: role = 'outputs / summary'
            elif consts >= 5 and forms <= consts: role = 'inputs / assumptions'
            elif texts > consts + forms: role = 'documentation'
            elif consts and not forms: role = 'lookup / scenario table'
            else: role = 'mixed'
            if outfn: ev.append(f'{outfn} return/NPV formula(s)')
            out.append({'sheet': n, 'role': role, 'state': sh['state'], 'evidence': ev, 'source': 'deterministic'})
        return out

    def overview(self, concepts):
        res = {cid: e for cid, e in concepts.items() if e['status'] in ('auto_resolved', 'confirmed')}
        periods = max((e['selected'].get('periods', 0) for e in res.values() if e.get('selected')), default=0)
        outs = [BY_ID[c].name for c in res if BY_ID[c].role == 'output']
        ins = [BY_ID[c].name for c in res if BY_ID[c].role == 'input']
        pending = [BY_ID[c].name for c, e in concepts.items() if e['status'] == 'needs_confirmation']
        t = self.s['totals']
        txt = (f"{t['sheets']} worksheets ({t['hidden_sheets']} hidden) with {t['formula_cells']} formulas. "
               f"{'Time series of ' + str(periods) + ' periods. ' if periods else ''}"
               f"Identified inputs: {', '.join(ins) or 'none'}. Identified outputs: {', '.join(outs) or 'none'}."
               f"{' Awaiting confirmation: ' + ', '.join(pending) + '.' if pending else ''}")
        return {'text': txt, 'source': 'deterministic', 'periods': periods}


def path_labels(g: Graph, structure: dict, src: str, dst: str) -> list[dict] | None:
    """Dependency path from an input to an output, annotated with row labels (for explanations)."""
    p = g.path(src, dst)
    if not p: return None
    x = Ctx(structure, g, '00000000-0000-0000-0000-000000000000')
    out = []
    for k in p:
        sh, r, c = parse_key(k)
        out.append({'cell': k, 'label': x.label(sh, r, c), 'formula': structure['cells'].get(k, {}).get('f')})
    return out
