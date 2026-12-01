"""Workbook jobs executed inside an isolated run process. Inputs come from the immutable run snapshot + server-derived
ctx (paths never come from the client). Large artefacts are written to project storage; run results stay compact."""
import hashlib, json, math, time
from pathlib import Path

from app.calc import engine
from app.workbook import health
from app.workbook.graph import Graph
from app.workbook.ingest import LimitExceeded, ingest
from app.workbook.xmlread import is_error

TOL_REL, TOL_ABS = 1e-7, 1e-9


class Blocked(Exception):
    def __init__(self, issues): self.issues = issues


def _verify_source(ctx):
    h = hashlib.sha256(Path(ctx['source_path']).read_bytes()).hexdigest()
    if h != ctx['sha256']:
        raise RuntimeError('source integrity check failed (hash mismatch)')


def _load_structure(ctx) -> dict:
    p = Path(ctx['analysis_dir']) / 'structure.json'
    if not p.exists(): raise Blocked([{'code': 'MAPPING_MISSING', 'message': 'Run workbook analysis first.'}])
    return json.loads(p.read_text())


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _close(a, b):
    return abs(a - b) <= max(TOL_ABS, TOL_REL * abs(b))


# ------------------------------------------------------------------ analysis
def workbook_analysis(params, ctx, workdir):
    _verify_source(ctx)
    t0 = time.perf_counter()
    try:
        s = ingest(ctx['source_path'], params['limits'])
    except LimitExceeded as e:
        return {'status': 'blocked', 'blocking_issues': [{'code': 'LIMIT_EXCEEDED', 'message': f'Workbook too large to analyse: {e}.'}]}
    t1 = time.perf_counter(); g = Graph(s); t2 = time.perf_counter()
    issues = health.scan(s, g, ctx['source_id']); t3 = time.perf_counter()
    out = Path(ctx['analysis_dir']); out.mkdir(parents=True, exist_ok=True)
    (out / 'structure.json').write_text(json.dumps(s, default=str))
    (out / 'graph.json').write_text(json.dumps(g.to_artifact()))
    (out / 'issues.json').write_text(json.dumps(issues))
    blocking = sorted({b for i in issues for b in i['blocks']})
    return {'status': 'succeeded', 'results': {
        'totals': s['totals'], 'calc_settings': s['calc_settings'], 'coverage': g.coverage, 'unsupported': s['unsupported'],
        'sheets': [{k: sh[k] for k in ('name', 'index', 'state', 'populated', 'formulas', 'used_range')} | {
            'merged': len(sh['merged']), 'tables': len(sh['tables']), 'data_validations': len(sh['data_validations']),
            'hidden_rows': len(sh['hidden_rows']), 'hidden_cols': len(sh['hidden_cols'])} for sh in s['sheets']],
        'defined_names': s['defined_names'][:200], 'external_links': s['external_links'], 'cycles': len(g.cycles()),
        'issues': issues[:300], 'issue_count': len(issues), 'blocked_operations': blocking,
        'timings_ms': {'ingest': int((t1 - t0) * 1000), 'graph': int((t2 - t1) * 1000), 'health': int((t3 - t2) * 1000)}}}


# ------------------------------------------------------------------ baseline
def baseline(params, ctx, workdir):
    _verify_source(ctx)
    s = _load_structure(ctx)
    t0 = time.perf_counter()
    res = engine.recalc(Path(ctx['source_path']), [{'id': 'baseline'}], None, workdir, time.time() + params['timeout_s'])[0]
    if res['status'] != 'ok':
        return {'status': 'failed_engine', 'error': res['error']}
    fresh = res['values']
    counts = {'verified_against_cache': 0, 'recalculated_cache_mismatch': 0, 'recalculated_no_cache': 0, 'fresh_errors': 0, 'saved_errors': 0}
    per_cell, mism = {}, []
    for k, rec in s['cells'].items():
        if not rec.get('f'): continue
        fv, sv = fresh.get(k), rec.get('c')
        if rec.get('ce'): counts['saved_errors'] += 1
        if is_error(fv):
            counts['fresh_errors'] += 1; per_cell[k] = 'not_computable'; continue
        if sv is None or sv == '':
            if fv in (None, ''): per_cell[k] = 'verified_against_cache' if sv == fv else 'recalculated_no_cache'
            else: per_cell[k] = 'recalculated_no_cache'
        elif _num(fv) and _num(sv):
            per_cell[k] = 'verified_against_cache' if _close(fv, sv) else 'recalculated_cache_mismatch'
        else:
            per_cell[k] = 'verified_against_cache' if str(fv) == str(sv) else 'recalculated_cache_mismatch'
        if per_cell[k] == 'recalculated_cache_mismatch': mism.append({'cell': k, 'saved': sv, 'fresh': fv})
        counts[per_cell[k]] += 1 if per_cell[k] in counts else 0
    g = Graph(s)
    x = health.Ctx(s, g, ctx['source_id'])
    health.errors_from_fresh(x, fresh)
    if mism:
        x.add('verification', health.Severity.medium, health.IssueClass.suspected_issue,
              f'{len(mism)} recalculated value(s) differ from the values saved in the file. A mismatch does not by itself mean the '
              'workbook or the engine is wrong (e.g. the file may have been saved without recalculation).',
              [m['cell'] for m in mism[:20]], {'count': len(mism), 'examples': mism[:50], 'tolerance': {'rel': TOL_REL, 'abs': TOL_ABS}},
              'Saved values cannot be relied on; fresh values are used for calculations once acknowledged.',
              'Review the differences and acknowledge before running scenarios.', ['scenario'], health.ErrorCode.CACHE_MISMATCH, 'cache')
    issues = [i.model_dump(mode='json') for i in x.out]
    out = Path(ctx['analysis_dir']); out.mkdir(parents=True, exist_ok=True)
    (out / 'baseline.json').write_text(json.dumps({'source_sha256': ctx['sha256'], 'fresh': {k: (str(v) if is_error(v) else v) for k, v in fresh.items()},
                                                    'verification': per_cell}, default=str))
    overall = ('not_computable' if counts['fresh_errors'] and not any(counts[c] for c in ('verified_against_cache', 'recalculated_no_cache', 'recalculated_cache_mismatch'))
               else 'recalculated_cache_mismatch' if mism else 'verified_against_cache' if counts['verified_against_cache'] and not counts['recalculated_no_cache']
               else 'recalculated_no_cache')
    return {'status': 'succeeded', 'results': {'verification': overall, 'counts': counts, 'mismatches': mism[:100], 'mismatch_count': len(mism),
                                               'issues': issues, 'engine_ms': int((time.perf_counter() - t0) * 1000),
                                               'engine': params.get('engine_version')}}


# ------------------------------------------------------------------ scenarios
def _patch_set(params):
    return params.get('patch_values') or {}, params.get('patch_formulas') or {}


def scenario_batch(params, ctx, workdir):
    _verify_source(ctx)
    pv, pf = _patch_set(params)
    scs = [{'id': sc['id'], 'values': {**pv, **sc['inputs']}, 'formulas': pf} for sc in params['scenarios']]
    t0 = time.perf_counter()
    res = engine.recalc(Path(ctx['source_path']), scs, params['outputs'], workdir, time.time() + params['timeout_s'])
    base = params.get('baseline_outputs') or {}
    out = []
    for sc, r in zip(params['scenarios'], res):
        row = {'id': sc['id'], 'inputs': sc['inputs'], 'status': r['status']}
        if r['status'] == 'ok':
            vals = {k: (str(v) if is_error(v) else v) for k, v in r['values'].items()}
            row['outputs'] = vals
            row['errors'] = {k: v for k, v in vals.items() if is_error(v)}
            row['deltas'] = {k: vals[k] - base[k] for k in vals if _num(vals.get(k)) and _num(base.get(k))}
            row['missing_outputs'] = r.get('missing_outputs', [])
            row['verification'] = 'recalculated_no_cache'      # scenario values have no saved reference to compare against
        else:
            row['error'] = r['error']
        out.append(row)
    ok = sum(1 for r in out if r['status'] == 'ok' and not r.get('errors'))
    status = 'succeeded' if ok == len(out) else ('partial' if ok else 'partial' if any(r['status'] == 'ok' for r in out) else 'failed_engine')
    if status == 'failed_engine':
        return {'status': 'failed_engine', 'error': out[0].get('error')}
    return {'status': status, 'results': {'scenarios': out, 'baseline_outputs': base, 'view': params.get('view'),
                                          'applied_corrections': params.get('correction_ids', []), 'engine_ms': int((time.perf_counter() - t0) * 1000)}}


def correction_compare(params, ctx, workdir):
    pv, pf = _patch_set(params)
    p = dict(params, patch_values={}, patch_formulas={},
             scenarios=[{'id': 'original', 'inputs': params.get('inputs', {})}])
    orig = scenario_batch(p, ctx, workdir)
    p2 = dict(params, scenarios=[{'id': 'corrected', 'inputs': params.get('inputs', {})}])
    corr = scenario_batch(p2, ctx, workdir)
    if orig['status'] == 'failed_engine' or corr['status'] == 'failed_engine':
        return {'status': 'failed_engine', 'error': (orig.get('error') or corr.get('error'))}
    o, c = orig['results']['scenarios'][0], corr['results']['scenarios'][0]
    impact = {k: {'original': o.get('outputs', {}).get(k), 'corrected': c.get('outputs', {}).get(k),
                  'delta': (c['outputs'][k] - o['outputs'][k]) if _num(o.get('outputs', {}).get(k)) and _num(c.get('outputs', {}).get(k)) else None}
              for k in params['outputs']}
    st = 'succeeded' if o['status'] == c['status'] == 'ok' and not (o.get('errors') or c.get('errors')) else 'partial'
    return {'status': st, 'results': {'original': o, 'corrected': c, 'impact': impact, 'applied_corrections': params.get('correction_ids', []),
                                      'preview_of_unapproved_group': params.get('preview_of_unapproved_group'),
                                      'remaining_warnings': params.get('remaining_warnings', [])}}


# ------------------------------------------------------------------ goal seek (adaptive, bounded)
def goal_seek(params, ctx, workdir):
    """Find input values where output == target on [lower, upper] using actual recalculated outputs.

    1) initial grid; 2) adaptive refinement (bounded) of intervals that are non-monotonic, contain invalid values or a
    suspicious jump, to look for narrow sign changes; 3) bracket refinement (interpolation + subdivision) for up to 5
    brackets. Reports every solution found, the lowest one, discontinuities and the search limits. It does NOT prove that
    no other root exists: roots narrower than the sampling resolution can be missed.
    """
    _verify_source(ctx)
    pv, pf = _patch_set(params)
    inp, outk, target = params['input'], params['output'], float(params['target'])
    lo, hi, tol = float(params['lower']), float(params['upper']), float(params['tolerance'])
    max_it = int(params['max_iterations']); deadline = time.time() + float(params['timeout_s'])
    grid_n = int(params.get('grid_points', 9))
    evals: dict[float, float | None] = {}; n = 0; t0 = time.perf_counter(); notes = []

    def run(xs):
        nonlocal n
        xs = [x for x in dict.fromkeys(xs) if x not in evals and lo <= x <= hi][: max(0, max_it - n)]
        if not xs or time.time() >= deadline: return
        res = engine.recalc(Path(ctx['source_path']), [{'id': f'{i}', 'values': {**pv, inp: x}, 'formulas': pf} for i, x in enumerate(xs)],
                            [outk], workdir, deadline)
        for x, r in zip(xs, res):
            y = r.get('values', {}).get(outk) if r['status'] == 'ok' else None
            evals[x] = float(y) if _num(y) else None
        n += len(xs)

    def pts():
        return sorted(evals.items())

    run([lo + (hi - lo) * i / (grid_n - 1) for i in range(grid_n)])
    # adaptive exploration (at most 3 rounds)
    for _ in range(3):
        P = pts(); extra = []
        valid = [(x, y) for x, y in P if y is not None]
        dys = sorted(abs(b[1] - a[1]) for a, b in zip(valid, valid[1:]))
        med = dys[len(dys) // 2] if dys else 0
        span = (max(y for _, y in valid) - min(y for _, y in valid)) if valid else 0
        flagged = set()
        for i, ((x0, y0), (x1, y1)) in enumerate(zip(P, P[1:])):
            if (y0 is None) != (y1 is None): flagged.add((i, 'invalid'))
            elif y0 is not None and y1 is not None and med and abs(y1 - y0) > 6 * med: flagged.add((i, 'jump'))
        # turning points that approach the target: a local min (target below) or max (target above) close to the target
        for i in range(1, len(valid) - 1):
            (xa, ya), (xb, yb), (xc, yc) = valid[i - 1], valid[i], valid[i + 1]
            is_min, is_max = yb <= ya and yb <= yc, yb >= ya and yb >= yc
            if (is_min and yb > target or is_max and yb < target) and span and abs(yb - target) <= 0.25 * span:
                j = next(k for k, (x, _) in enumerate(P) if x == xb)
                flagged.update({(j - 1, 'turning'), (j, 'turning')})
        for i, reason in sorted(flagged):
            if 0 <= i < len(P) - 1:
                (x0, _), (x1, _) = P[i], P[i + 1]
                extra += [x0 + (x1 - x0) * j / 4 for j in (1, 2, 3)]
                notes.append(f'{reason} between {x0:.6g} and {x1:.6g}')
        if not extra or n >= max_it: break
        run(extra)
    P = [(x, y) for x, y in pts() if y is not None]
    if len(P) < 2:
        return _gs(params, 'not_computable', evals, n, t0, lo, hi, tol, grid_n, notes, note='the output was not a finite number across the interval')
    ys = [y for _, y in P]
    monotonic = all(b >= a for a, b in zip(ys, ys[1:])) or all(b <= a for a, b in zip(ys, ys[1:]))
    dys = sorted(abs(b - a) for a, b in zip(ys, ys[1:])); med = dys[len(dys) // 2] if dys else 0
    brackets = [(a, b) for (a, fa), (b, fb) in zip(P, P[1:]) if (fa - target) * (fb - target) <= 0]
    if not brackets:
        return _gs(params, 'unreachable', evals, n, t0, lo, hi, tol, grid_n, notes, achieved_range=[min(ys), max(ys)], monotonic_on_grid=monotonic,
                   note=f'target {target} is outside the output range {min(ys):.6g}..{max(ys):.6g} found on the interval')
    solutions, discontinuities = [], []
    for a, b in brackets[:5]:
        w0, found = b - a, False
        while n < max_it and time.time() < deadline:
            fa, fb = evals[a] - target, evals[b] - target
            if abs(fa) <= tol: solutions.append(a); break
            if abs(fb) <= tol: solutions.append(b); break
            if b - a < 1e-12 * max(1, abs(a)):
                discontinuities.append({'at': a, 'left': evals[a], 'right': evals[b]}); break
            xi = a - fa * (b - a) / (fb - fa) if fb != fa else (a + b) / 2
            run([xi] + [a + (b - a) * j / 5 for j in (1, 2, 3, 4)])
            seg = sorted((x, y) for x, y in evals.items() if y is not None and a <= x <= b)
            hit = [x for x, y in seg if abs(y - target) <= tol]
            if hit: solutions.append(min(hit, key=lambda x: abs(evals[x] - target))); break
            nb = [(p, q) for (p, fp), (q, fq) in zip(seg, seg[1:]) if (fp - target) * (fq - target) <= 0]
            if not nb: break
            a, b = nb[0]
            if med and abs(evals[b] - evals[a]) > 6 * med and b - a < (hi - lo) * 1e-4:
                discontinuities.append({'between': [a, b], 'left': evals[a], 'right': evals[b]}); break
        if not (solutions and a <= solutions[-1] <= b) and (b - a) < 1e-3 * w0 and min(abs(evals[a] - target), abs(evals[b] - target)) > 100 * tol \
                and not any(d.get('between') == [a, b] or d.get('at') == a for d in discontinuities):
            discontinuities.append({'between': [a, b], 'left': evals[a], 'right': evals[b],
                                    'note': 'output jumps across the target without reaching it: likely a discontinuity, not a root'})
    solutions = sorted(set(solutions))
    common = dict(monotonic_on_grid=monotonic, brackets_found=len(brackets), discontinuities=discontinuities,
                  solutions=[{'input': x, 'output': evals[x], 'residual': evals[x] - target} for x in solutions])
    if not solutions:
        best = min(((x, y) for x, y in evals.items() if y is not None), key=lambda p: abs(p[1] - target))
        return _gs(params, 'not_converged', evals, n, t0, lo, hi, tol, grid_n, notes, best_input=best[0], best_output=best[1],
                   residual=best[1] - target, **common, note='iteration/time limit or a discontinuity prevented convergence')
    x = solutions[0]
    outcome = 'converged' if len(solutions) == 1 and len(brackets) <= 1 else 'multiple_solutions'
    return _gs(params, outcome, evals, n, t0, lo, hi, tol, grid_n, notes, solution=x, achieved=evals[x], residual=evals[x] - target,
               lowest_solution=x, **common,
               note=None if outcome == 'converged' else f'{len(solutions)} solution(s) found from {len(brackets)} bracket(s); the lowest is reported. '
                    'This is the lowest DISCOVERED solution, not a proven global minimum.')


def _gs(params, outcome, evals, n, t0, lo, hi, tol, grid_n, notes, **kw):
    pts = sorted(evals.items())
    return {'status': 'succeeded' if outcome in ('converged', 'unreachable') else 'partial', 'results': {
        'outcome': outcome, 'input': params['input'], 'output': params['output'], 'target': float(params['target']),
        'search_domain': [lo, hi], 'bounds': [lo, hi], 'tolerance': tol, 'grid_points': grid_n, 'iterations': n,
        'engine_ms': int((time.perf_counter() - t0) * 1000), 'evaluations': pts[:300], 'invalid_points': [x for x, y in pts if y is None][:50],
        'exploration_notes': notes[:30], 'view': params.get('view'), 'applied_corrections': params.get('correction_ids', []),
        'limitations': f'Sampling resolution about {(hi - lo) / max(1, grid_n - 1):.4g} on the initial grid, refined adaptively; roots narrower than '
                       'the sampled spacing can be missed. Results come from actual recalculations.', **kw}}


# ------------------------------------------------------------------ semantic analysis
def semantic_analysis(params, ctx, workdir):
    import json as _json
    from app.semantic.discovery import Discovery
    from app.semantic import methodology, notes as notes_mod
    _verify_source(ctx)
    s = _load_structure(ctx)
    d = Path(ctx['analysis_dir'])
    issues = _json.loads((d / 'issues.json').read_text()) if (d / 'issues.json').exists() else []
    fresh = _json.loads((d / 'baseline.json').read_text())['fresh'] if (d / 'baseline.json').exists() else {}
    t0 = time.perf_counter(); g = Graph(s)
    sem = Discovery(s, g, issues, fresh, ctx['source_id']).run(params.get('decisions') or {})
    hx = health.Ctx(s, g, ctx['source_id'])
    sem['note_claims'] = notes_mod.extract_claims(s, hx)
    sem['note_findings'] = notes_mod.evaluate(sem['note_claims'], sem, fresh, params.get('goal_seek_history') or [], ctx['source_id'])
    sem['methodology_findings'], sem['methodology_not_assessed'] = methodology.review(s, g, sem, ctx['source_id'])
    sem['deterministic_ms'] = int((time.perf_counter() - t0) * 1000)
    if params.get('use_llm'):
        from app.llm import LLMError, ProviderConfig, build_provider
        from app.llm.capabilities import apply_to_adapter
        from app.llm.types import Capabilities
        from app.semantic import llm_review
        sec = ctx.get('secrets') or {}                       # in-memory only (never in the run snapshot)
        if not sec.get('llm_config'):
            rv = {'applied': False, 'error': {'code': 'LLM_UNAVAILABLE', 'message': 'The AI configuration was not available to this run '
                                                                                   '(e.g. the server restarted); deterministic mapping only.'}}
        else:
            try:
                provider = build_provider(ProviderConfig(**sec['llm_config']))
                if sec.get('llm_caps'): apply_to_adapter(provider, Capabilities.model_validate(sec['llm_caps']))
                rv = llm_review.review(provider, s, sem, sec.get('llm_pricing'))
                provider.close()
            except LLMError as e:
                rv = {'applied': False, 'error': {'code': e.code, 'message': e.message}}
        sem = llm_review.merge(s, sem, rv)
    else:
        sem['ai_review'] = {'applied': False, 'reason': 'AI review not requested or no credentials; deterministic mapping only'}
    sem['baseline_used'] = bool(fresh)
    (d / 'semantic.json').write_text(_json.dumps(sem, default=str))
    return {'status': 'succeeded', 'results': sem}
