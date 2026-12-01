# Phase 0 spikes (experimental, not production code)

These are the scripts behind the Phase 0 findings in `docs/phase-0/`. They are kept so the findings can be reproduced. **They must not be imported by, or copied wholesale into, the application.** Several of them are deliberately sample-specific: they hard-code the sample's sheet names, cell addresses and column names, which the application must never do.

**Dependencies:** Python ≥ 3.10, standard library only. `tender_pages.sh` additionally needs poppler (`pdftotext`, `pdfinfo`).
**Inputs:** `../../assessment-files/` (read-only), or `$PERCOLLATE_ASSETS`.
**Outputs:** `./out/` (git-ignored).

```bash
./run_all.sh          # inspect both workbooks, run every analysis, then verify_baseline (exit code 0 = all checks pass)
./tender_pages.sh     # per-page tender text with [PDF PAGE n] markers
```

| Script | What it does | Generic or sample-specific | Limitations |
|---|---|---|---|
| `xlsx_inspect.py` | Stdlib XLSX reader. Dumps sheets (and their hidden state), cells, formulas (expanding shared formulas), cached values, defined names, merges, data validation, conditional formats, comments, number formats, fills and fonts to JSON | Generic | No `.xls`/`.xlsb`; no encryption support; the shared-formula translation is regex-based (not a full parser); tables and pivots are only counted; style detection is limited to solid fills and font colour |
| `mini_eval.py` | Prototype Excel formula evaluator: tokenizer, precedence-correct parser, recursive evaluation with memoisation, cycle detection, in-memory overrides, static dependency capture. Functions: `SUM MIN MAX AVERAGE IF IFERROR INDEX IRR NPV ABS ROUND AND OR COUNT`; cross-sheet refs; defined names | Generic engine, small allowlist | **Coverage is tiny**: no lookups (`MATCH`/`VLOOKUP`/`XLOOKUP`), dates, `PMT`/`XIRR`, arrays or dynamic arrays; no sheet-scoped names; whole-column refs (`A:A`) unsupported; Excel coercion edge cases are approximate; IRR uses Newton then bisection, whose convergence can differ from Excel's; circular refs are refused rather than iterated |
| `recalc_check.py` | Recalculates all formulas and compares them with cached values (the cache-fidelity idea); lists unreferenced numeric constants; writes `out/deps.json` | Generic | Treats the cache as the comparison target, which is meaningful only if the cache is trustworthy (see the Phase 1 plan) |
| `experiments.py` | `indep()`, an independent first-principles reference model of the **sample** project; scenario propagation, goal seek, scenario table, defect impact, sensitivity, MW invariance | **Sample-specific** | Reference model encodes the sample's structure; useful only as a test oracle for that workbook |
| `auction_profile.py` | Parses and profiles the sample auction file: date formats, missing values, duplicates, Tenders↔Bids reconciliation, bucket-fill check, ceiling violations, current-RfS rule comparison, comparable solar statistics, bidder-name clustering | **Sample-specific** (column names) | Paise detection keys off the sample's Remarks text; name clustering is a crude first-token heuristic |
| `replay_frontier.py` | Preliminary frontier: our bid inserted into 13 historical solar bid stacks, allocated under the RfS rules as read in Phase 0, combined with equity IRR | Sample-specific | Historical final tariffs are held fixed (no e-RA dynamics); ties are assumed lost; 2% bound truncated to paise (an interpretation, because the RfS is ambiguous); output is "k of n", **not a probability** |
| `verify_baseline.py` | Self-check: originals' SHA-256, 558/558 recalculation, evaluator vs independent model, pinned Phase 0 numbers, replay table | Sample-specific | Pinned numbers come from Phase 0, and the key outputs are cross-checked against `indep()` so the check is not self-referential |
| `tender_pages.sh` | Per-page `pdftotext -layout` with page markers; flags low-text (possibly scanned) pages | Generic | Text-layer PDFs only; no OCR |
| `paths.py` | Shared input and output locations | – | – |

**Last verified:** 2026-11-29 on macOS, Python 3.15.2. `run_all.sh` passes all 15 checks in `verify_baseline.py`.
