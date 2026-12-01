"""Phase 4 robustness: AI review cannot override deterministic evidence, bounded LLM context, agent budgets and deadlines,
concurrent semantic runs. Mocked providers here test APPLICATION CONTROLS only, never semantic accuracy."""
import json, time, uuid
from pathlib import Path

import pytest

from app.agent import tools as T
from app.agent.loop import run_agent
from app.llm import ChatResponse, LLMError, MockProvider, Usage
from app.semantic import llm_review
from tests import semantic_fixtures as F
from tests.conftest import create_project, upload
from tests.test_agent import calc, call, needs_lo, prepare, say, tu, user  # noqa: F401  (fixture re-export)
from tests.test_semantic import analyse
from tests.test_workbook_api import wait

ROOT = Path(__file__).resolve().parents[2]


def _json(obj):
    return {'text': json.dumps(obj), 'structured': obj}


# ------------------------------------------------------------------ AI semantic review: validated, can only add doubt
def test_ai_review_cannot_promote_or_invent(tmp_path):
    p = tmp_path / 'g.xlsx'; F.build(p, generic_irr=True)
    s, g, sid, iss, sem = analyse(p)
    assert sem['concepts']['equity_irr']['status'] == 'needs_confirmation' and sem['concepts']['tariff']['status'] == 'auto_resolved'
    review = {'overview': 'A solar project model.',
              'sheet_roles': [{'sheet': 'Inputs', 'role': 'assumptions'}, {'sheet': 'Ghost', 'role': 'made up'}, {'bad': 1}],
              'concepts': [{'concept': 'equity_irr', 'choice': 'Summary!C5', 'reason': 'equity cash flow row'},      # agrees: must NOT auto-confirm
                           {'concept': 'tariff', 'choice': 'Inputs!C99', 'reason': 'hallucinated cell'},            # not a candidate: rejected
                           {'concept': 'cuf', 'choice': 'none', 'reason': 'disagree'},                               # disagreement: downgrade
                           'garbage'],
              'custom_concepts': [{'cell': 'Inputs!C4', 'name': 'Capacity'}, {'cell': 'Nowhere!A1', 'name': 'ghost'}]}
    mock = MockProvider([_json(review)])
    rv = llm_review.review(mock, s, sem)
    assert rv['applied'] is True
    out = llm_review.merge(s, json.loads(json.dumps(sem)), rv)
    c = out['concepts']
    assert c['equity_irr']['status'] == 'needs_confirmation' and c['equity_irr']['ai_opinion']['choice'] == 'Summary!C5'
    assert c['tariff']['status'] == 'auto_resolved' and c['tariff']['ai_opinion']['choice'] is None
    assert c['cuf']['status'] == 'needs_confirmation' and 'ai_disagrees' in c['cuf']['reasons']
    assert [r['sheet'] for r in out['sheet_roles_ai']] == ['Inputs']
    assert [x['cell'] for x in out['custom_concepts_ai']] == ['Inputs!C4']
    assert {r.get('choice') or r.get('cell') for r in out['ai_review']['rejected_suggestions']} == {'Inputs!C99', 'Nowhere!A1'}
    sent = mock.calls[0]['messages'][0]['text']
    assert sent.startswith('<workbook_data>') and '</workbook_data>' in sent                                       # workbook text fenced as data


def test_ai_review_malformed_output_and_provider_failure(tmp_path):
    p = tmp_path / 'g.xlsx'; F.build(p)
    s, g, sid, iss, sem = analyse(p)
    bad = llm_review.review(MockProvider([{'text': '{not json', 'structured': None}]), s, sem)
    assert bad['applied'] is False and bad['error']['code'] == 'LLM_INVALID_OUTPUT'
    down = llm_review.review(MockProvider([LLMError('LLM_UNAVAILABLE', 'down')] * 3), s, sem)
    assert down['applied'] is False and down['error']['code'] == 'LLM_UNAVAILABLE'
    merged = llm_review.merge(s, json.loads(json.dumps(sem)), down)
    assert {k: v['status'] for k, v in merged['concepts'].items()} == {k: v['status'] for k, v in sem['concepts'].items()}   # unchanged


def test_ai_context_is_bounded_valid_json_on_large_workbook():
    big = ROOT / 'spikes/phase-1/fixtures/generated/W11_scale.xlsx'
    s, g, sid, iss, sem = analyse(big)
    ctx = llm_review.build_context(s, sem)
    assert len(ctx) <= llm_review.MAX_CONTEXT_CHARS
    json.loads(ctx)                                                                                                # never cut mid-JSON
    sem2 = json.loads(json.dumps(sem)); sem2['custom_concepts'] = [{'cell': f'X!A{i}', 'label': 'L' * 2000, 'value': i, 'unit_text': None} for i in range(60)]
    sem2['sheet_roles'] = sem2['sheet_roles'] * 200
    tight = llm_review.build_context(s, sem2)
    assert len(tight) <= llm_review.MAX_CONTEXT_CHARS and json.loads(tight).get('truncated') is True


# ------------------------------------------------------------------ agent budgets and deadlines (direct loop, mocked provider)
def _ctx(c, pid, sid, deadline):
    p = c.get(f'/api/projects/{pid}').json(); sha = next(x['document']['sha256'] for x in p['sources'] if x['document']['id'] == sid)
    uid = c.get('/api/auth/me').json()['id']
    return T.ToolContext(user_id=uid, project_id=pid, source_id=sid, sha256=sha, runs=c.app.state.runs, agent_run_id=str(uuid.uuid4()), deadline=deadline)


def test_cost_budget_stops_the_loop(user, tmp_path):
    c = user; pid, sid, base = prepare(c, tmp_path)
    first = call(tu('get_workbook_summary', {})); first.usage = Usage(700_000, 10)  # > token budget (600k) and > $2 at opus pricing
    mock = MockProvider([first, say('should never be reached')], model='claude-opus-5-5', provider_id='anthropic')
    out = run_agent(str(uuid.uuid4()), mock, _ctx(c, pid, sid, time.time() + 60), 'Summarise the model', [])
    ex = out['execution']
    assert ex['status'] == 'partial' and any('LLM_BUDGET_EXCEEDED' in e for e in ex['errors']) and ex['answer'] is None
    assert len(mock.calls) == 1 and ex['estimated_cost_usd'] > 2.0


def test_deadline_yields_partial_without_fabricated_answer(user, tmp_path):
    c = user; pid, sid, base = prepare(c, tmp_path)
    mock = MockProvider([say('IRR is 12.3%')])
    out = run_agent(str(uuid.uuid4()), mock, _ctx(c, pid, sid, time.time() - 1), 'What is the IRR?', [])
    assert out['execution']['status'] == 'partial' and out['execution']['answer'] is None and len(mock.calls) == 0
    assert 'agent time limit reached' in out['execution']['errors']


def test_max_tokens_truncation_is_partial(user, tmp_path):
    c = user; pid, sid, base = prepare(c, tmp_path)
    mock = MockProvider([{'text': 'The model has three sheets and', 'finish': 'length'}])
    ex = run_agent(str(uuid.uuid4()), mock, _ctx(c, pid, sid, time.time() + 60), 'Explain the model', [])['execution']
    assert ex['status'] == 'partial' and 'answer truncated at max_tokens' in ex['errors']


def test_refusal_is_failed_not_answered(user, tmp_path):
    c = user; pid, sid, base = prepare(c, tmp_path)
    mock = MockProvider([{'text': '', 'finish': 'refusal'}])
    ex = run_agent(str(uuid.uuid4()), mock, _ctx(c, pid, sid, time.time() + 60), 'Explain the model', [])['execution']
    assert ex['status'] == 'failed' and ex['answer'] is None


# ------------------------------------------------------------------ concurrent semantic analyses on one source
def test_concurrent_semantic_runs_leave_consistent_state(user, tmp_path):
    c = user; p = tmp_path / 'm.xlsx'; F.build(p, generic_irr=True)
    pid = create_project(c)['id']; sid = upload(c, pid, 'm.xlsx', p.read_bytes()).json()['document']['id']
    base = f'/api/projects/{pid}/workbooks/{sid}'
    assert wait(c, pid, c.post(f'{base}/analysis').json()['id'])['status'] == 'succeeded'
    ids = [c.post(f'{base}/semantic', json={'force': True}).json()['id'] for _ in range(3)]
    assert all(wait(c, pid, i, 120)['status'] == 'succeeded' for i in ids)
    sem = c.get(f'{base}/semantic').json()
    assert sem['status'] == 'analyzed' and sem['run_id'] in ids and len(sem['concepts']) == 28
    assert c.post(f'{base}/semantic/concepts/equity_irr', json={'action': 'confirm', 'cell': 'Summary!C5'}).status_code == 200
    again = wait(c, pid, c.post(f'{base}/semantic', json={'force': True}).json()['id'], 120)
    assert again['results']['concepts']['equity_irr']['status'] == 'confirmed'                         # user decisions survive reruns
    w = c.get(base).json()
    assert w['mappings']['outputs']['Summary!C5']['status'] == 'confirmed'


# ------------------------------------------------------------------ tool output contract
def test_tool_output_contract():
    import math as _m
    with pytest.raises(T.ToolError) as e: T.validate_output('get_workbook_summary', ['not', 'an', 'object'])
    assert e.value.code == 'TOOL_OUTPUT_INVALID'
    with pytest.raises(T.ToolError): T.validate_output('run_financial_scenario', {'outputs': {'Summary!C5': 0.1}})      # no run reference
    with pytest.raises(T.ToolError): T.validate_output('propose_correction', {'group_id': 'g', 'status': 'approved'})  # agent can't approve
    r = T.validate_output('find_target_value', {'run_id': 'r1', 'solution': float('nan'), 'evals': [1.0, _m.inf]})
    assert r['solution'] is None and r['evals'] == [1.0, None] and set(r['non_finite_values_removed']) == {'.solution', '.evals[1]'}
    big = T.validate_output('inspect_range', {'sheet': 'S', 'cells': [{'cell': f'A{i}', 'v': i * 1.5} for i in range(5000)]})
    assert big['truncated'] is True and big['items_omitted'] > 0 and isinstance(big['cells'][0]['v'], float)            # typed values survive
    assert len(json.dumps(big)) <= T.MAX_RESULT_CHARS


def test_agent_run_cancellation(user, tmp_path):
    import threading
    c = user; pid, sid, base = prepare(c, tmp_path)
    gate, entered = threading.Event(), threading.Event()
    def slow(messages):
        entered.set(); gate.wait(10)
        return say('Late answer: equity IRR is 12.5%.')
    mock = MockProvider([call(tu('get_workbook_summary', {})), slow])
    c.app.state.llm_provider_factory = lambda uid=None: mock
    rid = c.post(f'{base}/agent', json={'question': 'Summarise', 'use_history': False}).json()['id']
    assert entered.wait(20)
    r = c.post(f'/api/projects/{pid}/runs/{rid}/cancel')
    assert r.status_code == 200
    gate.set()
    run = wait(c, pid, rid, 30)
    assert run['status'] == 'cancelled' and run['results']['execution']['answer'] is None
    assert run['results']['execution']['tool_calls'][0]['status'] == 'ok'
    assert c.post(f'/api/projects/{pid}/runs/{rid}/cancel').status_code == 409                       # already finished
    sem_run = c.get(f'/api/projects/{pid}/runs').json()
    other = next(x for x in sem_run if x['type'] != 'agent')
    assert c.post(f'/api/projects/{pid}/runs/{other["id"]}/cancel').status_code == 409                # calculations are not cancellable


def test_late_semantic_results_never_overwrite_newer_results_or_user_decisions(user, tmp_path):
    """Regression: a semantic run finishing late (or after a user decision) must not lose the decision or replace newer results."""
    import datetime as dt
    from types import SimpleNamespace
    from app.workbook import kb
    c = user; p = tmp_path / 'm.xlsx'; F.build(p, generic_irr=True)
    pid = create_project(c)['id']; sid = upload(c, pid, 'm.xlsx', p.read_bytes()).json()['document']['id']
    base = f'/api/projects/{pid}/workbooks/{sid}'
    wait(c, pid, c.post(f'{base}/analysis').json()['id'])
    first = wait(c, pid, c.post(f'{base}/semantic', json={}).json()['id'])
    stale_results = json.loads(json.dumps(first['results']))                    # equity_irr: needs_confirmation in these results
    assert stale_results['concepts']['equity_irr']['status'] == 'needs_confirmation'
    assert c.post(f'{base}/semantic/concepts/equity_irr', json={'action': 'confirm', 'cell': 'Summary!C5'}).status_code == 200
    snap = {'source': {'source_id': sid}, 'params': {'decisions': {}}}
    current = c.get(f'{base}/semantic').json()
    older = SimpleNamespace(id='old-run', project_id=pid, created_at=dt.datetime(2000, 1, 1))
    kb.on_semantic(older, snap, stale_results)                                   # older run lands late
    after = c.get(f'{base}/semantic').json()
    assert after['run_id'] == current['run_id'] and after['concepts']['equity_irr']['status'] == 'confirmed'
    newer = SimpleNamespace(id='new-run', project_id=pid, created_at=dt.datetime(2100, 1, 1))
    kb.on_semantic(newer, snap, stale_results)                                   # newer run computed before the decision
    after = c.get(f'{base}/semantic').json()
    assert after['run_id'] == 'new-run' and after['concepts']['equity_irr']['status'] == 'confirmed'      # decision re-applied
    assert after['concepts']['equity_irr']['selected']['cell'] == 'Summary!C5'
    assert c.get(base).json()['mappings']['outputs']['Summary!C5']['status'] == 'confirmed'


def test_results_are_persisted_before_run_reports_success(user, tmp_path, monkeypatch):
    import time as _t
    from app.workbook import kb
    real = kb.HOOKS['semantic_analysis']
    monkeypatch.setitem(kb.HOOKS, 'semantic_analysis', lambda *a: (_t.sleep(1.0), real(*a)))   # slow knowledge-base write
    c = user; p = tmp_path / 'm.xlsx'; F.build(p)
    pid = create_project(c)['id']; sid = upload(c, pid, 'm.xlsx', p.read_bytes()).json()['document']['id']
    base = f'/api/projects/{pid}/workbooks/{sid}'
    wait(c, pid, c.post(f'{base}/analysis').json()['id'])
    rid = c.post(f'{base}/semantic', json={}).json()['id']
    for _ in range(400):
        r = c.get(f'/api/projects/{pid}/runs/{rid}').json()
        if r['status'] not in ('pending', 'running'): break
        _t.sleep(0.05)
    assert r['status'] == 'succeeded' and c.get(f'{base}/semantic').json().get('run_id') == rid     # visible the moment it succeeds


def test_grounding_accepts_formula_literals_but_not_free_text():
    from app.agent.loop import ungrounded_numbers
    ev = [{'cell': 'CashFlow!D4', 'formula': '=Inputs!$C$4*Inputs!$C$6*8760*(1-Inputs!$C$7)^(D2-1)/1000', 'label': 'IRR 55% (note)'}]
    assert ungrounded_numbers('Generation uses 8,760 hours per year and divides by 1000 to get MU.', ev, 'q') == []
    assert ungrounded_numbers('The equity IRR is 55%.', ev, 'q') == ['55%']                 # numbers in labels/notes are not evidence
    assert ungrounded_numbers('Uses 12.0', [{'formula': 'not a formula 12.0'}], 'q') == ['12.0']   # only real formulas ("=...")


@needs_lo
def test_goal_seek_target_units_guard_and_findings_totals(calc, tmp_path):
    from app.agent import tools as TT
    c = calc; pid, sid, base = prepare(c, tmp_path, baseline=True, generic_irr=True)
    c.post(f'{base}/semantic/concepts/equity_irr', json={'action': 'confirm', 'cell': 'Summary!C5'})
    ctx = _ctx(c, pid, sid, time.time() + 60)
    st, args, res = TT.execute(ctx, 'find_target_value', {'input': 'tariff', 'output': 'equity_irr', 'target': 14, 'lower': 1, 'upper': 8})
    assert st == 'error' and res['code'] == 'UNIT_AMBIGUOUS' and 'target=0.14' in res['message']        # 14 is not 14% for a fraction cell
    # findings: a severity filter can no longer hide the existence of other (including confirmed) findings
    import openpyxl
    st, _, full = TT.execute(ctx, 'get_model_health_findings', {})
    st2, _, filt = TT.execute(ctx, 'get_model_health_findings', {'severity': 'info'})
    assert full['all_findings_totals'] == filt['all_findings_totals'] and full['all_findings_totals']['total'] >= 1
    if filt['total'] < full['total']: assert 'filter_note' in filt and 'Call without filters' in filt['filter_note']


@needs_lo
def test_sensitivity_skips_inputs_that_cannot_be_varied(calc, tmp_path):
    from app.agent import tools as TT
    c = calc; pid, sid, base = prepare(c, tmp_path, baseline=True)
    ctx = _ctx(c, pid, sid, time.time() + 60)
    st, _, res = TT.execute(ctx, 'run_sensitivity', {'inputs': ['capex_total', 'Inputs!Z99'], 'output': 'equity_irr'})
    assert st == 'error' and res['code'] == 'INVALID_REQUEST' and len(res['details']['skipped_inputs']) == 2   # nothing variable: explicit error
    assert 'formula' in res['details']['skipped_inputs'][0]['reason']

    st, _, ok = TT.execute(ctx, 'run_sensitivity', {'inputs': ['tariff', 'capex_total'], 'output': 'equity_irr'})
    assert st == 'ok' and [r['input'] for r in ok['ranking']] == ['Inputs!C5'] and ok['skipped_inputs'][0]['input'] == 'capex_total'
    assert 'covers only the 1 inputs' in ok['coverage_note']
    st, _, gs = TT.execute(ctx, 'find_target_value', {'input': 'tariff', 'output': 'equity_irr', 'target': 0.14, 'lower': 1, 'upper': 8})
    assert st == 'ok' and gs['target'] == pytest.approx(0.14) and gs['outcome'] == 'converged'          # as-stored target accepted
    st, _, bad = TT.execute(ctx, 'find_target_value', {'input': 'tariff', 'output': 'equity_irr', 'target': 0.14, 'lower': 1, 'upper': 8,
                                                       'target_representation': 'percent_points'})
    assert st == 'rejected'                                                                              # no units switch to misuse


def test_label_search_uses_catalog_synonyms(user, tmp_path):
    from app.agent import tools as TT
    c = user; pid, sid, base = prepare(c, tmp_path)
    st, _, res = TT.execute(_ctx(c, pid, sid, time.time() + 60), 'search_workbook_labels', {'query': 'opex'})
    labels = {m['label']: m['matched_via'] for m in res['matches']}
    assert st == 'ok' and labels.get('O&M expense') == 'synonym:opex_year1' and 'O&M cost (year 1)' in labels
    st, _, res = TT.execute(_ctx(c, pid, sid, time.time() + 60), 'search_workbook_labels', {'query': 'Insurance'})
    assert [m['matched_via'] for m in res['matches']][0] == 'text'


def test_metrics_never_expose_unconfirmed_recommendations(user, tmp_path):
    """Regression (found by the live browser test): an ambiguous concept must not carry a cell/value a model could report."""
    from app.agent import tools as TT
    c = user; pid, sid, base = prepare(c, tmp_path, generic_irr=True)
    ctx = _ctx(c, pid, sid, time.time() + 60)
    st, _, res = TT.execute(ctx, 'get_financial_metrics', {})
    eq = next(m for m in res['metrics'] if m['concept'] == 'equity_irr')
    assert st == 'ok' and eq['status'] == 'needs_confirmation' and eq['cell'] is None and eq['fresh_value'] is None
    assert {x['cell'] for x in eq['candidates']} >= {'Summary!C4', 'Summary!C5'} and 'CLARIFICATION NEEDED' in eq['instruction']
    c.post(f'{base}/semantic/concepts/equity_irr', json={'action': 'confirm', 'cell': 'Summary!C5'})
    st, _, res = TT.execute(ctx, 'get_financial_metrics', {})
    eq = next(m for m in res['metrics'] if m['concept'] == 'equity_irr')
    assert eq['status'] == 'confirmed' and eq['cell'] == 'Summary!C5'                             # confirmed -> real cell returned


def test_placeholder_correction_patches_get_actionable_rejection(user, tmp_path):
    from app.agent import tools as TT
    c = user; pid, sid, base = prepare(c, tmp_path)
    ctx = _ctx(c, pid, sid, time.time() + 60)
    st, _, res = TT.execute(ctx, 'propose_correction', {'title': 'Link insurance', 'explanation': 'connect it', 'patches': [
        {'cell': 'Inputs!C11', 'kind': 'formula', 'proposed': '<link insurance into opex>', 'expected_original': '<unused input>'}]})
    assert st == 'error' and res['code'] == 'INVALID_ARGUMENTS' and 'nothing was stored' in res['message']
    d = res['details']['patches'][0]
    assert d['current_content'] == 0.002 and len(d['problems']) == 2 and 'inspect_cell' in d['hint']
    assert c.get(base).json().get('correction_groups') in (None, [])


def test_application_error_numbers_count_as_evidence():
    from app.agent.loop import ungrounded_numbers
    assert ungrounded_numbers('The tool allows at most 200 cells per call.', [{'application_message_numbers': [200.0]}], 'q') == []


def test_error_detail_numbers_are_evidence_but_detail_text_is_not():
    from app.agent.loop import ungrounded_numbers
    ev = [{'error_details': {'candidates': [{'cell': 'Summary!C4', 'value': 0.153076530280298, 'label': 'IRR 55%'}]}}]
    assert ungrounded_numbers('Candidate Summary!C4 = 0.153076530280298', ev, 'q') == []
    assert ungrounded_numbers('It is 55%', ev, 'q') == ['55%']
    assert ungrounded_numbers('equity IRR at -10% is lower', [{'down_pct': -10.0}], 'use a plus/minus 10% variation') == []
