"""Deterministic compliance checks: a proposed bid (and the confirmed financial-model values) against the verified tender
requirements. Missing information is 'unknown', never 'passed'; checks that depend on an unresolved interpretation are 'blocked'.
"""
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP

from app.contracts.models import ComplianceCheck
from app.tender.rules import effective_value


def _ref(req):
    return [r for r in (req or {}).get('references', [])[:2] if r.get('source_id')]


def _fmt_inr(v):
    if v is None: return None
    if abs(v) >= 1e7: return f'INR {v / 1e7:,.2f} crore'
    if abs(v) >= 1e5: return f'INR {v / 1e5:,.2f} lakh'
    return f'INR {v:,.0f}'


def check(reqs: list[dict], decisions: dict, bid: dict, model: dict, profile: dict, rules: dict) -> list[dict]:
    """bid: {capacity_mw, tariff?}; model: {concept: {'value', 'cell', 'status'}} from confirmed workbook mappings;
    profile: user-entered bidder facts {net_worth_inr?}."""
    by = {r['id']: r for r in reqs}
    out = []

    def add(cid, title, req_id, status, expected, actual, comparison, explanation, affects='eligibility', actual_source=None, ev=None, av=None, unit=None, pu=None):
        out.append(ComplianceCheck(id=cid, requirement_id=req_id, title=title, status=status, expected=expected, actual=actual, comparison=comparison,
                                   explanation=explanation, affects=affects, references=_ref(by.get(req_id)), actual_source=actual_source,
                                   expected_value=ev, actual_value=av, unit=unit, per_unit_value=pu).model_dump(mode='json'))

    def val(rid):
        return effective_value(by.get(rid), decisions)

    cap = bid.get('capacity_mw'); cap_src = bid.get('capacity_source', 'bid settings')
    # ---- capacity rules
    for rid, title, op in (('min_bid_mw', 'Bid capacity at or above the minimum', '>='), ('max_bid_mw', 'Bid capacity at or below the maximum', '<='),
                           ('tender_capacity_mw', 'Bid capacity within the tendered capacity', '<=')):
        v, st = val(rid)
        if st == 'missing': add(rid, title, rid, 'unknown', None, _s(cap, 'MW'), op, 'The tender does not state this limit.'); continue
        if st == 'unresolved': add(rid, title, rid, 'blocked', _s(v, 'MW'), _s(cap, 'MW'), op, 'Depends on a conflicting statement you have not resolved.'); continue
        if cap is None: add(rid, title, rid, 'unknown', _s(v, 'MW'), None, op, 'No bid capacity set.'); continue
        ok = cap >= float(v) - 1e-9 if op == '>=' else cap <= float(v) + 1e-9
        add(rid, title, rid, 'passed' if ok else 'failed', _s(v, 'MW'), _s(cap, 'MW'), op,
            f'{cap:g} MW {"satisfies" if ok else "violates"} {op} {float(v):g} MW.', actual_source=cap_src, ev=float(v), av=float(cap), unit='MW')
    v, st = val('capacity_step_mw')
    if st == 'usable' and cap is not None:
        ok = abs(cap / float(v) - round(cap / float(v))) < 1e-9
        add('capacity_step_mw', 'Bid capacity in the required multiple', 'capacity_step_mw', 'passed' if ok else 'failed', f'multiple of {float(v):g} MW',
            _s(cap, 'MW'), 'multiple', f'{cap:g} MW is {"" if ok else "not "}a multiple of {float(v):g} MW.', actual_source=cap_src)
    elif st != 'usable':
        add('capacity_step_mw', 'Bid capacity in the required multiple', 'capacity_step_mw', 'unknown' if st == 'missing' else 'blocked', None, _s(cap, 'MW'),
            'multiple', 'The capacity multiple is not stated.' if st == 'missing' else 'Unresolved statement.')
    # ---- tariff
    t = bid.get('tariff')
    if t is not None:
        d, st = val('tariff_decimals'); mode, _ = val('tariff_precision_mode')
        if st == 'usable':
            q = Decimal(1).scaleb(-int(d)); dt = Decimal(str(t))
            eff = dt.quantize(q, ROUND_DOWN if (mode or 'truncate') == 'truncate' else ROUND_HALF_UP)
            add('tariff_decimals', 'Tariff precision', 'tariff_decimals', 'passed' if eff == dt else 'failed', f'at most {int(d)} decimals', f'{t}', 'precision',
                'Within the stated precision.' if eff == dt else f'Extra digits are {"ignored" if (mode or "truncate") == "truncate" else "rounded"}: the bid counts as {eff}.',
                affects='both')
        c, st = val('tariff_ceiling')
        if st == 'missing':
            add('tariff_ceiling', 'Tariff at or below the ceiling', 'tariff_ceiling', 'not_applicable', None, f'{t}', '<=',
                'The tender states no tariff ceiling. Any ceiling used in analysis is your assumption.', affects='both')
        elif st == 'usable':
            add('tariff_ceiling', 'Tariff at or below the ceiling', 'tariff_ceiling', 'passed' if t <= float(c) + 1e-12 else 'failed', f'≤ {float(c):g} INR/kWh', f'{t}', '<=',
                f'{t} INR/kWh {"is within" if t <= float(c) else "exceeds"} the ceiling.', affects='both')
    # ---- financial obligations sized at the bid capacity (information + exposure)
    for rid, title in (('emd_per_mw', 'Earnest money deposit at this capacity'), ('pbg_per_mw', 'Performance guarantee at this capacity'),
                       ('success_charge_per_mw', 'Success charges at this capacity')):
        v, st = val(rid)
        if st == 'unresolved':
            add(rid, title, rid, 'blocked', None, None, 'sized', 'The amount needs your confirmation (conflicting statements, AI suggestion or OCR reading) before it is used.',
                affects='both'); continue
        if st != 'usable':
            add(rid, title, rid, 'unknown', None, None, 'sized', 'The tender text available does not state this amount.', affects='both'); continue
        taxes = (by[rid].get('detail') or {}).get('plus_taxes')
        amt = float(v) * cap if cap else None
        add(rid, title, rid, 'not_applicable' if amt is None else 'passed', f'{_fmt_inr(float(v))}/MW' + (' + taxes' if taxes else ''), _fmt_inr(amt), 'sized',
            (f'{_fmt_inr(amt)} for {cap:g} MW' + (' plus applicable taxes' if taxes else '') + '.') if amt else 'Set a bid capacity to size this amount.',
            affects='returns' if rid == 'success_charge_per_mw' else 'both', ev=amt, av=amt, unit='INR total', pu=float(v))
    # ---- eligibility needing bidder facts
    v, st = val('net_worth_per_mw')
    if st == 'unresolved':
        add('net_worth', 'Bidder net worth', 'net_worth_per_mw', 'blocked', None, None, '>=', 'The net-worth requirement needs your confirmation first.')
    if st == 'usable':
        need = float(v) * cap if cap else None
        nw = profile.get('net_worth_inr')
        if nw is None:
            add('net_worth', 'Bidder net worth', 'net_worth_per_mw', 'unknown', _fmt_inr(need), None, '>=',
                'Enter the bidder\'s net worth to check this criterion; it is not in any uploaded file.', actual_source='bidder profile (not provided)', ev=need, unit='INR', pu=float(v))
        elif need is not None:
            add('net_worth', 'Bidder net worth', 'net_worth_per_mw', 'passed' if nw >= need else 'failed', _fmt_inr(need), _fmt_inr(nw), '>=',
                f'Required {_fmt_inr(float(v))}/MW × {cap:g} MW.', actual_source='bidder profile (user-entered)', ev=need, av=nw, unit='INR', pu=float(v))
    # ---- cross-source: financial model vs tender
    cuf = model.get('cuf')
    v, st = val('min_cuf_pct')
    if st == 'usable':
        if cuf and cuf.get('value') is not None:
            cv = cuf['value'] * 100 if abs(cuf['value']) <= 1.5 else cuf['value']
            add('model_cuf', 'Model CUF at or above the tender minimum', 'min_cuf_pct', 'passed' if cv >= float(v) - 1e-9 else 'failed', f'≥ {float(v):g}%', f'{cv:.4g}%', '>=',
                'The tender CUF is measured at the delivery point; check whether the model CUF is before or after losses.', affects='both',
                actual_source=f"workbook {cuf.get('cell')} ({cuf.get('status')})", ev=float(v), av=cv, unit='%')
        else:
            add('model_cuf', 'Model CUF at or above the tender minimum', 'min_cuf_pct', 'unknown', f'≥ {float(v):g}%', None, '>=',
                'The CUF input is not confirmed in the financial model.', affects='both')
    pt = model.get('ppa_term')
    v, st = val('ppa_term_years')
    if st == 'usable':
        if pt and pt.get('value') is not None:
            add('model_ppa_term', 'Model PPA term equals the tender term', 'ppa_term_years', 'passed' if abs(pt['value'] - float(v)) < 1e-9 else 'failed',
                f'{float(v):g} years', f"{pt['value']:g} years", '=', 'Also check that the model\'s cash-flow horizon actually uses this input.', affects='returns',
                actual_source=f"workbook {pt.get('cell')} ({pt.get('status')})", ev=float(v), av=float(pt['value']), unit='years')
        else:
            add('model_ppa_term', 'Model PPA term equals the tender term', 'ppa_term_years', 'unknown', f'{float(v):g} years', None, '=',
                'The PPA term is not a confirmed input of the financial model.', affects='returns')
    mc = model.get('capacity_ac_mw')
    if mc and mc.get('value') is not None and cap is not None and abs(mc['value'] - cap) > 1e-9:
        add('model_capacity', 'Model capacity matches the bid capacity', None, 'failed', _s(cap, 'MW'), _s(mc['value'], 'MW'), '=',
            'Simulations set the model capacity to the bid (or awarded) capacity; the saved model value differs.', affects='returns',
            actual_source=f"workbook {mc.get('cell')}", ev=float(cap), av=float(mc['value']), unit='MW')
    # ---- what cannot be checked
    for r in reqs:
        if r['id'].startswith('referenced_document:'):
            add(r['id'], f"Terms in the {r['id'].split(':', 1)[1]}", None, 'unknown', None, None, None,
                r.get('interpretation_text') or 'Referenced document not provided.', affects='both')
    if rules.get('unresolved'):
        add('rules_unresolved', 'Auction rules confirmed', None, 'blocked', 'all simulation rules confirmed', ', '.join(rules['unresolved']), None,
            'Confirm the open tender interpretations before simulating the auction.', affects='both')
    return out


def _s(v, unit):
    if v is None: return None
    try: return f'{float(v):g} {unit}'
    except (TypeError, ValueError): return str(v)
