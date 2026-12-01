# Financial Model Analysis: `bid_model.xlsx`

**Evidence base:** the workbook XML was parsed programmatically (stdlib), all 558 formulas were re-evaluated with a prototype evaluator, and the results were cross-checked against a separately written first-principles Python model. The scripts are temporary analysis aids and are not application code.

> ⚠️ Every cell address below describes **this sample workbook only**. None of them may appear in application logic (see ROBUSTNESS_AND_TEST_STRATEGY §1).

Labels used in this document: **[V]** verified by computation, **[O]** observed in the file, **[I]** interpretation or inference.

---

## 1. Workbook structure [O]

| # | Sheet | State | Used range | Non-empty cells | Formulas | Merged | Notes |
|---|---|---|---|---:|---:|---|---|
| 0 | Cover | visible | A1:H20 | 34 | 0 | B2:H2, B3:H3 | Legend (blue = input, black = formula, green = link, yellow = key assumption) and 5 notes |
| 1 | Inputs | visible | A1:E32 | 105 | 6 | B2:E2 | Vertical list: label in B, value in C, unit in D, note in E. Section dividers ("— Debt —") |
| 2 | Capex | visible | A1:H24 | 73 | 14 | B2:G2 | Line-item build-up, INR lakh/MW(AC) |
| 3 | Generation | visible | A1:AA10 | 132 | 75 | – | 25 columns, one per operating year (FY28–FY52) |
| 4 | CashFlow | visible | A1:AB33 | 531 | 454 | – | Year 0 (FY27) + 25 operating years, INR Cr |
| 5 | Returns | visible | A1:C16 | 23 | 9 | – | IRRs, DSCR, KPIs |
| 6 | Scenarios | visible | A1:F7 | 21 | 0 | – | 3-row lookup table (Base, Low, High) |
| 7 | Inputs_old_v2 | **hidden** | A1:C10 | 15 | 0 | – | "OLD – superseded 02-Oct". No formula references it |

**Defined names:** `Tariff → Inputs!$C$12` and `Scenario → Inputs!$C$5`. The name `Scenario` is defined but **never used**: formulas reference `$C$5` directly.

**Comments:** `Inputs!C21` says "Entered as 9.25 (not 9.25%). CashFlow divides by 100." `Inputs!C28` says "Added per lender's insurance advisor – to be wired into opex".

**Absent:** data validation, conditional formatting, Excel tables, pivots, array formulas, external links, macros, very-hidden sheets, hidden rows or columns, error values, circular references.

**Calculation flags:** `fullCalcOnLoad=1`, `calcId=124519`. Every formula carries a cached value.

**Formula functions used (all of them):** arithmetic (`+ - * / ^`), `INDEX`, `SUM`, `MIN`, `MAX`, `AVERAGE`, `IF`, `IRR`, cross-sheet references, and one defined name. No lookup functions beyond `INDEX`, and nothing volatile or dynamic (`OFFSET`/`INDIRECT`).

**Number formats in use:** `0`, `0.00`, `0.0%`, `0.00%`, `#,##0.0`, `0.00x`, `@`. Units live in a neighbouring "Unit" column or in labels, never in the number format.

## 2. How the model works [I, confirmed by tracing]

```mermaid
flowchart LR
  subgraph Inputs
    SEL[Scenario selector C5]-->|INDEX| SCN[(Scenarios table)]
    SCN-->CUF[CUF C8]
    SCN-->MULT[Capex multiplier C17]
    MW[Capacity C6]; DCAC[DC/AC C7]; DEG[Degradation C9]; LOSS[Losses C10]; HRS[Hours C11]
    TAR[Tariff C12 = name Tariff]
    DEBT[Debt share C20]; RATE[Interest C21 ×1/100]; TEN[Tenor C22]
    OM[O&M C26]; OMESC[O&M esc C27]; TAX[Tax C30]; DEP[Dep life C31]; SUC[Success charge C32]
    INS[Insurance C28 - UNUSED]:::dead
    PPA[PPA term C13 - UNUSED]:::dead
  end
  subgraph Capex
    LINES[Line items D5:D16, GST D11, contingency D19]-->TOT[Total capex G22]
  end
  DCAC-->LINES; SUC-->TOT
  TOT-->CAPEX[Capex C16]-->COST[Total project cost C18 = MW×capex×mult/100]
  MULT-->COST; MW-->COST
  COST-->DEBTAMT[Debt C23]-->EQ[Equity C24]
  DEBT-->DEBTAMT
  subgraph Generation
    DEG-->DF[Degradation factor r6]-->GG[Gross MU r7]-->NG[Net MU r8]
  end
  MW-->GG; CUF-->GG; HRS-->GG; LOSS-->NG
  subgraph CashFlow
    NG-->REV[Revenue r9 = MU×tariff/10]
    TAR-->REV
    OM-->OMR[O&M r10]; OMESC-->OMR
    HC[I10 hardcoded -14.0]:::bad-->OMR
    REV-->EBITDA[EBITDA r11]; OMR-->EBITDA
    DEBTAMT-->SCHED[Debt schedule r16-19, equal principal]
    RATE-->INT[Interest r17]; TEN-->SCHED
    SCHED-->INT
    COST-->DEPR[Depreciation r21]; DEP-->DEPR
    EBITDA-->PBT[PBT r22]; INT-->PBT; DEPR-->PBT
    PBT-->TAXR[Tax r23 = -MAX 0,PBT×t]; TAX-->TAXR
    EBITDA-->PCF[Project CF r26]; TAXR-->PCF
    EBITDA-->ECF[Equity CF r27]; INT-->ECF; SCHED-->ECF; TAXR-->ECF
    PCF-->CFADS[CFADS r29]-->DSCR[DSCR r31]
    INT-->DS[Debt service r30]-->DSCR; SCHED-->DS
  end
  ECF-->EIRR[Equity IRR Returns!C8 = IRR C27:AB27]
  PCF-->PIRR[Project IRR Returns!C9 = IRR C26:AA26 - one year short]:::bad
  DSCR-->MIN[Min DSCR C10]; DSCR-->AVG[Avg DSCR C12]
  classDef dead fill:#eee,stroke:#999,color:#777
  classDef bad fill:#fdd,stroke:#c00
```

How a change propagates [V]: the tariff (`Inputs!C12`) has 250 dependent cells, travelling Revenue → EBITDA → PBT → Tax → Project and Equity cash flows → IRRs and DSCR. Capacity (`C6`) has 482 dependents, and the scenario selector (`C5`) has 461 because it reaches through both CUF and the capex multiplier. The hardcoded `CashFlow!I10` affects 12 cells.

## 3. Parameter catalogue (sample workbook)

Confidence: H = label, unit and usage all agree; M = one of those is ambiguous.

| Business meaning | Cell | Value | Unit | Formula or source | Used by | Editable | Conf. |
|---|---|---|---|---|---|---|---|
| Scenario selector | Inputs!C5 | 1 | index (1 = Base, 2 = Low, 3 = High) | input | C8, C17, Returns!C4 | Yes | H |
| Contracted capacity | Inputs!C6 | 200 | MW AC | input | Gen r7, C18, O&M r10 | Yes | H |
| DC/AC ratio | Inputs!C7 | 1.40 | x | input | Capex G5, G6 | Yes | H |
| CUF (AC) | Inputs!C8 | 31.0% | fraction | `=INDEX(Scenarios!D5:D7,C5)` | Gen r7 | No (driven by scenario) | H |
| Annual degradation | Inputs!C9 | 0.5% | /yr | input | Gen r6 | Yes | H |
| Aux + transmission losses | Inputs!C10 | 1.5% | fraction | input | Gen r8 | Yes | H |
| Hours per year | Inputs!C11 | 8760 | h | input | Gen r7 | Yes | H |
| **Tariff (bid)** | Inputs!C12 (name `Tariff`) | 2.62 | INR/kWh, flat for 25 years | input (yellow, "Goal Seek this cell") | CashFlow r8 | Yes | H |
| PPA term | Inputs!C13 | 25 | years | input, **referenced nowhere**; the horizon is fixed by the 25 year columns | – | Changing it has no effect | H |
| COD | Inputs!C14 | "FY28" | text | input; nothing references it (FY labels are typed in) | – | No effect | H |
| Capex per MW | Inputs!C16 | 431.77 | INR lakh/MW AC | `=Capex!$G$22` | C18 | No | H |
| Capex multiplier | Inputs!C17 | 1.00 | x | `=INDEX(Scenarios!E5:E7,C5)` | C18 | No | H |
| Total project cost | Inputs!C18 | 863.54 | INR Cr | `=C6*C16*C17/100` | C23, CashFlow r13, r21 | No | H |
| Debt share | Inputs!C20 | 70% | fraction | input | C23 | Yes | H |
| Interest rate | Inputs!C21 | 9.25 | **% as a whole number** | input; CashFlow divides by 100 | r17 | Yes, ⚠ unit trap | H |
| Loan tenor | Inputs!C22 | 18 | years, equal principal | input | r18 | Yes | H |
| Debt / equity | Inputs!C23 / C24 | 604.48 / 259.06 | INR Cr | formulas | r14, r18, r27 | No | H |
| O&M year 1 | Inputs!C26 | 7.0 | INR lakh/MW/yr | input | r10 | Yes | H |
| O&M escalation | Inputs!C27 | 3% | /yr | input | r10 | Yes | H |
| Insurance | Inputs!C28 | 0.25% | of capex per year | input, **not wired in** (comment confirms) | – | No effect | H |
| Tax rate | Inputs!C30 | 25.17% | fraction | input | r23 | Yes | H |
| Depreciation life | Inputs!C31 | 25 | years, SLM | input | r21 | Yes | H |
| SECI success charge | Inputs!C32 | 1.0 | INR lakh/MW | input, "Check RfS – assumed" | Capex G20 | Yes | M: compare with the tender (CROSS_SOURCE) |
| Capex line rates | Capex!D5:D8, D13:D16 | 145, 30, 22, 40, 28, 15, 25, 20 | INR lakh per MWp or MW | inputs | G column | Yes | H |
| GST (blended) | Capex!D11 | 8.9 | **% as a whole number** | `/100` in G11 | G11 | Yes, ⚠ unit trap | H |
| Contingency | Capex!D19 | 2% | fraction | input | G19 | Yes | H |
| Scenario CUF / capex multiplier | Scenarios!D5:E7 | 31.0/29.5/32.0%; 1.00/1.05/0.97 | | inputs | via INDEX | Yes | H |
| Target equity IRR | Returns!C11 | 14% | | input; only Goal Seek uses it | – | – | H |

**Outputs:** Equity IRR `Returns!C8`, Project IRR `C9`, Min DSCR `C10`, Avg DSCR `C12`, Year-1 revenue `C13`, Year-1 EBITDA margin `C14`, plus Total project cost `Inputs!C18`.

**Arithmetic checks [V]:**
- Gross generation: 200 MW × 31% × 8760 h / 1000 = 543.12 MU (1 MU = 10⁶ kWh = 1 GWh).
- Revenue: MU × INR/kWh ÷ 10 gives INR Cr.
- Project cost: MW × INR lakh/MW ÷ 100 gives INR Cr.

The units are internally consistent.

## 4. Baseline outputs: cached vs recalculated vs independent [V]

| Output | Cached in file | Recalculated by prototype evaluator | Independent first-principles model | Status |
|---|---:|---:|---:|---|
| Total project cost (INR Cr) | 863.53892 | 863.53892 | 863.53892 | ✅ matches |
| Equity IRR | 14.2107% | 14.2107% | 14.2107% | ✅ matches |
| Project IRR (as the workbook defines it, years 0–24) | 11.3447% | 11.3447% | 11.3447% | ✅ matches |
| Min DSCR | 1.30928 | 1.30928 | 1.30928 | ✅ matches |
| Avg DSCR | 1.71506 | 1.71506 | 1.71506 | ✅ matches |
| Year-1 revenue (INR Cr) | 140.16298 | 140.16298 | – | ✅ matches |
| All 558 formula cells | – | **0 mismatches** at relative tolerance 1e-9 | – | ✅ |

The independent model was written from the business logic (capex build-up → debt sizing → 25-year cash flows → IRR) **without reading the workbook's formulas**. The one exception is that it optionally replicates the year-6 O&M hardcode so the as-is model can be compared. Because two separately built calculations agree with the cached values, those values can serve as **regression reference values** for tests. A third check against Excel or LibreOffice is still outstanding, because neither is installed.

**Goal Seek reference [V]:** the tariff that gives a 14.00% equity IRR on the workbook as it stands is **2.6039 INR/kWh**. `Returns!C16` says "last run gave 2.57", which is **stale**: at 2.57 the equity IRR is about 13.4%.

| Scenario | Equity IRR at 2.62 | Tariff for 14% equity IRR |
|---|---:|---:|
| 1 Base (CUF 31.0%, capex ×1.00) | 14.21% | 2.6039 |
| 2 Low (CUF 29.5%, capex ×1.05) | 11.24% | 2.8560 |
| 3 High (CUF 32.0%, capex ×0.97) | 16.30% | 2.4563 |

Raising the tariff from 2.62 to 2.70 gives equity IRR 15.26%, project IRR 11.79% and min DSCR 1.345. The workbook evaluator and the independent model agree.

## 5. Findings: "what looks wrong" [V unless marked]

These are the issues an Excel agent should surface. The workbook appears to have been seeded with them on purpose.

| # | Finding | Evidence | Impact (independent model) | Severity |
|---|---|---|---|---|
| F1 | **Hardcoded value breaks a formula row**: year-6 O&M `CashFlow!I10 = -14.0` | The other 24 cells in the row use `-MW×O&M×(1+esc)^(yr-1)/100`. The formula value here would be −16.23 | Equity IRR overstated by 0.04 pp at 200 MW; tariff for 14% moves 2.6039 → 2.6067. Because the value does not scale with MW, **results become capacity-dependent**: equity IRR is 13.51% at 50 MW and 14.38% at 700 MW, against 14.17% at every MW once fixed. This distorts partial-award analysis | Medium to high |
| F2 | **Insurance input not wired in** (`Inputs!C28`, 0.25% of capex per year) | No formula references it; the comment says "to be wired into opex" | Wiring it in cuts equity IRR to 13.63% and min DSCR to 1.291. With F1 also fixed, the tariff for 14% is **2.6483** | **High** |
| F3 | **Project IRR range is one year short**: `IRR(CashFlow!C26:AA26)` while equity uses `C27:AB27` | The range ends at year 24 | Reported 11.34% against 11.44% for the full 25 years | Medium |
| F4 | **Stale Goal Seek note**: "last run gave 2.57" | §4 | Misleads anyone reading the summary; the true value is 2.6039 | Medium |
| F5 | **Percentages entered as whole numbers** (interest 9.25, GST 8.9), divided by 100 downstream | Comment on C21; unit "% (whole no.)" | If a user types 9.25% (0.0925), interest becomes about 0.09% and equity IRR jumps to about 25.6%. A classic silent error | High (input risk) |
| F6 | **PPA term input has no effect**: the 25-year horizon is fixed by the columns | C13 is referenced nowhere | Scenarios that change the term silently do nothing | Medium |
| F7 | **Project cash flow uses levered tax** (tax computed after interest) | r26 = EBITDA + tax from r23 | Project IRR includes the interest tax shield, a methodology inconsistency [I] | Low to medium |
| F8 | **No tax-loss carry-forward and no MAT**; depreciation is SLM over the whole cost, including land | Note in r33; r21 | Simplifications, flag only [I] | Low |
| F9 | **Hidden superseded inputs sheet** (`Inputs_old_v2`: 250 MW, CUF 29%, tariff 2.71, …) | Hidden sheet, unreferenced | Risk that ingestion picks up stale values or labels; it must be classified as "superseded" | Medium (ingestion trap) |
| F10 | **Unused defined name** `Scenario` | definedNames | Ingestion must not assume names are used | Low |
| F11 | **Success charge assumed** at 1.0 lakh/MW, "Check RfS" | Inputs E32 | The RfS says ₹1,00,000/MW **+ applicable taxes** (p.25, cl. 18.1), so the amount matches but GST is omitted. See CROSS_SOURCE_ANALYSIS | Low |
| F15 | **Module capex assumes ALMM List-II cells** | Cover note 1, Capex H5 | The RfS grants an ALMM exemption for SEZ/EOU projects (p.9, 45), so capex may be conservative [I] | Medium (strategic) |
| F16 | **COD "FY28" with a 1-year build** | Inputs C14, CashFlow C (year 0) | The RfS puts SCSD at PPA effective date + 24 months, after PSA signing, so COD is likely about 2029 [I] | Medium (needs confirmation) |
| F12 | Mixed units across sheets (INR lakh/MW on Capex, INR Cr on CashFlow, MU, ₹/kWh) | Cover note 4 | Ingestion must carry units through. The arithmetic is consistent | Info |
| F13 | Debt is sized at a flat 70% with no DSCR sculpting or check against a lender minimum | – | A lender minimum DSCR is not specified anywhere | Info |
| F14 | Version label "v7 (final?) – DO NOT CIRCULATE" | Cover | Governance signal only | Info |

**One-at-a-time sensitivity of equity IRR to ±10% input changes** (as-is model) [V]:

| Input | −10% | +10% |
|---|---:|---:|
| CUF or tariff (symmetric revenue drivers) | −3.39 pp | +3.47 pp |
| Capex | +3.40 pp | −2.69 pp |
| Debt share | −0.86 pp | +1.19 pp |
| Interest rate | +0.96 pp | −0.92 pp |
| O&M, tax | ±0.40 pp | ±0.40 pp |
| Degradation | ±0.10 pp | ±0.10 pp |

So the assumptions that matter most are **CUF, tariff and capex**, followed by financing terms.

## 6. Recalculation feasibility

| Option | Formula coverage | Financial functions | Cross-sheet / names | Circular refs | Excel fidelity | Speed | Concurrency | Install | Licence | Failure detection | Tested here? |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **openpyxl** | Reads formulas and cached values; **does not calculate** | – | Reads them | – | – | Fast to read | Safe (pure Python) | `pip` | MIT | – | No (not installed). Needed anyway for reading and writing |
| **LibreOffice headless** | Very broad | Broad (IRR, XIRR, PMT, …) | Yes | Iterative, if enabled | High, though not identical to Excel | Process start dominates, typically seconds per recalc [unverified] | One profile per process (`-env:UserInstallation=file:///tmp/lo-<run>`) or a pool; heavy | About 700 MB system install | MPL | Error cells after conversion | **No: not installed** |
| **Python formula engines** (`formulas`, `pycel`, `xlcalculator`) | Broad but not complete | IRR and NPV in most | Yes | `formulas` supports circular refs | Good for common functions | Compile once, then fast | In-process, per-run object | `pip` | EUPL / GPL-3 / MIT respectively (check before use) | Raises on unsupported functions | **No: not installed** |
| **Custom allowlisted evaluator** (prototype built in Phase 0) | Only the functions we implement | IRR and NPV implemented | Yes, including defined names | Detected and refused | Exact on this workbook | **About 5 ms full recalc; about 1.5 ms per scenario; 80-step goal seek in about 120 ms** | Pure function over an immutable parse, so trivially isolated | None | Ours | Unsupported function → explicit error; mismatch against cache → explicit error | **Yes: 558/558 cells match** |
| Deterministic Python model | Model-specific | – | – | – | – | Fast | Safe | None | – | – | Yes, as an **independent reference only**. It cannot generalise to unseen workbooks |

### Experiment results (temporary copies of parsed data only; originals untouched)

1. Recalculates successfully: ✅ all 558 formulas, with no errors, no unsupported functions and no circularity.
2. Baseline preserved: ✅ 0 mismatches against cached values at 1e-9.
3. A changed input propagates: ✅ tariff 2.62 → 2.70 moves equity IRR to 15.26%, and the independent model agrees to 6 decimal places.
4. Unsupported formulas or calculation errors: none in this workbook. The evaluator raises `Unsupported` for any function outside its allowlist, and that path was exercised during development.
5. Timing: about 5 ms for a full recalculation on a laptop. A goal seek (80 recalculations) takes about 120 ms.

**Not verified:** behaviour on other workbooks, Excel-exact edge semantics (empty versus `""`, text coercion, IRR non-convergence), and LibreOffice or library engines. Before relying on a broader engine, Phase 1 needs a timed spike that compares `formulas` or `pycel` against the custom evaluator on this workbook plus at least one independently built fixture.

### Recommended strategy (Phase 0 proposal: **superseded**)

> After review, the engine is **not locked** (DECISIONS D9). It will be chosen by the Phase 1 comparison in `docs/phase-1/CALC_ENGINE_TEST_PLAN.md`. The "cache-fidelity gate" below is revised in ARCHITECTURE_PROPOSAL §10.7: cached values are evidence, not ground truth. The original text is kept for traceability.

1. **Primary:** an in-process evaluator over the parsed workbook graph with an explicit function allowlist, covering the functions common in project-finance models: arithmetic, `SUM`, `MIN`, `MAX`, `AVERAGE`, `IF`, `IFERROR`, `AND`, `OR`, `INDEX`, `MATCH`, `VLOOKUP`, `HLOOKUP`, `ROUND`, `ABS`, `IRR`, `NPV`, `PMT`, `XIRR`, `XNPV`, `SUMPRODUCT`, `EDATE`, `YEAR`. Either extend the Phase 0 prototype or adopt `formulas`; decide after a 30-minute spike.
2. **Cache-fidelity gate (mandatory):** on every ingestion, recalculate the untouched workbook and compare it with Excel's cached values. Only if every output matches within tolerance is the workbook marked *calculable*. Otherwise scenario results are **blocked** and the workbook is shown as "read-only understanding: calculations not verified", listing the cells that mismatch or are unsupported. This is the core trust mechanism, and it is what validated the prototype here.
3. **Optional cross-check:** if LibreOffice is present on the reviewer's machine, provide a "verify with LibreOffice" path using one isolated profile per run. It is not required for the MVP.
4. **Independent reference models** (like the one in §4) live **only in tests**, never in the runtime path.
