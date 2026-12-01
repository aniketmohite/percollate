"""Generic dependency graph over a workbook structure.

Ranges are expanded only to POPULATED cells they cover (via a per-sheet row index), so whole-column references never
create millions of nodes. Coverage is explicit: dynamic functions (INDIRECT/OFFSET), external refs, unresolved names,
tables or sheets, and very large ranges mark the graph 'partial' with reasons. Cycles are found with an iterative Tarjan.
"""
from collections import defaultdict

from app.workbook.refs import DYNAMIC_FUNCTIONS, Ref, key, parse, parse_key, parse_range_text

RANGE_EXPAND_CAP = 50_000


class Graph:
    def __init__(self, structure: dict):
        self.s = structure
        self.cells = structure['cells']
        self.sheet_names = {sh['name'] for sh in structure['sheets']}
        self.rows: dict[str, dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
        for k in self.cells:
            sh, r, c = parse_key(k); self.rows[sh][r].append(c)
        self.names = {}
        for n in structure.get('defined_names', []):
            self.names[(n['scope'], n['name'].upper())] = n['refers_to']
        self.tables = {t['name'].upper(): (sh['name'], t['ref']) for sh in structure['sheets'] for t in sh.get('tables', [])}
        self.prec: dict[str, set[str]] = {}
        self.dep: dict[str, set[str]] = defaultdict(set)
        self.functions: dict[str, set[str]] = {}
        self.issues = {'dynamic': [], 'external': [], 'unresolved': [], 'large_range': [], 'error_literal': []}
        self.used_names: set[str] = set()
        self._build()

    def _cells_in(self, sheet, r1, c1, r2, c2):
        rows = self.rows.get(sheet, {})
        if (r2 - r1 + 1) <= len(rows):
            it = ((r, rows[r]) for r in range(r1, r2 + 1) if r in rows)
        else:
            it = ((r, cs) for r, cs in rows.items() if r1 <= r <= r2)
        for r, cs in it:
            for c in cs:
                if c1 <= c <= c2: yield key(sheet, r, c)

    def _resolve(self, ref: Ref, here_sheet: str, owner: str, depth=0) -> list[tuple[str, int, int, int, int]]:
        if ref.kind in ('cell', 'range'):
            sh = ref.sheet or here_sheet
            if sh not in self.sheet_names:
                self.issues['unresolved'].append((owner, f'sheet {sh!r} not found')); return []
            return [(sh, ref.r1, ref.c1, ref.r2, ref.c2)]
        if ref.kind == 'external':
            self.issues['external'].append((owner, ref.text)); return []
        if ref.kind == 'table':
            tname = ref.text.split('[', 1)[0].upper()
            if tname in self.tables:
                sh, rng = self.tables[tname]; r1, c1, r2, c2 = parse_range_text(rng)
                return [(sh, r1, c1, r2, c2)]                    # conservative: whole table
            self.issues['unresolved'].append((owner, f'table reference {ref.text}')); return []
        if ref.kind == 'name':
            target = self.names.get((here_sheet, ref.text.upper())) or self.names.get((None, ref.text.upper()))
            if target is None:
                self.issues['unresolved'].append((owner, f'name {ref.text}')); return []
            self.used_names.add(ref.text.upper())
            if depth > 5 or '#REF!' in target.upper():
                self.issues['unresolved'].append((owner, f'name {ref.text} -> {target}')); return []
            out = []
            p = parse('=' + target)
            if not p.refs: self.issues['unresolved'].append((owner, f'name {ref.text} is a constant or formula: {target[:40]}'))
            for r in p.refs: out += self._resolve(r, here_sheet, owner, depth + 1)
            return out
        return []

    def _build(self):
        for k, rec in self.cells.items():
            f = rec.get('f')
            if not f: continue
            sh, _, _ = parse_key(k)
            p = parse(f)
            self.functions[k] = p.functions
            if p.has_error_literal: self.issues['error_literal'].append((k, f[:120]))
            if p.functions & DYNAMIC_FUNCTIONS: self.issues['dynamic'].append((k, sorted(p.functions & DYNAMIC_FUNCTIONS)))
            ps = set()
            for ref in p.refs:
                for (rs, r1, c1, r2, c2) in self._resolve(ref, sh, k):
                    if r1 == r2 and c1 == c2:
                        ps.add(key(rs, r1, c1)); continue
                    n = 0
                    for ck in self._cells_in(rs, r1, c1, r2, c2):
                        ps.add(ck); n += 1
                        if n > RANGE_EXPAND_CAP:
                            self.issues['large_range'].append((k, ref.text)); break
            self.prec[k] = ps
            for q in ps: self.dep[q].add(k)

    # ------------------------------------------------------------------ queries
    @property
    def coverage(self) -> dict:
        reasons = []
        if self.issues['dynamic']: reasons.append(f"{len(self.issues['dynamic'])} formulas use INDIRECT/OFFSET (targets not statically known)")
        if self.issues['external']: reasons.append(f"{len(self.issues['external'])} external references (never resolved)")
        if self.issues['unresolved']: reasons.append(f"{len(self.issues['unresolved'])} unresolved names/tables/sheets")
        if self.issues['large_range']: reasons.append(f"{len(self.issues['large_range'])} ranges larger than {RANGE_EXPAND_CAP} populated cells")
        return {'status': 'partial' if reasons else 'complete', 'reasons': reasons}

    def precedents(self, k: str, depth: int = 1) -> list[dict]:
        return self._walk(k, self.prec, depth)

    def dependents(self, k: str, depth: int = 1) -> list[dict]:
        return self._walk(k, self.dep, depth)

    def _walk(self, start, edges, depth):
        seen, out, frontier = {start}, [], [start]
        for d in range(1, depth + 1):
            nxt = []
            for n in frontier:
                for m in sorted(edges.get(n, ())):
                    if m in seen: continue
                    seen.add(m); nxt.append(m); out.append({'cell': m, 'depth': d, 'formula': self.cells.get(m, {}).get('f')})
            frontier = nxt
            if not frontier: break
        return out

    def leaf_inputs(self, k: str, limit: int = 2000) -> list[str]:
        out, seen, stack = [], {k}, [k]
        while stack and len(seen) < 200_000:
            n = stack.pop()
            for m in self.prec.get(n, ()):
                if m in seen: continue
                seen.add(m)
                if self.cells.get(m, {}).get('f'): stack.append(m)
                elif m in self.cells: out.append(m)
        return sorted(out)[:limit]

    def path(self, src: str, dst: str, max_nodes=200_000) -> list[str] | None:
        """Shortest dependency path src -> ... -> dst (src feeds dst)."""
        from collections import deque
        prev, q = {src: None}, deque([src])
        while q and len(prev) < max_nodes:
            n = q.popleft()
            if n == dst:
                out = []
                while n is not None: out.append(n); n = prev[n]
                return out[::-1]
            for m in self.dep.get(n, ()):
                if m not in prev: prev[m] = n; q.append(m)
        return None

    def cycles(self) -> list[list[str]]:
        idx, low, on, stack, out, counter = {}, {}, set(), [], [], [0]
        nodes = list(self.prec)
        for root in nodes:
            if root in idx: continue
            work = [(root, iter(sorted(m for m in self.prec.get(root, ()) if m in self.prec)))]
            idx[root] = low[root] = counter[0]; counter[0] += 1; stack.append(root); on.add(root)
            while work:
                v, it = work[-1]
                advanced = False
                for w in it:
                    if w not in idx:
                        idx[w] = low[w] = counter[0]; counter[0] += 1; stack.append(w); on.add(w)
                        work.append((w, iter(sorted(m for m in self.prec.get(w, ()) if m in self.prec)))); advanced = True; break
                    elif w in on:
                        low[v] = min(low[v], idx[w])
                if advanced: continue
                work.pop()
                if work: low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == idx[v]:
                    comp = []
                    while True:
                        w = stack.pop(); on.discard(w); comp.append(w)
                        if w == v: break
                    if len(comp) > 1 or v in self.prec.get(v, ()): out.append(sorted(comp))
        return out

    def to_artifact(self) -> dict:
        return {'precedents': {k: sorted(v) for k, v in self.prec.items()}, 'coverage': self.coverage,
                'issues': {k: v[:200] for k, v in self.issues.items()}, 'used_names': sorted(self.used_names)}
