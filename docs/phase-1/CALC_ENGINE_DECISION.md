# ADR-001: Production Calculation Engine

**Status:** proposed, for approval · **Date:** 2026-11-29 · **Evidence:** [CALC_ENGINE_COMPARISON](CALC_ENGINE_COMPARISON.md), [CALC_ENGINE_TEST_RESULTS](CALC_ENGINE_TEST_RESULTS.md)

## Decision

**Primary and only production engine: LibreOffice Calc headless**, pinned to the version recorded at setup (tested: 26.8.3.1).

It is invoked as a sandboxed subprocess and wrapped by one `CalculationEngine` adapter. **No secondary engine** runs in production. Independent Python reference models exist **only in tests**.

## Why

1. Correctness came first: **0 silent wrong results in 379 checks**, the only candidate with that result.
2. Failure detection: every unsupported or invalid case came back as an error value or a rejection. None were invented.
3. Unfamiliar workbooks: 205/205 on structural variations, including sheet-scoped names, and 112/112 on independent models. It has the broadest function coverage (OFFSET, INDIRECT, LET, FILTER, XLOOKUP, iterative circularity).
4. Isolation and security: it runs in a separate process with a per-run profile, macros disabled, link updates set to never, and no shell. It made no file read or network request in the probes, and it never sees credentials.
5. Performance is the weakest point but is manageable (see §Performance), and is ranked 6th of 7 in your priorities.

## Rejected alternatives

| Option | Why not |
|---|---|
| Phase 0 prototype | A silent `ROUND` error; about 7% coverage of an independent model; extending it means re-implementing Excel |
| `formulas` | A silent 0.0 on absolute external refs; follows relative external refs to the local filesystem; XIRR precision outside Excel's spec; no sheet-scoped names; 3.1 GB and 10 s per recalc at about 50k formulas |
| Hybrid (B fast path + C verify) | Doubles the engine surface. B's failure modes would need guards anyway, and LibreOffice batching already makes sweeps fast enough |

## How it is used (binding requirements for Phase 3)

1. **Invocation:**
   - `subprocess.Popen([soffice, -env:UserInstallation=file://<run-profile>, --headless, --norestore, --nologo, --nodefault, --nolockcheck, --convert-to, xlsx, --outdir, <run>/o, <inputs…>])`
   - list arguments only, never a shell;
   - a new session with process-group kill on timeout;
   - per-run temp dir and per-run profile copied from a hardened template;
   - `try/finally` cleanup.
2. **Hardened profile** (`registrymodifications.xcu`):
   - `OOXMLRecalcMode=0` (always recalculate on load: this is mandatory, because LibreOffice otherwise trusts the cache);
   - `MacroSecurityLevel=3`, `DisableMacrosExecution=true`;
   - external-link update `Link=2` (never).
3. **Startup self-check (canary):** recalculate a bundled workbook whose cached value is deliberately wrong. If the output still equals the wrong cache, the engine is marked **unavailable** and no numbers are produced. This catches mis-configured installs. (It is the W6 test, reused.)
4. **Inputs:** overrides are byte-patched into a **copy**, on constant cells only. Formula cells are refused (`INPUT_NOT_EDITABLE`). Approved correction patches (N3) are applied the same way to a copy. The original file is never opened for writing.
5. **Batching:** a tariff sweep or goal-seek grid is written as N scenario copies and converted by **one** soffice process (measured: 25 scenarios in 2.85 s). Goal seek uses a batched bracketing grid followed by one batched refinement, plus a verification recalc. Target: under 5 s, shown with progress.
6. **Concurrency:** a bounded pool of at most 3 concurrent soffice processes (configurable). Each job has its own profile and temp dir. Runs are asynchronous (`runs.status`). Tested correct at 4 and 8 parallel processes.
7. **Limits:** 60 s per invocation (configurable; scaled to N for batches); upload and cell limits enforced *before* the engine runs; temp-dir cleanup verified.

**Structural guards in our own parser, before the engine** (engine-independent, so the user gets the reason rather than a bare error code):
- macros present → `MACROS_PRESENT` (never executed);
- external references (`externalLinks/` parts or `[..]` refs) → affected outputs not computable (`EXTERNAL_REFERENCE`);
- circular references found in our dependency graph → `CIRCULAR_REFERENCE`, unless the workbook enables iterative calculation (then the result is labelled "iterative");
- functions outside the documented supported list (e.g. `LAMBDA`) → `UNSUPPORTED_FUNCTION`, listing the affected outputs.

**Error values:** reported as `CALC_ERROR_VALUE`, carrying LibreOffice's code and the cell. We do **not** claim Excel-identical error codes, because 3 of 9 differ.

**Trust check:** cached values are compared with the recalculated values on the output path. A mismatch produces `recalculated_cache_mismatch`, and scenario numbers stay withheld until the user acknowledges the listed differences. Cached values are evidence, never truth. With a single engine we cannot triangulate a mismatch; we disclose that rather than hide it.

## Supported scope (documented, not universal)

| Supported | Not supported, detected and blocked |
|---|---|
| `.xlsx` (and `.xlsm` with macros ignored) | Encrypted or password-protected files; corrupt packages; `.xls`/`.xlsb` (P2) |
| All functions exercised in the corpus: arithmetic, IF/IFS/AND/OR/NOT/IFERROR, SUM/SUMIF(S)/SUMPRODUCT/COUNTIF, MIN/MAX/AVERAGE, ROUND/ROUNDDOWN, INDEX/MATCH/VLOOKUP/HLOOKUP/XLOOKUP, OFFSET/INDIRECT, LET, FILTER, DATE/EDATE/EOMONTH/YEAR/DAYS/YEARFRAC, PMT/NPV/XNPV/IRR/XIRR | `LAMBDA` and other functions LibreOffice reports as errors; external links; circular references without the iterative flag |
| Workbook- and sheet-scoped defined names; hidden sheets; renamed, reordered or relocated structure | Data tables (what-if), pivot refresh, VBA/UDFs, Power Query |
| Up to about 50k formulas at about 1 s per recalc (measured) | Larger workbooks: allowed up to the configured cell limit with a timeout, otherwise rejected |

Functions not exercised in the corpus are **"not verified"**, not "supported". The adapter reports any error value they produce.

## Performance

| Operation | Measured |
|---|---|
| Single scenario | about 0.5–0.7 s |
| 25-point tariff sweep | about 3 s (batch) |
| Goal seek | about 3–5 s (batched) |
| 48k formulas | about 1.1 s |

The 2 s goal-seek target is not met sequentially. It is handled with asynchronous runs, progress display, batching, and result caching keyed on `(workbook sha256, approved patches, overrides)`. Correctness is not traded for speed.

## Consequences

- LibreOffice becomes a **documented system prerequisite**: macOS `brew install --cask libreoffice`; Debian/Ubuntu `apt-get install -y libreoffice-calc`; path override via `SOFFICE`. The app degrades to L2 (no numbers) with a clear message if it is missing.
- About 160–265 MB RAM per concurrent calculation, which bounds the pool size.
- Docker remains deferred (D4). LibreOffice's size is one more reason not to bundle it.
