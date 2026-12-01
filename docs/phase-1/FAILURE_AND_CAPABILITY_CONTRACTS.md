# Capability & Failure Contracts

Finalises ARCHITECTURE_PROPOSAL §10.1 and §10.7 with the Phase 1 engine decision (LibreOffice). Types live in `contracts/models.py`: `CapabilityLevel`, `OperationCapability`, `RunStatus`, `ErrorCode`, `ApiError`.

## 1. Capability levels per input

| Level | Workbook | Tender PDF | Auction data |
|---|---|---|---|
| **L0 rejected** | Empty, wrong magic bytes, corrupt zip, encrypted, over limits, zip-bomb ratio | Not a PDF, encrypted, no text layer, over limits | Not xlsx/csv, no header found, over limits |
| **L1 structural** | Parsed: sheets, cells, formulas, names, merges, dependency graph, health scan | Page text and clauses | Table parsed, columns profiled, data-quality scan |
| **L2 semantic** | Concepts mapped (≥ 1 output metric and its driving inputs confirmed or high-confidence) | Facts extracted with citations | Columns mapped to the canonical schema (confirmed) |
| **L3 usable** | Engine available (canary passed) **and** the output path is calculable: no external refs, no non-iterative circularity, no unsupported function, no error values on the path, and the cache check passed or was acknowledged | Every allocation-rule parameter used by the replay is `verified` or has a *chosen* interpretation | Tariff, capacity, allocation or outcome present; losing bids present; ≥ 3 comparables after filtering |

## 2. Operations permitted per level (workbook)

Capability is assessed **per output path**: an unsupported cell blocks only the outputs that depend on it.

| Operation | L0 | L1 | L2 | L3 (path calculable) | L3 path, but cache mismatch not yet acknowledged |
|---|---|---|---|---|---|
| Structural inspection, formula view, dependency trace | ✗ | ✓ | ✓ | ✓ | ✓ |
| Model health scan and warnings | ✗ | ✓ | ✓ | ✓ | ✓ |
| Source-grounded explanation (agent, read-only tools) | ✗ | ✓ (structure only) | ✓ | ✓ | ✓ (cached values clearly labelled "as saved, unverified") |
| Read saved KPI values | ✗ | ✓ (labelled "cached, unverified") | ✓ | ✓ | ✓ (labelled) |
| Scenario, goal seek, sensitivity | ✗ | ✗ | ✗ | ✓ | ✗ (`BLOCKED: CACHE_MISMATCH`) |
| Correction preview (original vs corrected) | ✗ | ✗ | ✗ | ✓ | ✗ |
| Replay frontier and recommendation | ✗ | ✗ | ✗ | ✓ (also needs tender L3 and auction L3) | ✗ |

**Tender and auction inputs:**
- Tender facts and data-quality views are available from L1/L2.
- The replay needs L3 on both.
- If n < 3, the outcome is `INSUFFICIENT_EVIDENCE`. If any rule parameter used by the replay is unresolved, the outcome is `BLOCKED: INTERPRETATION_REQUIRED`.

## 3. Run statuses

| Status | Meaning | Output contract |
|---|---|---|
| `pending` | Queued | – |
| `running` | Executing; may emit progress | – |
| `succeeded` | All requested outputs computed and verified | Full result |
| `partial` | Some outputs withheld; each has an issue | Result plus `blocking_issues` for the withheld parts |
| `blocked` | Cannot proceed without user action (interpretation, mapping confirmation, cache acknowledgement) | `blocking_issues` required (enforced) |
| `failed` | Error; nothing usable | `ApiError` |
| `cancelled` | User-cancelled or timeout-killed (engine process group killed) | Reason |

Runs left `running` at startup are marked `failed` with reason `interrupted`.

## 4. Error codes and user-facing messages

| Code | HTTP | Retry? | User message (example) |
|---|---|---|---|
| FILE_EMPTY / FILE_CORRUPT / FILE_TYPE_MISMATCH | 422 | No | "This file isn't a readable Excel workbook." |
| FILE_ENCRYPTED | 422 | No | "This file is password-protected. Upload an unprotected copy." |
| FILE_TOO_LARGE / ZIP_BOMB_SUSPECTED / LIMIT_EXCEEDED | 413 / 422 | No | "This file exceeds the {limit} limit." |
| PDF_NO_TEXT_LAYER | 422 | No | "This PDF looks scanned (no text). OCR isn't supported." |
| MACROS_PRESENT | – (issue) | – | "Macros found. They are never run; calculations use formulas only." |
| EXTERNAL_REFERENCE | – (blocks path) | No | "{n} outputs depend on another file ({target}). They can't be calculated." |
| CIRCULAR_REFERENCE | – (blocks path) | No | "Circular reference between {cells}. Excel would need iterative calculation." |
| UNSUPPORTED_FUNCTION | – (blocks path) | No | "{fn} isn't supported. {outputs} are shown as saved values only." |
| CALC_ERROR_VALUE | – (blocks path) | No | "{cell} evaluates to an error ({code}); it feeds {outputs}." |
| CACHE_MISMATCH | 409 (blocked) | – | "Recalculated values differ from those saved in the file ({list}). Review before using scenarios." |
| ENGINE_TIMEOUT / ENGINE_FAILURE | 503 | Yes, once | "Calculation timed out / failed. Nothing was changed." |
| INPUT_NOT_EDITABLE | 422 | No | "{cell} is a formula, not an input." |
| GOAL_SEEK_NO_SOLUTION | – (partial) | No | "No tariff between {lo} and {hi} reaches {target}." |
| MAPPING_AMBIGUOUS / MAPPING_MISSING / UNIT_AMBIGUOUS | 409 (blocked) | – | "Confirm which cell is {concept}." |
| TENDER_RULE_CONFLICT / TENDER_RULE_MISSING / INTERPRETATION_REQUIRED | 409 (blocked) | – | "Clauses {a} and {b} disagree. Choose an interpretation (a suggestion is offered)." |
| INSUFFICIENT_HISTORY | – (outcome) | – | "Only {n} comparable auctions. Historical replay isn't shown." |
| DATA_QUALITY_BLOCKING | 409 (blocked) | – | "{n} auction values need confirmation (units, dates, duplicates)." |
| LLM_UNAVAILABLE / LLM_INVALID_OUTPUT / LLM_BUDGET_EXCEEDED | 503 / – | Yes (2×) | "AI explanation unavailable. Calculations are unaffected." |
| AGENT_STEP_LIMIT / UNGROUNDED_NUMBER | – | – | "Answer stopped at the step limit." / "⚠ This answer contains an unverified number." |
| UNAUTHENTICATED / NOT_FOUND / CONFLICT | 401 / 404 / 409 | – | Generic. Foreign resources always return 404 |
| INTERNAL | 500 | Yes | "Something went wrong (ref {request_id})." Details are logged server-side only |

## 5. Trust check (single engine, final)

| Situation | Verification status | Scenarios allowed? |
|---|---|---|
| Engine canary failed or LibreOffice missing | – | No (workbook stays L2; message names the prerequisite) |
| Recalc = cache on every output of the path | `verified_against_cache` | Yes |
| Recalc ≠ cache | `recalculated_cache_mismatch` | No, until the user acknowledges; then `user_acknowledged`, recorded in a run |
| No cache in file | `recalculated_no_cache` | Yes, with the label "not cross-checked against Excel" |
| Path not computable | `not_computable` | No |

**Limitation:** with one engine, a mismatch cannot be attributed (stale cache vs engine divergence). The UI states this explicitly instead of picking a side.
