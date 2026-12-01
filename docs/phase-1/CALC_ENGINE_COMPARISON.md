# Calculation Engine Comparison

Evidence: [CALC_ENGINE_TEST_RESULTS.md](CALC_ENGINE_TEST_RESULTS.md), with raw data in `spikes/phase-1/results/`. Criteria are listed in the priority order you set.

**Corpus:** 24 fixtures and 379 checks per engine.
- The supplied workbook.
- 7 variants of an independently structured project-finance model.
- 32 function examples.
- Structural mutations.
- 4 cache states.
- Circular, external, unsupported and error workbooks.
- Corrupt and encrypted files.
- A 48k-formula scale workbook.
- Concurrency and security probes.

Expected values come from independent Python references (cross-checked against 6 Microsoft documentation examples) and hand derivation, never from an engine under test.

| Criterion | A: Phase 0 prototype | B: `formulas` 1.3.4 | C: LibreOffice 26.8.3.1 headless | D: Hybrid |
|---|---|---|---|---|
| Tests attempted (matrix) | 379 | 379 | 379 | (composition of B/C) |
| Correct | 51 | 330 | **366** | – |
| Correct rejection of invalid file | 4 | 4 | 4 | – |
| Safely blocked | 317 | 39 | 5 | – |
| Different error code (still an error) | 5 | 0 | 3 | – |
| **Incorrect (silent wrong)** | **1** (`ROUND(2.675,2)` → 2.67) | **5** (XIRR off by 6.2e-8, outside Excel's documented 1e-8) | **0** | – |
| Skipped: no independent reference (module-price scenario, kept for engine agreement only) | 1 | 1 | 1 | – |
| **Sum** | **379** | **379** | **379** | – |
| Outside the matrix: security probe (separate fixture) | – | **+1 silent wrong**: absolute-path external ref → 0.0, no flag | 0 | – |
| Supplied workbook (W0) | 16/16 | 16/16 | 16/16 | – |
| Independent workbooks | 8/112 (no DATE, PMT, XIRR, lookups…) | 111/112 | **112/112** | – |
| Structural variations | 5/205 | 171/205 (**sheet-scoped defined names unsupported**: 30 blocked) | **205/205** | – |
| Cache conditions (valid, missing, stale, wrong) | 17/17 | 17/17 | 17/17 | – |
| Unsupported and erroneous | 9/28 | 19/28 | 20/28 | – |
| Circular, non-iterative | flagged (CIRCULAR) | output **missing** (not computed); `circular=True` → `#CIRC!` | `#VALUE!` (flagged, reason lost) | – |
| Circular, iterative flag set | flagged | missing / `#CIRC!` | **solved correctly** (752.688) | – |
| External reference | flagged | **reads local files via relative path; silent 0.0 via absolute path** | `#N/A`; no file read; no network | – |
| Unsupported functions | most functions | `OFFSET` → #NAME?, `LAMBDA` → #VALUE! | `LAMBDA` → #VALUE!; everything else in the corpus supported (OFFSET, INDIRECT, LET, FILTER, XLOOKUP, IFS, YEARFRAC, SUMIFS …) | – |
| Error-code fidelity | n/a | 9/9 exact | 6/9 exact; 3 differ but are still errors (`#REF!`→`#NAME?`, IRR `#NUM!`→`#N/A`, SQRT(−1) `#NUM!`→`#VALUE!`) | – |
| Recalc, sample / W1 | 4 ms / – | 65 / 49 ms | 694 / 478 ms (process start dominates) | – |
| Goal seek (6–7 recalcs), sample / W1 | 9 ms / – | 357 / 247 ms | 4.9 / 2.9 s sequential; **about 3 s via batch grid** (25 scenarios per process = 114 ms each) | – |
| 48k-formula workbook | blocked (recursion) | load 27.7 s, recalc 10 s, **3.1 GB RSS** | load 1.0 s, recalc 1.1 s, 195 MB | – |
| Memory (typical) | about 30 MB | 145–155 MB per process | 160–265 MB per soffice process | – |
| Concurrency (10 jobs, 2 users, failure and timeout) | n/a (in-process) | all correct, isolated, 4 workers | all correct, isolated, 4 **and** 8 workers; timeout killed the process group; no orphans | – |
| Temp disk per run | 0.3 MB | about 0 | 0.2–0.4 MB (profile copy plus scenario files) | – |
| Installation | none | pip; 25 packages incl. numpy, scipy; 287 s on Py 3.12 (no 3.15 wheels) | `brew install --cask libreoffice`: 94 s, 808 MB; Linux `apt-get install libreoffice-calc` | both |
| Maintenance | we own every function (Excel semantics are a long tail) | third-party; small maintainer base; EUPL licence | mature, large community; MPL-2.0 | both |
| Security | in-process, no I/O | **follows external links to the local filesystem**; in-process with uploaded content | separate process, hardened profile (macros disabled, link updates never), no shell, timeouts, per-run profile; `WEBSERVICE` made no request | union of both |

## Reading the matrix

- **A is out.** It returns a silent wrong value on a basic function and covers about 7% of an ordinary independent model. Extending it would mean building Excel, which you ruled out.
- **B is fast but unsafe as the primary engine.**
  - It returns silent wrong values in two ways: external references, and XIRR precision.
  - It can read local files through external references.
  - It does not support sheet-scoped names, which are common in real models.
  - Its memory use explodes at about 50k formulas.

  Each of these could be patched around with guards, but the patches add the complexity the hybrid was supposed to avoid.
- **C is the most correct and the safest.** It produced 0 silent wrong results, solved iterative circularity, supports the broadest set of functions, gives OS-level isolation, and handles scale in a predictable way. Its costs are latency (about 0.5–0.7 s per single recalc) and an 808 MB system dependency.
- **D (hybrid) is not justified.** The only candidate fast enough to pair with C is B, and B's failure modes are exactly the ones a hybrid would need to guard against. Adding it would double the engine surface for a latency gain that batching mostly delivers anyway.

Passing this finite suite does **not** prove universal Excel compatibility. It establishes a documented supported scope and demonstrates safe failure on the cases tested.
