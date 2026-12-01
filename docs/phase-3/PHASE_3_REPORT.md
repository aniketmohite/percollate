# Phase 3 Report: Generic Excel Intelligence, Model Health Scanner and Financial Calculation Tools

**Status: complete.** Awaiting approval. Nothing is committed; Phase 4 has not started.

Semantic understanding is **not** complete. Inputs and outputs are explicit, user-confirmed cell mappings. Automatic concept mapping is Phase 4.

## 1. Approved Phase 2 adjustments (implemented and regression-tested)

| Decision | Implementation | Test |
|---|---|---|
| D21: reject macro workbooks at upload | `MACROS_PRESENT` 422 for macro content types or a `vbaProject.bin` part; nothing is stored | `test_unsafe_packages` (3 macro variants) |
| D22: selftest job off by default | `enable_diagnostic_jobs=False`; the test suite enables it explicitly | `test_diagnostic_job_disabled_by_default` |
| D23: external references inspectable, never calculated | Upload marks the workbook calculation-ineligible; analysis adds an `external_reference` issue blocking baseline, scenario and goal seek; links are never resolved | `test_external_reference_workbook_inspectable_but_not_calculable` |
| D24–D26 | Contracts v1.1, `session_version`, single process, Docker in Phase 6, openpyxl for structure only | Decision log updated |

## 2. Workbook ingestion (`app/workbook/ingest.py`, `xmlread.py`)

openpyxl reads the structure; it is never used to calculate. A streaming stdlib reader reads saved values from uploads and fresh values from LibreOffice output.

**Discovered:**
- sheets, with order, visibility and used range;
- populated, constant and formula cells, with the original formula text;
- saved formula values, with an explicit `null` where absent;
- data types;
- number formats, classified as percent, date, currency or number;
- font and fill (input-styling evidence);
- merged ranges;
- workbook- and sheet-scoped defined names;
- Excel tables with their headers;
- data-validation rules;
- comments;
- hidden rows and columns;
- calculation settings (mode, iterative calculation);
- external links (parts and relationships);
- array formulas;
- data tables and pivots, flagged as unsupported or cached-only.

Only cells present in the file are iterated, which keeps sparse sheets cheap: a cell at `ZZ5000` costs one entry.

**Limits** (configurable): uncompressed sheet XML, sheet count, populated cells and formula count. Exceeding one produces a `blocked` run with a `LIMIT_EXCEEDED` reason, never a silent partial result.

## 3. Supported and unsupported structures

| Supported (tested) | Detected and reported, not resolved |
|---|---|
| Arbitrary sheet names (spaces, `&`, parentheses, quotes), any order, relocated blocks, horizontal or vertical layouts, merged headers, hidden sheets, workbook- and sheet-scoped names, whole-row and whole-column ranges, Excel tables (resolved conservatively to the whole table), iterative workbooks, missing saved values, about 48k formulas | `INDIRECT`/`OFFSET` targets (coverage marked *partial*), external references (calculation blocked), unresolved names, tables or sheets, data tables, pivot refresh, macros (rejected at upload) |

Passing these tests is **not** universal Excel compatibility.

## 4. Dependency analysis (`app/workbook/graph.py`, `refs.py`)

**Parser:** a string-literal-aware tokenizer for cell and range refs (absolute or relative, quoted sheets), rows and columns, names, structured references, external refs and functions. Relative normalisation (R1C1-style) supports the pattern checks.

**Range handling:** ranges expand only to the populated cells they cover, through a per-sheet row index. A range covering more than 50k populated cells is kept as a range and lowers the coverage rating.

**Queries:**
- precedents or dependents to depth N;
- leaf inputs;
- shortest dependency path;
- cycles (iterative Tarjan), with iterative-calculation settings respected: an iterative loop is `info`, a non-iterative one a confirmed defect.

**Coverage:** reported as `complete` or `partial`, with reasons.

## 5. Health scanner (`app/workbook/health.py`)

Every finding carries:
- a stable uuid5 id;
- a category and severity;
- cell references with excerpts;
- evidence;
- its class: `confirmed_defect` (provable from structure) or `suspected_issue` (needs business judgement);
- impact;
- a suggestion (never applied);
- the operations it blocks.

| Detector | Generic signal |
|---|---|
| D: Formula errors | `#REF!` in formula text; saved error values (root versus propagated); unresolved references; **fresh** errors after recalculation, with root-cause attribution and LibreOffice's own error codes |
| A: Disconnected assumptions | A labelled numeric constant with zero dependents **and** input evidence (input styling or a unit cell). Sequences such as years or indices and descriptive numbers are excluded. Reported as a suspected issue, with `structurally_disconnected = confirmed` or `unknown` (when coverage is partial) |
| B: Formula patterns | Dominant R1C1 pattern (≥ 4 cells and ≥ 60% of a row or column series). A constant **inside** the series is a confirmed defect, a missing cell is suspected, and a different formula is suspected. Edge (first or last period) differences are not flagged. The expected formula is shown via openpyxl's `Translator` |
| C: Calculation ranges | An aggregate or financial function whose 1-D range stops before adjacent populated cells, excluding totals over the same series. Sibling formulas are given as evidence. Business intent is stated as uncertain |
| E: Units and percentages | A % label, unit or comment with a stored value between 1 and 100 and no % format (whole-number percent), noting whether consumers divide by 100; percent-formatted values above 100% |
| F: Hidden or competing assumptions | Labelled values on hidden sheets matched to visible labelled values by token similarity, reported only when the values differ; severity is higher if the hidden value is live |
| G: Verification discrepancies | After a baseline: fresh versus saved values (tolerance max(1e-9, 1e-7·\|x\|)), with both values and provenance kept |
| Structural | Circular references (respecting iteration); external references |

**Not implemented:** detection of outdated written notes (for example "last run gave 2.57"). It needs text-claim extraction, deferred to Phase 4.

## 6. Actual findings on the supplied workbook (14, all generic)

| Sev. | Detector | Location | Finding |
|---|---|---|---|
| high | Pattern (confirmed) | `CashFlow!I10` | Hardcoded −14 inside a 24-cell formula series; expected formula shown |
| medium | Range | `Returns!C9` → `CashFlow!AB26` | IRR range `C26:AA26` stops before 1 populated cell (sibling equity IRR covers `C27:AB27`) |
| medium | Disconnected | `Inputs!C13`, `Inputs!C28`, `Returns!C11` | PPA term, insurance and target IRR are not used by any formula |
| medium | Percent | `Inputs!C21`, `Capex!D11` | Whole-number percentages (9.25, 8.9); consumers divide by 100 |
| low | Competing | `Inputs_old_v2!C4…C10` | 7 superseded hidden values that differ from visible inputs (all unused). One pairing, "Capex (INR Cr/MW)" with "Capex multiplier", is a heuristic mismatch shown as suspected |

These match Phase 0 findings F1, F2, F3, F5, F6 and F9, plus the target IRR. Missed: F4 (the stale "2.57" note; no note detector yet) and F7 (levered tax in project cash flow, which is a business-method judgement). The baseline adds no G or D issues: all 558 formulas match the saved values.

## 7. False-positive testing (generated fixtures with independent answer keys, `tests/wbfactory.py`)

- **Defects injected:**
  - a hardcoded value in a series;
  - a missing formula;
  - a truncated IRR range;
  - a disconnected labelled input;
  - a whole-number percentage;
  - a competing hidden value;
  - a `#REF!`;
  - a division by zero (fresh error).
- **Layouts:** default; renamed and reordered sheets; offset (+6 rows, +3 columns); named ranges (workbook- and sheet-scoped).
- **Recall:** **7/7 structural defects in all 4 layouts**. The division by zero is found after the baseline, in the calculation tests.
- **Clean twins:** 3 layouts that keep valid exceptions: a special first-year formula, per-row total columns, a year-header sequence, a descriptive "Model version 3", and a hidden archive with identical values. Result: **0 findings of any kind**.
- **Single-defect runs:** 7 TP, 0 FN, **0 FP**.
- **During development:** one false positive (a per-row total treated as omitted data) was found and fixed generically.

## 8. LibreOffice production integration (`app/calc/engine.py`, `libreoffice.py`)

Promoted from the Phase 1 spike after review and rewritten in production code (spike modules are not imported). Each run has:
- its own temp directory and profile copy (from the hardened template: forced recalculation, macros disabled, link updates never);
- explicit argv with no shell;
- a hard timeout with process-group kill;
- output integrity checks (sheet set unchanged, outputs present).

**Batching:** up to 25 scenario copies per soffice process.

**Bug found and fixed:** on a *run-level* timeout, killing the child process did not kill soffice, which runs in its own session. The engine now records its process-group ids and the runner kills them before cleanup (tested: no orphans, no leftover temp files).

**Other behaviour:**
- The startup canary still passes.
- Calculation is refused before invoking LibreOffice for ineligible workbooks (external references or failed upload checks).
- If LibreOffice is unavailable, structural features keep working and calculations return 503 `ENGINE_UNAVAILABLE`.

This is hardening plus process isolation, **not** an OS sandbox.

## 9. Baseline results (supplied workbook; LibreOffice 26.8.3.1)

| Metric | Fresh value | Independent reference (Phase 0) | Verification |
|---|---|---|---|
| Equity IRR | 14.2107% | 14.2107% | verified_against_cache |
| Project IRR (workbook range) | 11.3447% | 11.3447% | verified_against_cache |
| Min DSCR | 1.30928 | 1.30928 | verified_against_cache |
| All formula cells | 558 | – | **558 verified, 0 mismatched, 0 fresh errors** |

Status semantics are preserved:
- `verified_against_cache`: fresh value equals the saved value.
- `recalculated_no_cache`: files without saved values, such as openpyxl-generated ones, are **never** called verified.
- `recalculated_cache_mismatch`: blocks scenarios until acknowledged.
- `acknowledged_unverified`: display status after acknowledgement. The stored verification stays `mismatch`.

## 10. Scenarios and goal seek (all checked against independent references in tests)

**Batch:** one request with 6 independent scenarios; equity IRR shown.

| Scenario | Engine | Reference |
|---|---|---|
| Tariff 2.70 | 15.2616% | 15.2616% |
| Tariff 2.62 (baseline again) | 14.2107%, Δ = 0 | 14.2107% |
| Capacity 100 MW | 13.9770% | 13.9770% |
| Interest 10.25% | 13.2167% | 13.2167% |
| Debt 60% | 13.0523% | 13.0523% |
| Capex ×1.10 | 11.5205% | 11.5205% |

- **Percent convention:** a `percent_points` entry for the whole-number-percent cell gives the same result as entering the stored value. The same entry is rejected (`UNIT_AMBIGUOUS`) where the convention is unknown.
- **Goal seek (14% equity IRR):**
  - Method: a batched 9-point grid, then batched interpolation refinement, with monotonicity checked on the grid.
  - Result: **2.603877** (reference 2.603878), residual −6.6e-8, **19 recalculations in 3.6 s**.
  - Unreachable target (99%): outcome `unreachable` with the achieved range; **no answer is invented**.
  - Multiple brackets are reported as `ambiguous`, without a single answer.
- **Independent W1 model:** scenario tariff 2.80 and goal seek match `reference.py` (goal seek within 5e-5).

## 11. Original versus corrected model

The corrections are 25 explicit **approved** formula patches, defined in the test fixture rather than app logic. Each one sets O&M as the series formula minus insurance (`Inputs!$C$18*Inputs!$C$28`) across `CashFlow!D10:AB10`. That replaces the year-6 hardcode and wires insurance in.

Each patch was checked against its precondition (expected original content) and against the formula safety rules.

| | Original | Corrected | Independent reference |
|---|---|---|---|
| Equity IRR | 14.2107% | **13.6303%** | 13.6303% |
| Tariff for 14% equity IRR | 2.6039 | **2.6483** | 2.6483 |

- Corrected runs report `applied_corrections` (25 ids).
- Remaining warnings: issues on unpatched cells.
- The original file's hash is unchanged.

**Correction safety:**
- Unapproved corrections are never applied.
- `approve`, `reject` and `revert` follow strict transitions, each recorded as an append-only `correction_event` run.
- Rejected formula patches: `WEBSERVICE`, external refs, DDE (`cmd|…`), unknown sheets and names, and `#REF!`.
- Shared-formula anchors are refused.

## 12. API endpoints (all under `/api/projects/{pid}/workbooks/{source_id}`, ownership- and version-scoped)

**Analysis and inspection:**
- `POST /analysis`
- `GET ` (summary and calculation eligibility)
- `GET /sheets`
- `GET /cells?sheet=&range=` (≤ 2,500 cells)
- `GET /dependencies?cell=&direction=precedents|dependents|leaf_inputs&depth=`
- `GET /dependencies/path?from=&to=`
- `GET /issues?severity=&offset=&limit=`

**Baseline:**
- `POST /baseline`
- `GET /baseline/values?cells=` (fresh versus saved versus verification, ≤ 200 cells)
- `POST /baseline/acknowledge`

**Mappings, scenarios and goal seek:**
- `POST /mappings`
- `POST /scenarios`
- `POST /scenarios/batch` (≤ 50 scenarios)
- `POST /goal-seek`

**Corrections:**
- `POST /corrections`
- `POST /corrections/{id}/decision`
- `POST /compare`

**Runs:** calculations are background runs, read through the existing `/runs` endpoints.

**Never exposed:** filesystem paths, LibreOffice options, arbitrary jobs.

## 13. Frontend

The project page has a **Financial model** section that shows only backend data:
- analyse and re-analyse;
- recalculate (baseline);
- worksheet, formula and saved-value counts, hidden sheets, dependency coverage, calculation eligibility;
- verification status in plain language, with an "acknowledge differences" action;
- health findings with severity, "Issue" versus "Check", location, expected formula and suggestion;
- a basic scenario form (explicit input and output cells, baseline versus scenario, delta).

The TypeScript build passes.

**Not built:** a worksheet grid inspector (time). Nobody has clicked through the UI by hand yet. The live API flow behind it was smoke-tested through the Vite proxy: analysis 0.6 s, baseline 1.5 s (verified), scenario 1.2 s.

## 14. Automated tests: `69 passed in 63 s`

- **Phase 2 regression:** 41 tests, including the new macro rejection and diagnostic-off tests.
- **Structure, graph and health:** 14 tests:
  - ingestion of metadata, formats, merges, hidden sheets, names and sparse cells;
  - limits;
  - saved values;
  - same-sheet, cross-sheet, name, sheet-scoped name, range, whole-column, table and dynamic references;
  - circular references with and without iteration;
  - 20k-row bounded graph;
  - injected defects in 4 layouts;
  - clean twins in 3 layouts;
  - detection-rate summary.
- **Workbook API without LibreOffice:** 9 tests:
  - summary, inspection, dependencies and issues;
  - engine-unavailable degradation;
  - mapping validation;
  - correction validation and transitions;
  - a cross-user matrix of 10 routes;
  - stale after replacement, and replacement during analysis;
  - a non-workbook source;
  - an external-reference workbook.
- **LibreOffice calculations:** 5 tests:
  - the supplied workbook end to end;
  - the independent model;
  - stale cache blocking until acknowledged, staying unverified;
  - fresh errors and 5 invalid-input cases;
  - concurrent scenarios, timeout cleanup and orphan check.

**Phase 1 engine regression:** the LibreOffice matrix re-run is identical to Phase 1, with 0 silent wrong results (§17).

## 15. Performance (measured, `backend/scripts/benchmark_workbook.py`)

| Operation | Supplied workbook (558 formulas) | Scale workbook (47,902 formulas) |
|---|---|---|
| Ingest / graph / health | 16 / 4 / 14 ms | 364 / 434 / 1,139 ms |
| Baseline recalculation and comparison | 0.78 s | 1.42 s |
| Single scenario | 0.70 s | 0.71 s |
| Batch of 10 scenarios | 1.56 s | 3.39 s |
| Goal seek (19 recalculations) | 3.58 s | – |
| Peak RSS: worker / LibreOffice | 52 MB / 268 MB | 144 MB / 199 MB |

## 16. Concurrency and security

- 3 concurrent scenario runs each matched a sequential rerun.
- A run-level timeout produced `RUN_TIMEOUT`, with no temp directory left and no orphaned soffice.
- Cross-user access returned 404 on analysis, inspection, dependencies, baseline, mappings, scenarios and correction approval.
- A source replaced during analysis leaves the result marked stale; the run snapshot pins the version.
- Every calculation job re-verifies the source SHA-256 before use.
- Inputs are restricted to confirmed constant cells; formula cells are refused.
- Patches apply only to copies.

## 17. Original file integrity

- `assessment-files/` checksums: 4/4 OK.
- Held-out seal: intact, never opened.
- Phase 1 fixtures are used read-only.
- **Phase 1 LibreOffice matrix rerun** (regression, 23 fixtures, 379 checks): 366 correct, 4 correct rejections, 5 safely blocked, 3 different-error, 1 skipped, **0 incorrect**. Identical to Phase 1.

## 18. Files

**Created:**
- `backend/app/workbook/{refs, xmlread, ingest, graph, health, patching, ops, kb}.py`
- `backend/app/calc/engine.py`
- `backend/app/api/workbooks.py`
- `backend/scripts/benchmark_workbook.py`
- `backend/tests/{wbfactory, reference_models, test_workbook_structure, test_workbook_api, test_workbook_calc}.py`
- `frontend/src/features/workbook/WorkbookPanel.tsx`
- this report

**Modified:**
- `backend/pyproject.toml` and `uv.lock` (openpyxl)
- `app/core/config.py`, `app/services/uploads.py`, `app/workers/{runner, jobs}.py`, `app/api/sources.py`, `app/main.py`
- tests (conftest, uploads, runs)
- frontend client, types, project page, styles
- `.env.example`, `DECISIONS.md`, `IMPLEMENTATION_ROADMAP.md`

## 19. Elapsed time

**Phase 3:** 00:05–00:29, **about 0:24**, against the 80-minute time-box.

**Running total:** **about 1:53** (Phase 0 through Phase 3).

## 20. Remaining limitations

- No semantic concept mapping yet (Phase 4). Mappings are explicit cells.
- No outdated-note detector.
- Competing-assumption matching is a token heuristic.
- Table refs resolve to the whole table.
- `INDIRECT`/`OFFSET` targets are unknown, so coverage is partial.
- Data tables and pivots are not recalculated.
- LibreOffice error codes may differ from Excel's.
- Goal seek assumes a continuous output between grid points. It detects sign changes on a 9-point grid, so roots closer together than the grid spacing could be missed (they are reported only if visible on the grid).
- Correction patches are single-cell value or formula patches; shared-formula anchors are refused.
- The knowledge base is in project JSON plus disk artifacts, with single-process locking.
- Nobody has clicked through the UI by hand.

## 21. Decisions requiring approval

1. Accept `/baseline/values` as an additional bounded endpoint. It was needed to show fresh versus saved values with provenance.
2. Store issue lists and summaries in `projects.knowledge_base`, with full structure, graph and baseline values on disk under `analysis/<source_id>/`.
3. Defer the outdated-note detector to Phase 4, where LLM extraction of the claim plus a deterministic comparison fits naturally.
4. Keep correction audit events as `runs` rows of type `correction_event` (no new table).
