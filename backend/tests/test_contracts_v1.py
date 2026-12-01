"""Self-test for the v1 contracts: valid examples parse, invariants reject invalid ones, JSON Schema exports."""
import json, sys, uuid
from datetime import datetime, date
from pathlib import Path
from pydantic import ValidationError
import app.contracts.models as m

U = uuid.uuid4
src = U(); proj = U(); user = U()
ref = m.SourceReference(source_id=src, ref_type='cell', sheet='Any Sheet', cell='B7', excerpt='9.25', extractor='structural-parser@1')
checks = []


def ok(name, fn):
    try: fn(); checks.append((name, True, ''))
    except Exception as e: checks.append((name, False, str(e)[:120]))


def rejects(name, fn):
    try: fn(); checks.append((name, False, 'accepted invalid input'))
    except ValidationError: checks.append((name, True, ''))


ok('assumption with percent-points normalisation', lambda: m.FinancialAssumption(
    id='a1', concept='interest_rate', label='Interest rate', reference=ref, editable=True, dependents_count=25,
    value=m.Normalized[float](original=9.25, original_unit='% (whole number)', value=0.0925, unit='fraction',
                              transformation='percent-points->fraction (/100)', status='proposed', confidence=0.8)))
ok('unknown concept allowed', lambda: m.FinancialAssumption(id='a2', concept=None, label='Widget factor', reference=ref,
    editable=True, dependents_count=1, value=m.Normalized[float](original=3.0, value=3.0)))
rejects('missing value cannot carry a value', lambda: m.Normalized[float](missing=True, value=0.0))
rejects('proposed normalisation needs transformation', lambda: m.Normalized[float](original=254, value=2.54, status='proposed'))
rejects("ambiguous 'irr' concept", lambda: m.FinancialMetric(id='m', concept='irr', meaning='x', reference=ref, verification='not_computable'))
ok('equity vs project irr distinct', lambda: [m.FinancialMetric(id=c, concept=c, meaning=c, value=0.1, reference=ref, engine='lo',
    verification='verified_against_cache') for c in ('equity_irr', 'project_irr')])
rejects('conflicting requirement needs >=2 interpretations', lambda: m.TenderRequirement(
    id='auction.band_rounding', category='auction_rule', original_clause='L1 + 2%', references=[ref], validation='regex_verified',
    conflict='conflicting', interpretations=[m.Interpretation(option_id='trunc', text='truncate')],
    value=m.Normalized[float](original='2%', value=0.02)))
def _blocks():
    r = m.TenderRequirement(id='auction.band_rounding', category='auction_rule', original_clause='L1 + 2%', references=[ref],
        validation='regex_verified', conflict='conflicting', used_by_replay=True, value=m.Normalized[float](original='2%', value=0.02),
        interpretations=[m.Interpretation(option_id='trunc', text='truncate to paise', suggested=True), m.Interpretation(option_id='round', text='round')])
    assert r.blocks_replay, 'suggested interpretation must not unblock replay'
    r.interpretations[0].chosen_by = user; r.interpretations[0].chosen_at = datetime.now()
    assert not r.blocks_replay
ok('suggested interpretation never auto-applies', _blocks)
rejects('patch applied without approval', lambda: m.CorrectionPatch(id=U(), project_id=proj, reference=ref, kind='formula',
    original='=-14', proposed='=-C6*C26*(1+C27)^(I4-1)/100', reason='pattern break', status='proposed', applied=True,
    created_by=user, created_at=datetime.now()))
rejects('BID_RANGE without range', lambda: m.Recommendation(outcome='BID_RANGE', explanation='x'))
rejects('NO_BID with range', lambda: m.Recommendation(outcome='NO_BID', range_low=2.5, range_high=2.6, explanation='x'))
req = m.SimulationRequest(run_id=U(), project_id=proj, model_view='original', tariff_grid=[2.5, 2.6], bid_capacity_mw=200,
                          target_equity_irr=0.14, competitiveness_threshold=0.3)
rejects('replay result without disclosure', lambda: m.SimulationResult(run_id=req.run_id, project_id=proj, status='succeeded',
    engine='lo', input_snapshot=req, verification='verified_against_cache', duration_ms=10,
    points=[m.TariffPoint(tariff=2.5, allocations_k=12, comparable_n=13, expected_mw=185)]))
rejects('blocked run without blocking issues', lambda: m.SimulationResult(run_id=req.run_id, project_id=proj, status='blocked',
    engine='lo', input_snapshot=req, verification='not_computable', duration_ms=1))
rejects('agent with >12 tool calls', lambda: m.AgentExecution(run_id=U(), project_id=proj, user_request='q', status='succeeded',
    model='x', duration_ms=1, tool_calls=[m.ToolCall(tool='t', arguments={}, status='ok', duration_ms=1)] * 13))
rejects('extra fields forbidden', lambda: m.ApiError(code='INTERNAL', message='x', request_id='r', stacktrace='...'))
ok('auction record keeps missing ceiling explicit', lambda: m.AuctionRecord(auction_id='T1', reference=ref,
    bidder_name=m.Normalized[str](original='PAVAN URJA HOLDINGS LTD.', value='Pavan Urja Holdings', transformation='case+suffix normalisation', status='proposed'),
    tariff=m.Normalized[float](original=254, original_unit='paise/kWh', value=2.54, unit='INR/kWh', transformation='paise->INR (/100)', status='proposed'),
    bid_capacity_mw=m.Normalized[float](original=200, value=200), allocated_capacity_mw=m.Normalized[float](missing=True, missing_reason='column absent'),
    auction_date=m.Normalized[date](original='28.07.2023', value=date(2023, 7, 28), transformation='text dd.mm.yyyy->date', status='applied')))

schemas = {n: getattr(m, n).model_json_schema() for n in ('SourceDocument', 'SourceReference', 'WorkbookStructure', 'FinancialAssumption',
           'FinancialMetric', 'TenderRequirement', 'AuctionRecord', 'ValidationIssue', 'CorrectionPatch', 'SimulationRequest',
           'SimulationResult', 'AgentExecution', 'ApiError')}


def test_v1_invariants():
    failed = [(n, msg) for n, passed, msg in checks if not passed]
    assert not failed, failed
    assert len(checks) == 16 and all(s for s in schemas.values())


def test_v11_acknowledgement_never_verifies():
    assert m.is_verified('verified_against_cache')
    for v in ('acknowledged_unverified', 'recalculated_cache_mismatch', 'recalculated_no_cache', 'not_computable'):
        assert not m.is_verified(v)
    assert 'user_acknowledged' not in {v.value for v in m.Verification}


def test_v11_additions():
    assert m.CONTRACT_VERSION == '1.5.0' and 'STORAGE_UNAVAILABLE' in m.ErrorCode.__members__ and 'LLM_RATE_LIMITED' in m.ErrorCode.__members__ and m.CapabilityLevel.unassessed.value == 'unassessed'
    for c in ('INVALID_REQUEST', 'CSRF_REJECTED', 'RUN_INTERRUPTED', 'RUN_TIMEOUT', 'UNSUPPORTED_FORMAT', 'ENGINE_UNAVAILABLE'):
        assert c in m.ErrorCode.__members__
