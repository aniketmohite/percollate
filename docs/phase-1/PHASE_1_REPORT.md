# Phase 1 Report: Calculation Engine Evaluation and Architecture Contracts

**Status: complete and approved (2026-11-29).**

> **Count correction (made at Phase 2 start):** the per-engine totals in the Phase 1 closure message left out one category. Each engine had 1 check with no independent reference, so the shown categories summed to 378, not 379. Reconciled from `spikes/phase-1/results/totals.json`, all three now sum to 379:
>
> | Engine | Correct | Correct rejection | Safely blocked | Different error code | Incorrect | Skipped (no reference) |
> |---|---|---|---|---|---|---|
> | Prototype | 51 | 4 | 317 | 5 | 1 | 1 |
> | `formulas` | 330 | 4 | 39 | 0 | 5 | 1 |
> | LibreOffice | 366 | 4 | 5 | 3 | 0 | 1 |
>
> The additional `formulas` silent 0.0 came from the separate security probe, not the 379-check matrix. The conclusion is unchanged.

## Summary

Three engines were tested on 24 fixtures (379 checks each) against independent expected values:
- the Phase 0 prototype,
- `formulas` 1.3.4,
- LibreOffice 26.8.3.1 headless.

The fixtures include an independently structured project-finance model, metamorphic variants, cache states, error and unsupported cases, a 48k-formula workbook, concurrency and security probes.

| Engine | Silent wrong results | Other notes |
|---|---|---|
| LibreOffice | **0** | Broadest coverage (205/205 structural, 112/112 independent); solves iterative circularity; fully isolated in concurrency at 4 and 8 processes; no external file reads or network requests |
| Prototype | 1 | – |
| `formulas` | 5, plus a silent 0.0 on external refs | Reads local files through relative external references |

**Recommendation:** LibreOffice as the single production engine, with batching (25 scenarios in about 3 s), a hardened per-run profile, a canary self-check, structural guards and asynchronous runs. No hybrid.

Data contracts v1.0, the capability and failure contracts, and the modular-monolith architecture are finalised.

## Deliverables

| File | Content |
|---|---|
| [CALC_ENGINE_COMPARISON.md](CALC_ENGINE_COMPARISON.md) | Matrix over all criteria |
| [CALC_ENGINE_TEST_RESULTS.md](CALC_ENGINE_TEST_RESULTS.md) | Generated results: totals, categories, every non-correct check, cache signals, performance, concurrency, security |
| [CALC_ENGINE_DECISION.md](CALC_ENGINE_DECISION.md) | ADR-001: decision, rejected options, binding usage rules, supported scope |
| [DATA_CONTRACTS.md](DATA_CONTRACTS.md) | v1.0 entities and invariants (code: `spikes/phase-1/contracts/models.py`, schema: `schema_v1.json`) |
| [FAILURE_AND_CAPABILITY_CONTRACTS.md](FAILURE_AND_CAPABILITY_CONTRACTS.md) | L0–L3, per-path operation permissions, run statuses, error codes and messages, trust check |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Module boundaries and interfaces, request flow, execution and isolation model |
| `spikes/phase-1/` | Fixtures (spec, generator, references, 24 generated files, expected.json), harness (common interface plus 3 adapters, matrix, bench, concurrency, report), hardened LibreOffice profile, contracts, sealed held-out set, machine-readable `results/`, reproducible setup (`README.md`, `requirements-eval.lock.txt`) |
| Updated | `docs/phase-0/DECISIONS.md` (D9 proposed, D16–D19), `docs/phase-0/IMPLEMENTATION_ROADMAP.md` (actual time, Option B re-estimate) |

## Verification performed

- Original checksums matched at the start and at the end of Phase 1.
- Reference functions agree with 6 Microsoft documentation examples to ≤ 1e-8.
- The full matrix, performance runs and concurrency runs were executed; results are recorded in `results/`.
- Contract self-test: 16/16.
- Held-out seal hashes unchanged, and no engine was run on them.
- No orphaned soffice processes and no leftover temp files after the runs.

## Risks and limitations

- A finite suite is not proof of Excel compatibility. Functions outside the corpus are "not verified" and rely on runtime error reporting.
- No Excel locally, so genuine Excel caches were simulated by byte patches.
- With a single engine, a cache mismatch cannot be attributed (stale cache vs engine divergence). It is disclosed, and the user must acknowledge it.
- LibreOffice latency: about 0.5–0.7 s per single recalc, and goal seek about 3–5 s even with batching, which is above the 2 s target. Mitigated with asynchronous runs, progress and caching.
- 808 MB system prerequisite.
- 3 of 9 error codes differ from Excel. We report the engine's code without claiming Excel equivalence.
- The macro restriction is configured but was not tested with a real malicious macro. External-link tests used formula-level refs, not full `externalLink` parts.
- Held-out fixtures are developer-authored, and their own correctness is unverified until unsealed.
- The projected total of about 6:07 (1:12 spent plus 4:55 remaining) is slightly above the 6 h guidance.
