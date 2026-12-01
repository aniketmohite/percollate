"""Unfamiliar-input fixtures for the Phase 6A browser workflows (development-generated). Usage: python -m tests.p6a.e2e_fixtures <dir>"""
import json, sys
from pathlib import Path
from tests.p6a import markets as M, tenders as T, workbooks as W


def main(out):
    d = Path(out); d.mkdir(parents=True, exist_ok=True); meta = {}
    for name, spec in (('V01', W.DEV['V01_rows_timeline_alt_terms']), ('V06', W.DEV['V06_generic_irr_dup_tariff']), ('V03', W.DEV['V03_horizontal_mwh_kw_wholepct'])):
        info = W.build(d / f'p6a_{name}.xlsx', spec)
        meta[name] = {'cells': {k: v for k, v in info['cells'].items() if isinstance(v, str)},
                      'eirr_at_2_6': W.oracle(info['params'], tariff=2.6, debt_kind=info['debt_kind'], irr_fn=info['irr_fn'])['equity_irr']}
    T.u7_tender(d / 'p6a_U7.pdf'); T.u1_tender(d / 'p6a_U1_scanned.pdf', scanned=True); T.mechanism_tender(d / 'p6a_U2a.pdf', 'U2a_marginal_price_all')
    M.m6_multisheet(d / 'p6a_M6.xlsx'); M.m5_unrelated(d / 'p6a_M5_unrelated.xlsx')
    (d / 'meta.json').write_text(json.dumps(meta, indent=1))
    print('ok', d)


if __name__ == '__main__':
    main(sys.argv[1])
