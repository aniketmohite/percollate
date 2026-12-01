"""Financial methodology review: deterministic evidence first, interpretation labelled as business review.

Each check needs resolved concepts; without them it is skipped (and listed as not assessed). Findings are always
suspected_issue ("requires business review") with the formulas/dependency paths that support them.
"""
import uuid

from app.contracts.models import IssueClass, Severity, SourceReference, ValidationIssue
from app.semantic.catalog import BY_ID
from app.semantic.discovery import path_labels
from app.workbook.refs import num2col, parse, parse_key

NS = uuid.UUID('b6f0e2a4-9d3b-4c1e-8f2a-1e5d7c9a0b44')


def _cell(e):
    return (e.get('selected') or {}).get('cell') if e and e.get('status') in ('auto_resolved', 'confirmed') else None


def _row_cells(structure, anchor, entry=None):
    """Formula cells of the series a concept represents. Uses the series range recorded by discovery (row OR column orientation:
    timelines may run across columns or down rows); falls back to the anchor's row only when no range is known."""
    rng = ((entry or {}).get('selected') or {}).get('range')
    if rng and '!' in rng and ':' in rng:
        sh, a = rng.rsplit('!', 1); sh = sh.strip("'"); a1, a2 = a.split(':')
        _, r1, c1 = parse_key(f'{sh}!{a1}'); _, r2, c2 = parse_key(f'{sh}!{a2}')
        cells = [f'{sh}!{num2col(c)}{r}' for r in range(min(r1, r2), max(r1, r2) + 1) for c in range(min(c1, c2), max(c1, c2) + 1)]
        cells = [k for k in cells if structure['cells'].get(k, {}).get('f')]
        if cells: return cells
    sh, r, _ = parse_key(anchor)
    return [k for k in structure['cells'] if k.startswith(sh + '!') and parse_key(k)[1] == r and structure['cells'][k].get('f')]


def _reach_up(g, starts, limit=50_000):
    seen, stack = set(), list(starts)
    while stack and len(seen) < limit:
        for p in g.prec.get(stack.pop(), ()):
            if p not in seen: seen.add(p); stack.append(p)
    return seen


def review(structure, g, semantic, source_id) -> tuple[list[dict], list[str]]:
    C = semantic.get('concepts', {})
    out, skipped = [], []
    sid = uuid.UUID(source_id)

    def add(check, sev, desc, cells, evidence, reasoning):
        refs = []
        for k in cells[:10]:
            sh, r, c = parse_key(k)
            refs.append(SourceReference(source_id=sid, ref_type='cell', sheet=sh, cell=f'{num2col(c)}{r}',
                                        excerpt=str(structure['cells'].get(k, {}).get('f') or structure['cells'].get(k, {}).get('v'))[:300], extractor='methodology@1'))
        out.append(ValidationIssue(id=uuid.uuid5(NS, f'{source_id}|{check}|{",".join(cells[:3])}'), severity=sev, category=f'methodology.{check}',
                                   issue_class=IssueClass.suspected_issue, description=desc, references=refs,
                                   evidence={**evidence, 'financial_reasoning': reasoning, 'classification': 'requires business review'},
                                   impact=None, suggested_resolution='Review with the model owner; no formula is changed automatically.').model_dump(mode='json'))

    pcf, ecf, pirr, eirr = (_cell(C.get(x)) for x in ('project_cash_flow', 'equity_cash_flow', 'project_irr', 'equity_irr'))
    rate, debt_share = _cell(C.get('interest_rate')), _cell(C.get('debt_share'))
    # 1. project cash flow depending on financing (interest / debt)
    if pcf and (rate or debt_share):
        row = _row_cells(structure, pcf, C.get('project_cash_flow'))
        ups = _reach_up(g, row)
        hits = [x for x in (rate, debt_share) if x in ups]
        if hits:
            path = path_labels(g, structure, hits[0], row[-1] if row else pcf) or []
            add('project_cf_financing', Severity.medium,
                'Project (unlevered) cash flow depends on financing assumptions '
                f'({", ".join(BY_ID[c].name for c in ("interest_rate", "debt_share") if _cell(C.get(c)) in hits)}). '
                'A project IRR is normally independent of how the project is financed.',
                [pcf] + hits, {'dependency_path': [{'cell': p['cell'], 'label': p['label']} for p in path][:12]},
                'Typical cause: tax computed after interest (the interest tax shield) flowing into the project cash flow.')
    else:
        skipped.append('project_cf_financing (project cash flow or financing inputs not resolved)')
    # 2. IRR confusion: project IRR should read the project cash flow row; equity IRR the equity cash flow row
    for irr_c, cf_c, name in ((pirr, pcf, 'Project IRR'), (eirr, ecf, 'Equity IRR')):
        if not (irr_c and cf_c): skipped.append(f'irr_source ({name})'); continue
        f = structure['cells'][irr_c].get('f') or ''
        rngs = [(r.sheet or parse_key(irr_c)[0], r) for r in parse(f).refs if r.kind == 'range']
        def reads(cid, cell):
            if not cell: return False
            series = set(_row_cells(structure, cell, C.get(cid))) | {cell}
            return any(sh == parse_key(k)[0] and min(r.r1, r.r2) <= parse_key(k)[1] <= max(r.r1, r.r2) and min(r.c1, r.c2) <= parse_key(k)[2] <= max(r.c1, r.c2)
                       for sh, r in rngs for k in series)
        cf_id = 'project_cash_flow' if cf_c == pcf else 'equity_cash_flow'
        other = ecf if cf_c == pcf else pcf; other_id = 'equity_cash_flow' if cf_c == pcf else 'project_cash_flow'
        if rngs and not reads(cf_id, cf_c):
            confused = reads(other_id, other)
            add('irr_source', Severity.high if confused else Severity.medium,
                f'{name} formula does not read the {"project" if cf_c == pcf else "equity"} cash-flow row'
                f'{"; it reads the other cash-flow row instead" if confused else ""}.', [irr_c, cf_c], {'formula': f},
                'Project IRR must be computed on project (unlevered) flows and equity IRR on equity (levered) flows.')
    # 3. equity cash flow should reflect debt service
    if ecf and rate:
        if rate not in _reach_up(g, _row_cells(structure, ecf, C.get('equity_cash_flow'))):
            add('equity_debt_service', Severity.medium, 'Equity cash flow does not depend on the interest rate: debt service may be missing.',
                [ecf, rate], {}, 'Equity holders receive cash after interest and principal repayments.')
    # 4. opex reaching EBITDA
    eb, opex = _cell(C.get('ebitda')), _cell(C.get('opex_year1'))
    if eb and opex and opex not in _reach_up(g, _row_cells(structure, eb, C.get('ebitda'))):
        add('opex_missing', Severity.medium, 'EBITDA does not depend on the operating-cost input.', [eb, opex], {},
            'EBITDA is revenue less operating expenditure.')
    # 5. assumptions that do not affect the key return metric
    target = eirr or pirr
    if target:
        leaves = set(g.leaf_inputs(target, limit=100_000))
        for cid in ('insurance', 'ppa_term', 'project_life', 'degradation', 'opex_escalation', 'tax_rate', 'loan_tenor'):
            cc = _cell(C.get(cid))
            if cc and cc not in leaves:
                add('assumption_not_used', Severity.medium, f'{BY_ID[cid].name} ({cc}) does not affect {"equity" if target == eirr else "project"} IRR.',
                    [cc, target], {'feeds_target': False},
                    'An assumption that cannot change the return metric is either redundant or not wired into the calculation.')
    # 6. inconsistent periods between project and equity IRR ranges
    if pirr and eirr:
        def span(c):
            rs = [r for r in parse(structure['cells'][c].get('f') or '').refs if r.kind == 'range']
            return (rs[0].c2 - rs[0].c1 + rs[0].r2 - rs[0].r1 + 1) if rs else None
        a, b = span(pirr), span(eirr)
        if a and b and a != b:
            add('period_mismatch', Severity.medium, f'Project IRR covers {a} periods but equity IRR covers {b}.', [pirr, eirr],
                {'project_periods': a, 'equity_periods': b}, 'Both returns should normally be measured over the same project horizon.')
    # 7. conflicting definitions: duplicate visible inputs with different values for one concept
    for cid, e in C.items():
        if 'competing_versions' in (e.get('reasons') or []):
            alts = [a for a in e.get('alternatives', []) if 'hidden_sheet' not in a['flags']][:3]
            add('conflicting_definition', Severity.medium, f'{BY_ID[cid].name} has several live candidate values.', [a['cell'] for a in alts],
                {'values': [a['value'] for a in alts]}, 'One assumption should have a single source of truth.')
    return out, skipped
