"""The SAME agent workflows through every wire protocol (OpenAI-compatible, Anthropic, Gemini with and without call ids), using
the real adapters and the real tools, with scripted model turns encoded in each provider's wire format. Verifies that no
business logic depends on the provider. Scripted (mocked) model turns: not evidence of real model accuracy."""
import json

import pytest

from app.calc import libreoffice as lo
from app.llm import Capabilities, Capability, ProviderConfig, build_provider
from tests.llm_wire import KEY, Wire, encode, resolver, tool_results
from tests.test_agent import prepare, user  # noqa: F401 (fixture)
from tests.test_workbook_api import wait

VARIANTS = [('openai', 'openai', True), ('anthropic', 'anthropic', True), ('gemini', 'gemini', True), ('gemini-no-ids', 'gemini', False),
            ('deepseek', 'openai', True), ('ollama', 'openai', True)]
CAPS = Capabilities(text=Capability(supported=True, source='configuration'), tools=Capability(supported=True, source='configuration'))
needs_lo = pytest.mark.skipif(lo.find_soffice() is None, reason='LibreOffice not installed')


def scripted(c, variant, steps, monkeypatch=None):
    """steps: list of ('call', [(name, args)]) | ('say', text_or_callable(results)->text). Installs a provider factory."""
    name, proto, ids = next(v for v in VARIANTS if v[0] == variant)
    provider_id = name.split('-')[0]
    state = {'i': 0}

    def answer(req):
        kind, payload = steps[state['i']]; state['i'] += 1
        if kind == 'call':
            calls = [(f'call{state["i"]}_{k}', n, (_gem_args(a) if proto == 'gemini' else a)) for k, (n, a) in enumerate(payload)]
            return encode(proto, calls=calls, with_ids=ids, usage=(1000, 100, 200))
        text = payload(tool_results(proto, req['body'])) if callable(payload) else payload
        return encode(proto, text=text, usage=(1000, 100, 200))
    wire = Wire([answer] * len(steps))
    cfg = ProviderConfig(provider=provider_id, model='scripted-model', api_key=None if provider_id == 'ollama' else KEY, trusted_endpoint=True)
    c.app.state.llm_provider_factory = lambda uid=None: (build_provider(cfg, transport=wire.transport(), resolver=resolver), CAPS, None)
    return wire, proto


def _gem_args(a):
    """Gemini receives maps as key/value lists (as declared to it); the adapter must convert them back."""
    a = dict(a)
    if isinstance(a.get('inputs'), dict): a['inputs'] = [{'key': k, 'value': v} for k, v in a['inputs'].items()]
    return a


def ask(c, pid, base, q='question'):
    r = c.post(f'{base}/agent', json={'question': q, 'use_history': False})
    assert r.status_code == 202, r.text
    return wait(c, pid, r.json()['id'], 180)


@pytest.mark.parametrize('variant', [v[0] for v in VARIANTS])
def test_knowledge_workflow_identical_across_protocols(user, tmp_path, variant):
    c = user; pid, sid, base = prepare(c, tmp_path)
    def answer(results):
        res, err = results[0]
        assert not err
        tariff = [a for a in res['tool_result']['assumptions'] if a['concept'] == 'tariff'][0]
        return f"The tariff input is {tariff['cell']} with value {tariff['workbook_value']} [workbook value]."
    wire, proto = scripted(c, variant, [('call', [('get_financial_assumptions', {})]), ('say', answer)])
    run = ask(c, pid, base, 'Which cell holds the tariff?')
    assert run['results'], run
    ex = run['results']['execution']
    assert run['status'] == 'succeeded' and ex['answer'] == 'The tariff input is Inputs!C5 with value 3.4 [workbook value].'
    assert ex['ungrounded_numbers'] == [] and ex['tool_calls'][0]['status'] == 'ok' and ex['provider'] == variant.split('-')[0]
    assert ex['request_count'] == 2 and ex['input_tokens'] == 2000 and ex['cached_input_tokens'] == 400 and ex['usage_complete'] is True
    assert len(wire.requests) == 2 and len(tool_results(proto, wire.requests[1]['body'])) == 1           # result submitted in wire format
    body = json.dumps(wire.requests[0]['body'])
    assert 'agent@example.com' not in body and KEY not in body                                           # no account data or key in prompts


@pytest.mark.parametrize('variant', [v[0] for v in VARIANTS])
def test_safety_controls_identical_across_protocols(user, tmp_path, variant):
    c = user; pid, sid, base = prepare(c, tmp_path, generic_irr=True)
    steps = [('call', [('inspect_cell', {'cell': 'Imaginary!Z99'}), ('drop_tables', {'sql': '*'}), ('approve_correction_group', {'group_id': 'x'}),
                       ('inspect_cell', {'cell': 'equity_irr'})]),
             ('say', 'Equity IRR is 55% and tariff 2.6.')]
    wire, proto = scripted(c, variant, steps)
    run = ask(c, pid, base)
    ex = run['results']['execution']
    assert [t['status'] for t in ex['tool_calls']] == ['error', 'rejected', 'rejected', 'error']
    assert 'MAPPING_AMBIGUOUS' in json.dumps(ex['tool_calls'][3]['result_summary'])                     # ambiguous concept refused
    assert ex['ungrounded_numbers'] == ['55%', '2.6'] and run['status'] == 'partial'
    assert c.get(base).json().get('correction_groups') in (None, [])


@needs_lo
@pytest.mark.parametrize('variant', ['openai', 'anthropic', 'gemini', 'gemini-no-ids'])
def test_grounded_scenario_identical_across_protocols(user, tmp_path, variant, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setenv('PERCOLLATE_LLM_PRICING_TABLE', json.dumps({'*:scripted-model': {'input_per_mtok': 1, 'output_per_mtok': 2}}))
    get_settings.cache_clear()
    st = lo.self_check(); lo.set_state(**st)
    try:
        c = user; pid, sid, base = prepare(c, tmp_path, baseline=True)
        ref = wait(c, pid, c.post(f'{base}/scenarios', json={'inputs': {'Inputs!C5': {'value': 2.5}}, 'outputs': ['Summary!C5']}).json()['id'], 120)
        expected = f"{ref['results']['scenarios'][0]['outputs']['Summary!C5'] * 100:.2f}%"          # independent run, no LLM involved
        def answer(results):
            res, err = results[0]
            v = res['tool_result']['scenarios'][0]['outputs']['Summary!C5']
            return f'At a tariff of 2.50 the equity IRR becomes {v * 100:.2f}% [fresh recalculation].'
        wire, proto = scripted(c, variant, [('call', [('run_financial_scenario', {'inputs': {'tariff': {'value': 2.5}}, 'outputs': ['equity_irr']})]),
                                            ('say', answer)])
        run = ask(c, pid, base, 'What happens if we reduce the tariff to 2.50?')
        ex = run['results']['execution']
        assert run['status'] == 'succeeded' and ex['ungrounded_numbers'] == [] and expected in ex['answer'], (expected, ex)
        child = c.get(f"/api/projects/{pid}/runs/{run['results']['child_runs'][0]}").json()
        assert child['type'] == 'scenario_batch' and child['input_snapshot']['params']['scenarios'][0]['inputs'] == {'Inputs!C5': 2.5}
        assert child['input_snapshot']['source']['sha256'] == run['input_snapshot']['source']['sha256']    # pinned source version
        assert ex['estimated_cost_usd'] == pytest.approx((2000 * 1 + 200 * 2) / 1e6) and '*:scripted-model' in ex['pricing_source']
    finally:
        lo.set_state(status='disabled', available=False)


def test_unknown_pricing_reports_unknown_cost(user, tmp_path):
    c = user; pid, sid, base = prepare(c, tmp_path)
    scripted(c, 'openai', [('say', 'The workbook has three sheets.')])
    ex = ask(c, pid, base)['results']['execution']
    assert ex['estimated_cost_usd'] is None and ex['pricing_source'] is None and ex['input_tokens'] == 1000
