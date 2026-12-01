# Fixture specification (Phase 1 engine evaluation)

Rule: every expected value comes from `reference.py` (independent Python written from this spec), from a Microsoft documentation example, or from hand derivation. **No engine under test is used to produce expectations.**

| Fixture | Built by | Tests | Expected-value source |
|---|---|---|---|
| W0_sample | Copy of `assessment-files/bid_model.xlsx` | Baseline KPIs; scenarios (tariff, capacity, capex multiplier, interest, debt share, year-6 O&M correction as a value patch); goal seek to 14% | Phase 0 `indep()` (first-principles model) |
| W1_base | `build_w1` | Independent PF model. **Vertical** time series (years down rows), horizontal assumptions table, scenario lookup via `VLOOKUP` and `INDEX`/`MATCH`, annuity debt via `PMT`, `IF`/`MAX`/`AND`, `DATE`/`EDATE`/`YEAR`, `IRR`, `XIRR`, `NPV`, `XNPV`, `MIN`/`AVERAGE` over ranges containing `""`, degradation entered as a whole-number percent (`/100`), percentages as fractions elsewhere, text output | `reference.w1` |
| W1_renamed / reordered / relocated / extra_hidden / named_ranges | `build_w1` variants | Sheet names with spaces and `&`; reversed sheet order; assumptions moved to (row 9, col E) and time series shifted down 4 rows; distractor sheet plus hidden superseded sheet; workbook-scoped names plus one **sheet-scoped** name | Same as W1 (metamorphic equality) |
| W1_alt_inputs | `build_w1` | Different case (P90), tariff, capacity and rate saved in the file | `reference.w1(params)` |
| W2_functions | `build_w2` | 32 single-function checks: PMT, NPV, IRR×2, XIRR, XNPV (Microsoft examples); EDATE, EOMONTH, YEAR, date arithmetic, DAYS, YEARFRAC basis 1; VLOOKUP exact and approximate; HLOOKUP; INDEX/MATCH; MATCH 1 and −1; XLOOKUP; IF/AND/NOT; IFS; SUMIF; SUMIFS; COUNTIF; SUMPRODUCT; `ROUND(2.675,2)=2.68` (binary-float trap); ROUNDDOWN; MAX/MIN; IFERROR; OR; percent literal; `-2^2=4` (precedence) | Microsoft docs / hand |
| W5_sample_renamed_reordered | openpyxl rewrite of W0 | Renamed sheets (with spaces and parentheses), reversed order, distractor and hidden sheets, defined name rewritten; caches dropped | Phase 0 `indep()` |
| W6_cache_valid / missing / stale / wrong | Byte patches of W0 | Valid cache; all formula caches stripped; input changed to 2.75 without recalculation; one output cache set to 0.25 | `indep()` at 2.62 or 2.75 |
| W7_circular / _iterative | `build_misc` | IDC loop without and with the iterative-calc flag | Closed-form fixed point (`reference.w7`); without the flag the outcome **must be flagged** |
| W8_external | `build_misc` | Reference to a non-existent external workbook | Must be flagged; no value may be invented |
| W9_unsupported | `build_misc` | OFFSET, SUM(OFFSET), INDIRECT, TODAY, RAND, LET, LAMBDA, FILTER, unknown function | Hand-derived; volatile and unknown must be correct or flagged |
| W10_errors | `build_misc` | #DIV/0!, #N/A, #REF! literal, IFERROR catch, IRR without sign change, SQRT(−1), text×number, SUM propagation, PMT with nper=0 | Excel error semantics (hand) |
| W11_scale | `build_scale` | 100 × 479 chained formulas (47,902) plus 2 outputs | `reference.w11` |
| W12_empty / random_bytes / truncated, W13_encrypted | `build_bad` | Invalid packages; agile-encrypted OOXML (msoffcrypto) | Must be rejected at load |
| H1, H2 (sealed) | `heldout/generate_heldout.py` | Seasonal monthly profile with HLOOKUP and SUMPRODUCT, bps-denominated margin, sculpted debt sized by NPV, horizontal years; escalating tariff with MIN cap, EOMONTH(EDATE), XNPV, XIRR inside IFERROR, LCOE via SUMPRODUCT, hidden calc sheet with a sheet-scoped name | `generate_heldout.py` references. **Not used before Phase 6** |
