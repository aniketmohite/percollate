"""Self-check that the preserved spikes still reproduce the Phase 0 findings.
Exits non-zero on any failure. The expected numbers come from Phase 0 docs; the evaluator is additionally
cross-checked against the independent model (indep), so the check is not purely self-referential."""
import hashlib, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import ASSETS, ROOT, BID_MODEL_JSON
from mini_eval import Workbook
import recalc_check, experiments, replay_frontier

fails = []
def check(name, cond, detail=''):
    print(('PASS ' if cond else 'FAIL ') + name + (f'  [{detail}]' if detail else ''))
    if not cond: fails.append(name)

# 1. originals unchanged
expected = {}
for line in open(ROOT / 'docs/phase-0/checksums.sha256'):
    h, name = line.rstrip('\n').split('  ', 1); expected[name] = h
for name, h in expected.items():
    check(f'checksum {name}', hashlib.sha256((ASSETS / name).read_bytes()).hexdigest() == h)

# 2. full recalculation vs cache
r = recalc_check.run()
check('558 formulas recalculated', r['formulas'] == 558, r['formulas'])
check('0 cache mismatches / unsupported / errors', not (r['mismatches'] or r['unsupported'] or r['errors']))

# 3. evaluator vs independent model
wb = Workbook(BID_MODEL_JSON); ind = experiments.indep(om_y6_override=14.0); out = experiments.wb_outputs(wb)
check('equity IRR evaluator == independent', abs(out['eirr'] - ind['eirr']) < 1e-9, f"{out['eirr']:.6%}")
check('project IRR evaluator == independent (workbook range)', abs(out['pirr'] - ind['pirr_excl_last']) < 1e-9)
check('min DSCR evaluator == independent', abs(out['mindscr'] - ind['mindscr']) < 1e-9)
wb.set('Inputs', 'C12', 2.70)
check('tariff 2.70 propagates == independent', abs(wb.value('Returns', 'C8') - experiments.indep(tariff=2.70, om_y6_override=14.0)['eirr']) < 1e-9)

# 4. pinned Phase 0 numbers
ts = experiments.bisect(lambda tf: experiments.wb_eirr(wb, tf), 0.14)
check('tariff for 14% equity IRR = 2.6039', abs(ts - 2.6039) < 5e-4, f'{ts:.4f}')
check('fixed model tariff@14% = 2.6483', abs(experiments.bisect(lambda tf: experiments.indep(tariff=tf, insurance=0.0025)['eirr'], 0.14) - 2.6483) < 5e-4)

# 5. replay frontier reproduces CROSS_SOURCE table
rows = {round(x['tariff'], 2): x for x in replay_frontier.frontier()}
check('replay 2.52 -> 11/13', rows[2.52]['won'] == 11, rows[2.52]['won'])
check('replay 2.58 -> 1/13', rows[2.58]['won'] == 1, rows[2.58]['won'])
check('replay 2.60 -> 0/13', rows[2.60]['won'] == 0, rows[2.60]['won'])

print(f'\n{len(fails)} failure(s)'); sys.exit(1 if fails else 0)
