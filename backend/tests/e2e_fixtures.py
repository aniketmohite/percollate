"""Generates the workbooks used by the Playwright end-to-end tests (frontend/e2e). Synthetic, independently specified
(tests/semantic_fixtures.py) - never the supplied assessment files. Usage: uv run python -m tests.e2e_fixtures <out_dir>"""
import sys
from pathlib import Path

import openpyxl

from tests import semantic_fixtures as F


def build(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    model = out / 'e2e_model.xlsx'
    F.build(model, generic_irr=True)                       # project/equity IRR both labelled "IRR" -> needs user confirmation
    wb = openpyxl.load_workbook(model)
    wb['CashFlow']['H5'] = 99.0                            # hard-coded number inside the revenue formula series (structural defect)
    wb.save(model)
    bad = out / 'not_a_workbook.xlsx'
    bad.write_bytes(b'this is plain text, not a zip container')
    return {'model': str(model), 'bad': str(bad)}


if __name__ == '__main__':
    print(build(Path(sys.argv[1])))
