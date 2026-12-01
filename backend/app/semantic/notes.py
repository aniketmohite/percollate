"""Outdated written-note detection (generic).

1. Extract claims: text cells and comments that state a number in a result-like context ("last run gave 2.57",
   "IRR was 15%", "goal seek ... = 2.6"). Version/date strings and plain labels are ignored.
2. Resolve what the claim refers to: cell references in the text, the row label it sits next to, and catalog concepts.
3. Compare with current values ONLY when the referent is known: a goal-seek claim is compared with a recorded goal-seek
   result for the same input/output/target on the original model; a metric claim with the freshly recalculated value.
A mismatch is reported as a *possible* discrepancy (suspected_issue): the note may describe other assumptions.
"""
import re, uuid

from app.contracts.models import IssueClass, Severity, SourceReference, ValidationIssue
from app.semantic.catalog import CONCEPTS
from app.workbook.refs import key, num2col, parse, parse_key
from app.workbook.xmlread import is_error

NS = uuid.UUID('0d6c7f3a-5f0e-4e63-9a7d-6a1c0d1b2e31')
CLAIM = re.compile(r'last\s+run|gave|was\s+[\d.]|previous(ly)?|goal\s*seek|result(ed)?|came\s+(out|to)|≈|~\s*\d|approx|at\s+target|solved', re.I)
IGNORE = re.compile(r'^\s*v\d|version|last\s+updated|prepared\s+by|dated?\s|\bdo not circulate\b', re.I)
CELLREF = re.compile(r"(?:'[^']+'|[A-Za-z_][\w.]*)!\$?[A-Z]{1,3}\$?\d+")
NUM = re.compile(r'(?<![\w.])(-?\d+(?:\.\d+)?)\s*(%?)')
# a claimed value must be attached to result-like phrasing; instructions such as "Goal Seek this cell" carry no claim
RESULT_NUM = re.compile(r'(?:gave|was|were|is|=|≈|~|result(?:ed)?(?:\s+in|\s+of)?|came\s+(?:out\s+)?(?:to|at)|approx(?:imately)?\.?|at)\s*:?\s*'
                        r'(?:INR|Rs\.?|₹|\$)?\s*(-?\d+(?:\.\d+)?)\s*(%?)', re.I)


def extract_claims(structure: dict, ctx) -> list[dict]:
    out = []
    for k, rec in structure['cells'].items():
        texts = []
        if isinstance(rec.get('v'), str): texts.append(('cell_text', rec['v']))
        if rec.get('cm'): texts.append(('comment', rec['cm']))
        for kind, t in texts:
            if not CLAIM.search(t) or IGNORE.search(t): continue
            refs = [m.group(0) for m in CELLREF.finditer(t)]
            stripped = CELLREF.sub(' ', t)
            nums = [(float(m.group(1)), m.group(2) == '%') for m in RESULT_NUM.finditer(stripped)]
            nums = [(v / 100 if pct else v, v, pct) for v, pct in nums if not (v.is_integer() and 1900 <= v <= 2100)]
            if not nums: continue
            sh, r, c = parse_key(k)
            label = ctx.label(sh, r, c) or ''
            concepts = [cn.id for cn in CONCEPTS if any(p.search(f'{label} {t}') for p in cn.patterns)]
            out.append({'cell': k, 'kind': kind, 'text': t[:400], 'label': label, 'numbers': [n[0] for n in nums], 'raw_numbers': [n[1] for n in nums],
                        'cell_refs': refs, 'concepts': concepts, 'goal_seek': bool(re.search(r'goal\s*seek|at\s+target|solve', f'{label} {t}', re.I))})
    return out


def _close(a, b, rel=0.005, abs_=0.005):
    return abs(a - b) <= max(abs_ * (1 if abs(b) >= 1 else 0.01), rel * abs(b))


def _canon_ref(ref: str) -> str | None:
    try:
        sh, r, c = parse_key(ref)
        return key(sh, r, c)
    except Exception:
        return None


def evaluate(claims: list[dict], semantic: dict, fresh: dict, goal_seeks: list[dict], source_id: str) -> list[dict]:
    """Return ValidationIssue dicts for notes that can be checked (or info when they cannot)."""
    concepts = semantic.get('concepts', {})
    sel = {cid: (e.get('selected') or {}).get('cell') for cid, e in concepts.items() if e.get('status') in ('auto_resolved', 'confirmed')}
    target_val = None
    if sel.get('target_return'):
        tv = (concepts['target_return'].get('selected') or {}).get('normalized', {}).get('value')
        target_val = tv if isinstance(tv, (int, float)) else None
    out = []
    for cl in claims:
        evidence = {'note_text': cl['text'], 'claimed_values': cl['raw_numbers'], 'note_kind': cl['kind'], 'label': cl['label']}
        status, desc, sev, cls = None, None, Severity.info, IssueClass.suspected_issue
        refs = [x for x in (_canon_ref(r) for r in cl['cell_refs']) if x]
        if cl['goal_seek']:
            inp = next((r for r in refs if r in sel.values() and r == sel.get('tariff')), None) or sel.get('tariff')
            outk = sel.get('equity_irr')
            match = [g for g in goal_seeks if g.get('input') == inp and g.get('output') == outk and g.get('outcome') == 'converged'
                     and g.get('view') in (None, 'original') and (target_val is None or abs(g.get('target', 0) - target_val) < 1e-9)]
            evidence.update(compared_input=inp, compared_output=outk, target=target_val)
            if match:
                g = match[-1]; sol = g['solution']
                close = any(_close(n, sol) for n in cl['numbers'])
                evidence.update(current_value=sol, current_value_provenance=f"goal seek run {g.get('run_id')} on the original model",
                                tolerance='0.5% relative')
                if close:
                    status, desc = 'consistent', f'Note "{cl["text"][:80]}" agrees with the current goal-seek result ({sol:.4f}).'
                else:
                    status = 'possible_outdated'; sev = Severity.medium
                    desc = (f'Note claims {cl["raw_numbers"]} but the current goal-seek result for the same input, output and target is '
                            f'{sol:.4f}. The note may be outdated (it could also describe other assumptions).')
            else:
                status = 'unverified'; desc = f'Historical goal-seek claim {cl["raw_numbers"]} - run goal seek on the same input/output/target to check it.'
        else:
            target = next((r for r in refs if r in fresh), None)
            if target is None:
                for cid in cl['concepts']:
                    if sel.get(cid) and sel[cid] in fresh: target = sel[cid]; break
            if target is not None and isinstance(fresh.get(target), (int, float)) and not is_error(fresh.get(target)):
                cur = fresh[target]
                evidence.update(compared_cell=target, current_value=cur, current_value_provenance='fresh recalculation (baseline)')
                if any(_close(n, cur) for n in cl['numbers']):
                    status, desc = 'consistent', f'Note agrees with the current value of {target} ({cur:.6g}).'
                else:
                    status = 'possible_outdated'; sev = Severity.low
                    desc = f'Note claims {cl["raw_numbers"]} but {target} currently calculates to {cur:.6g}. Possibly outdated; context may differ.'
            else:
                status = 'unverified'; desc = f'Historical claim {cl["raw_numbers"]} could not be matched to a current metric.'
        if status == 'consistent': continue
        evidence['status'] = status
        sh, r, c = parse_key(cl['cell'])
        iid = uuid.uuid5(NS, f"{source_id}|note|{cl['cell']}|{cl['kind']}")
        out.append(ValidationIssue(id=iid, severity=sev, category='model_health.outdated_note', issue_class=cls, description=desc,
                                   references=[SourceReference(source_id=uuid.UUID(source_id), ref_type='cell', sheet=sh, cell=f'{num2col(c)}{r}',
                                                               excerpt=cl['text'][:300], extractor='notes@1')],
                                   evidence=evidence, impact='Readers may rely on a figure that no longer matches the model.' if status == 'possible_outdated' else None,
                                   suggested_resolution='Update or remove the note after confirming the context.').model_dump(mode='json'))
    return out
