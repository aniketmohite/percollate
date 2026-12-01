"""Preliminary win-vs-return frontier (feasibility demo, NOT a recommendation engine).

Inserts a hypothetical bid (Q MW at final tariff p) into each comparable historical bid stack and allocates under the
CURRENT RfS rules as read in Phase 0: S_E = min(0.8*S_T, capacity); winners <= L1*1.02 truncated to paise; ascending
fill; >= 50 MW; multiples of 10 MW; ties lost (conservative). Historical final tariffs are treated as fixed, which
ignores e-RA dynamics. The output is 'k of n comparable auctions', never a probability.
Usage: python3 -I replay_frontier.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import BID_MODEL_JSON
from mini_eval import Workbook
from auction_profile import load, paise_scale
from experiments import indep


def allocate(bids, cap, band_pct=0.02, min_mw=50, step=10):
    """bids: [(tariff, mw, is_us)]. Returns MW awarded to is_us=True."""
    ST = sum(m for _, m, _ in bids); SE = min(0.8 * ST, cap)
    L1 = min(p for p, _, _ in bids); band = int(L1 * (1 + band_pct) * 100 + 1e-9) / 100
    rem, ours = SE, 0
    for p, m, us in sorted(bids, key=lambda x: (x[0], x[2])):   # ties: us last
        if p > band + 1e-9 or rem < min_mw - 1e-9: break
        a = int(min(m, rem) / step) * step
        if a < min_mw: break
        rem -= a
        if us: ours = a
    return ours


def frontier(Q=200, grid=(2.45, 2.48, 2.50, 2.52, 2.54, 2.56, 2.58, 2.60, 2.62, 2.65)):
    _, T, _, _, bt, _ = load()
    sol = [t for t in T if t['Category'] == 'Solar (ISTS)']
    wb = Workbook(BID_MODEL_JSON); rows = []
    for p in grid:
        won = full = mw = 0
        for t in sol:
            s = paise_scale(t)
            bids = [(b['Final e-RA tariff (INR/kWh)'] / s, b['Quoted capacity (MW)'], False) for b in bt[t['Tender ID']]] + [(p, Q, True)]
            a = allocate(bids, t['Capacity offered']); won += a > 0; full += a >= Q; mw += a
        wb.overrides.clear(); wb.cache.clear(); wb.set('Inputs', 'C12', p)
        rows.append(dict(tariff=p, won=won, full=full, n=len(sol), exp_mw=mw / len(sol), eirr=wb.value('Returns', 'C8'),
                         eirr_fixed=indep(tariff=p, insurance=0.0025)['eirr'], mindscr=wb.value('Returns', 'C10')))
    return rows


if __name__ == '__main__':
    print('tariff | allocation in k of n | full | E[MW] | eIRR as-is | eIRR (O&M+insurance fixed) | minDSCR')
    for r in frontier():
        print(f"{r['tariff']:.2f} | {r['won']:2d}/{r['n']} | {r['full']:2d}/{r['n']} | {r['exp_mw']:5.0f} | {r['eirr']:.2%} | {r['eirr_fixed']:.2%} | {r['mindscr']:.3f}")
