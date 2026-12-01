# Architecture Proposal

Status: **reviewed 2026-11-29.** The stack is approved (DECISIONS D1–D5, D13). The calculation engine is **not locked** (D9) until the Phase 1 comparison. §10 adds the mandatory review requirements N1–N7. Nothing in this document has been implemented. The design favours the simplest structure that meets the requirements (REQUIREMENTS §2) within the 4–6 hour budget.

## 1. Principles

1. **The LLM interprets; deterministic code calculates.** The LLM labels, maps, plans and explains. Every number shown comes from the evaluator, the simulator or a parser.
2. **Structure first, semantics second.** The workbook is parsed into a format-independent graph. Semantic roles ("this is the tariff input") are a layer on top, each with evidence and a confidence level.
3. **Trust gates.** The cache-fidelity gate (FINANCIAL_MODEL_ANALYSIS §6) decides whether a workbook may produce scenario numbers at all.
4. **Immutable originals, isolated runs.** Uploads are hashed and stored read-only. Each run works on its own in-memory overrides.
5. **No sample-specific logic.** Sheet names and addresses appear only in test fixtures.

## 2. Overall system

```mermaid
flowchart LR
  UI[React + TS + Vite<br/>Bid workbench] -->|REST/JSON + SSE| API[FastAPI]
  API --> SVC[Services]
  subgraph SVC[Python core - pure, testable]
    ING[Ingestion<br/>xlsx / pdf / auction]
    KB[Knowledge base builder<br/>graph + semantic roles + issues]
    EVAL[Formula evaluator<br/>allowlist + cache-fidelity gate]
    SIM[Auction simulator<br/>replay + allocation rules]
    AG[Agent loop<br/>tool-calling, budgets]
  end
  AG -->|tools| EVAL & KB & SIM
  AG -->|HTTPS| LLM[(LLM provider)]
  API --> DB[(SQLite<br/>users, projects, runs)]
  SVC --> FS[(Local storage<br/>data/projects/&lt;id&gt;/)]
```

## 3. Technology decisions

| Decision | Why | Alternatives | Trade-offs | MVP? |
|---|---|---|---|---|
| **Python 3.12 + FastAPI** | Bonus stack (C2); good fit for numeric work; async for LLM I/O; OpenAPI for free | Flask, Django | FastAPI is light and familiar to reviewers | Yes |
| **Pydantic v2** | Schemas for LLM structured output, API contracts and knowledge-base entities | dataclasses + jsonschema | One source of truth for validation | Yes |
| **openpyxl** | Reads formulas *and* cached values (two loads), defined names, merged cells, comments, styles (blue-input convention), hidden state | Our stdlib parser (proven in Phase 0) | openpyxl is mature. Our parser stays as a fallback for the shared-formula and absolute-path edge cases we hit | Yes |
| **Formula evaluation: NOT LOCKED** | Candidates: Phase 0 prototype (558/558 on the sample only), `formulas`, LibreOffice headless, or a hybrid | – | Decided by evidence in `docs/phase-1/CALC_ENGINE_TEST_PLAN.md`. Whatever is chosen sits behind a `CalculationEngine` interface (`load`, `recalculate(overrides) → values + errors + unsupported`, `capabilities()`) so the rest of the system does not depend on the choice | Yes |
| **PDF: pypdf or pdfplumber**, with poppler `pdftotext` if present | Text plus page numbers; this tender is text-based | PyMuPDF (AGPL licence concern for a product), OCR (scanned files out of scope) | pdfplumber is better on tables; pypdf has no native deps | Yes (one of them) |
| **pandas** | Auction table normalisation and grouping | Pure Python | Small data; pandas mostly saves time | Optional; plain Python is fine |
| **numpy** | Vectorised sweeps (optional) | – | – | Optional |
| **SQLite + SQLAlchemy 2 + Alembic** | Required migrations (C8); zero-ops local DB; WAL mode handles concurrent readers | Postgres (needs a server) | Single writer, adequate for local multi-user | Yes |
| **LangGraph** | Graph-based agent orchestration | **Plain Python loop / state machine** | **Decided: not used (D3).** Plain Python with explicit run states | **No** |
| **LLM: Anthropic Claude** (default `claude-sonnet-5-5` for extraction and agent, `claude-haiku-5-5` for cheap labelling) via the official SDK; provider adapter interface | Strong tool use and structured output | OpenAI and others via the adapter | Cost logged per call (M12) | Yes |
| **React + TypeScript + Vite** | Bonus stack (C2); fast dev loop for the live-extension call | Next.js (unneeded SSR), Streamlit (fast but Python-only, weak on "TypeScript bonus") | Some extra UI effort | Yes |
| UI kit: Tailwind + a small component set; Recharts for the frontier and tornado | Speed | MUI | – | Yes |
| **Pytest** (+ hypothesis optional) | Unit, metamorphic and adversarial tests | – | – | Yes |
| Docker Compose | Reproducible run for reviewers | `make setup` with `uv` (locked) + `npm ci` (lockfile) | **Deferred (D4), then removed (D76, 2026-12-01).** Reproducibility comes from pinned versions, lockfiles and one documented command path. LibreOffice is a documented prerequisite | Removed |

## 4. File ingestion pipeline

```mermaid
flowchart TD
  U[Upload] --> V{Validate<br/>size, extension vs magic bytes,<br/>zip bomb limits, encryption}
  V -- reject --> E1[Failed: reason shown]
  V -- ok --> H[SHA-256, store read-only<br/>data/projects/id/originals/]
  H --> T{Type}
  T -- xlsx --> X[Parse: sheets, cells, formulas,<br/>cached values, names, merges,<br/>comments, styles, hidden]
  T -- pdf --> P[Page text + layout<br/>low-text page detection = scanned?]
  T -- xlsx/csv auction --> A[Header detection, column mapping<br/>LLM-suggested, user-confirmed]
  X --> KB[Workbook KB]
  P --> TR[Tender requirements<br/>with page + clause citations]
  A --> AU[Normalised auction records<br/>+ data-quality issues]
```

## 5. Excel understanding and recalculation

```mermaid
flowchart TD
  WB[Parsed workbook] --> G[Dependency graph<br/>precedents/dependents, ranges, names]
  G --> R[Structural roles<br/>input = constant referenced by formulas<br/>output = formula with no dependents<br/>calc = everything else]
  WB --> L[Label pairing<br/>row labels, column headers, unit cells,<br/>merged headers, number formats]
  R & L --> S[LLM semantic mapping<br/>schema: concept, cell, unit, confidence, evidence]
  S --> VAL{Validate mapping<br/>cell exists? role consistent?<br/>unit plausible? range check}
  VAL -- ambiguous --> HC[Ask user to confirm]
  VAL -- ok --> KB[(Model knowledge base)]
  WB --> GATE{Cache-fidelity gate<br/>recalc vs cached values}
  GATE -- pass --> CALC[Calculable: scenarios,<br/>goal seek, sensitivity enabled]
  GATE -- unsupported fn / mismatch / circular --> BLK[Understanding only:<br/>numbers blocked, reasons listed]
  G --> AUD[Audit rules<br/>hardcode in formula row, unused inputs,<br/>inconsistent ranges, % as whole number,<br/>hidden or superseded sheets, stale notes]
```

## 6. Agent orchestration

**Recommendation: one controlled tool-calling agent plus a deterministic pipeline.** Not multi-agent.

| Component | Responsibility | LLM needed? | Parallel? | Human confirmation |
|---|---|---|---|---|
| Ingestion (xlsx, pdf, auction) | Parse, validate, normalise | No | Yes, per file | No |
| Workbook structural discovery | Graph, roles, inventory, audit rules | No | – | No |
| Workbook semantic mapping | Map cells to financial concepts (tariff, capacity, CUF, IRR …) | **Yes** (labels vary across workbooks) | One call per sheet, in parallel | **Yes, for low-confidence or conflicting mappings** (for example, two IRR outputs) |
| Tender extraction | Section text → typed requirements with citations | **Yes** (schema-bound); numbers re-verified by regex against the cited page | Per section, in parallel | Flags conflicts |
| Auction column mapping | Header → canonical field | Yes (suggest) | – | **Yes, confirm** |
| Excel agent (chat and "explain") | Plan tool calls to answer questions | **Yes** | Sequential loop | No; read-only tools |
| Scenario, goal seek, sensitivity, simulation | Compute | **No** | Sweeps in parallel | No |
| Recommendation | Combine frontier, tender constraints and target IRR into a bid range | Rules compute the range; LLM writes the narrative grounded in the numbers | – | User sets the target IRR and risk appetite |

**Agent tools (allowlist):** `list_sheets`, `find_cells(query)`, `get_cell(ref)`, `trace_precedents(ref, depth)`, `trace_dependents(ref)`, `run_scenario(overrides, outputs)`, `goal_seek(input, output, target, bounds)`, `sensitivity(inputs, outputs, pct)`, `list_issues`, `tender_lookup(topic)`, `auction_replay(tariff, mw)`. Every tool validates cell references against the parsed workbook, refuses writes to anything other than mapped inputs, and returns values with their provenance.

**Safeguards:**
- JSON-schema structured outputs, validated with Pydantic, with up to 2 repair retries.
- Maximum 12 tool steps per question and a 60-second wall clock.
- A token budget per run, with cost logged in `runs.metrics`.
- Uploaded content passed only as quoted data inside delimited blocks. The system prompt states that document text is untrusted, and tools cannot reach the filesystem or network.
- Any number in the agent's prose must come from a tool result in the same run. A post-check scans numbers in the answer against the tool outputs and flags any that are ungrounded.

## 7. Financial and auction simulation

```mermaid
flowchart LR
  TG[Tariff grid<br/>e.g. ceiling-0.4 … ceiling, step 0.01] --> EV[Evaluator: equity IRR,<br/>min DSCR per tariff]
  TG --> RP[Historical replay:<br/>insert bid MW at tariff into each<br/>comparable tender, apply allocation rules]
  TR[Tender rules: min/max MW,<br/>ceiling, allocation, partial award] --> RP
  RP --> WS[Win share k/n,<br/>expected MW awarded]
  EV & WS --> FR[Frontier: return vs chance]
  TGT[User: target IRR, min DSCR] --> REC[Bid range:<br/>walk-away = min tariff meeting targets<br/>aim = tariffs balancing win share]
  FR --> REC
```

## 8. Users, projects and isolation

**Three tables:**
- `users(id, username UNIQUE, password_hash, token_version, created_at)` (auth design in §10.6)
- `projects(id, user_id FK, name, created_at, files JSON [{kind, filename, sha256, path, size}], knowledge JSON, status)`
- `runs(id, project_id FK, kind [ingest|kb|scenario|goalseek|simulation|agent], status [queued|running|succeeded|partial|blocked|failed], input JSON, output JSON, issues JSON, metrics JSON [ms, tokens, cost], started_at, finished_at)`

Three tables are sufficient. Knowledge-base entities, issues and requirements are JSON documents validated by Pydantic. They are not queried relationally.

| Concern | Handling |
|---|---|
| User isolation | `user_id` comes **only** from the verified session token, never from the request body or query string. Every query is scoped by it. The API resolves the project through its owner and returns 404 (not 403) for anything foreign |
| Storage | `data/projects/<project_uuid>/originals/` (read-only, hashed) and `derived/` (JSON). No path built from user input; filenames sanitised |
| Concurrent runs | Each run loads the immutable parsed workbook and applies overrides in memory, so there is no shared mutable state. CPU-bound evaluation runs in a process pool (`ProcessPoolExecutor`, size = cores − 1) |
| Concurrent LLM calls | asyncio with a global semaphore (for example 4) and per-run budgets |
| DB contention | SQLite WAL, short transactions, `busy_timeout` |
| Interrupted runs | On startup, any run left as `running` is marked `failed: interrupted`. Runs are idempotent and can be re-run |
| Original integrity | SHA-256 stored at upload and re-checked before each run |
| LibreOffice (if ever enabled) | One `-env:UserInstallation` profile per run in a temp dir, with a timeout and kill |

**Limitations:**
- Single machine only.
- SQLite allows a single writer, which is fine for tens of users.
- Local authentication only: no password reset, SSO or rate limiting beyond a basic login delay.
- The process pool is shared, so a heavy workbook can delay others; this is mitigated by per-run timeouts.

## 9. End-to-end data flow

```mermaid
sequenceDiagram
  actor BM as Bid manager
  participant UI
  participant API
  participant Core
  participant LLM
  BM->>UI: Create project, upload RfS, model, history
  UI->>API: POST /projects/{id}/files
  API->>Core: validate + hash + parse (run: ingest)
  Core->>LLM: semantic mapping, tender extraction (schema)
  Core-->>API: KB + issues + gate status
  UI-->>BM: Model understanding, tender facts, data issues; confirm ambiguous mappings
  BM->>UI: Target IRR 14%, capacity 200 MW
  UI->>API: POST /runs (simulation)
  API->>Core: tariff sweep (evaluator) + historical replay
  Core-->>UI: Frontier + recommended range + assumptions + evidence
  BM->>UI: "Why does IRR drop at 2.58?"
  UI->>API: agent run, tools only
  API-->>UI: Answer with cited cells and tool trace
```

## 10. Additions from the Phase 0 review (mandatory N1–N7)

### 10.1 Capability levels and support matrix (N6)

Every uploaded file gets a capability level. The UI shows it, and downstream features check it. Nothing above the achieved level is ever shown.

| Level | Workbook | Tender PDF | Auction data |
|---|---|---|---|
| **L0 rejected** | Not a readable `.xlsx`/`.xlsm`; encrypted; over limits; zip-bomb guard tripped | Not a PDF; encrypted; no text layer (scanned); over limits | Not `.xlsx`/`.csv`; no detectable header; over limits |
| **L1 structural** | Sheets, cells, formulas, names, merges, graph, health scan | Page text with page numbers; clause segmentation | Table parsed; columns profiled; data-quality scan |
| **L2 semantic** | Concepts mapped (tariff, capacity, IRR …) with confidence; ambiguities confirmed | Facts extracted with citations; numbers re-verified by regex on the cited page | Columns mapped to the canonical schema (confirmed); normalisation proposals reviewed |
| **L3 usable** | **Calculable**: the engine supports every formula on the output path and the trust check (§10.7) passes, so scenarios, goal seek and sensitivity are enabled | **Simulation-ready**: every allocation-rule parameter is verified or has a user interpretation | **Replay-ready**: tariff, capacity, award or outcome, tender capacity, losing bids present, and ≥ 3 comparables after filtering |

Features depend on levels. The frontier needs workbook L3 + tender L3 + auction L3; otherwise the run is `BLOCKED` with the missing items listed. Tender facts and data-quality views work from L1/L2.

### 10.2 Financial model health scanner (N1)

Pure functions over the parsed workbook and dependency graph. Each finding carries:
- `detector`
- `class` (`confirmed_defect` | `review_required`)
- `severity`
- `cells[]`
- `evidence`: the formulas, values, or pattern expected vs found
- `impact`: quantified only when it can be computed deterministically
- `suggested_correction`: optional, never auto-applied

| Detector | Signal (generic) | Class |
|---|---|---|
| Disconnected assumption | Input-like constant (labelled row with unit or note, input styling, or inside an inputs block) with **zero dependents** | confirmed_defect ("has no effect"); whether it *should* be wired is review_required |
| Pattern break | In a contiguous row or column run of formulas sharing one R1C1 form, a cell holds a constant or a different form | confirmed_defect (anomaly); impact computed by evaluating with the pattern formula as a *proposed* correction |
| Range coverage | Aggregate or financial function (`IRR`, `NPV`, `XIRR`, `SUM`, `MIN`, `AVERAGE` …) whose range covers fewer periods than the row's time axis, or than sibling aggregates over parallel rows | review_required |
| Unit and percent representation | Label, unit cell or comment says "%" while the value is > 1 and consumers divide by 100; percent format on values > 1; mixed scale words (lakh/crore/mn) on one calculation path | review_required |
| Hidden or stale assumptions | Hidden sheets, rows or columns holding input-like values; labels matching superseded/old/backup/v\d; referenced → higher severity | review_required (confirmed_defect if a live output depends on a sheet labelled superseded) |
| Contradicting notes | Text cells that state a number next to an output concept ("last run gave 2.57") compared with the recalculated value. LLM may *extract* the claim; the comparison is deterministic | review_required |
| Broken references | `#REF!` in formulas or names; missing sheets; names resolving to `#REF!`; external links | confirmed_defect |
| Calculation errors | Error values from the engine or in cached values; IRR non-convergence | confirmed_defect |
| Horizon mismatch | A term-like input (years) with no dependents while the time axis length is fixed | review_required |
| Suspicious relationships | Configurable plausibility rules: DSCR < 1.0 in any period; IRR outside [−50%, 100%]; cost rows with inconsistent sign; tax on negative profit; depreciation life ≠ project horizon; unused defined names | review_required |
| Cache inconsistency | Engine result ≠ cached value (§10.7) | review_required until triangulated |

Thresholds live in one configuration module. Nothing references sample names, addresses or values. A CI grep check enforces this.

### 10.3 Auction data-quality scanner (N2)

Each normalised cell is stored as:

`{source_value, source_ref (sheet!cell), normalized_value, unit, transformation, confidence, status: applied|proposed|rejected}`

| Check | Detection | Default action |
|---|---|---|
| Duplicates | Exact-row hash; near-duplicates on (tender, bidder, capacity, tariff) | Exact: drop the copy with a record. Near: proposed |
| Mixed tariff units | Magnitude clusters (for example values 100× the median of the column or tender); unit words in headers or remarks (paise, ₹/MWh) | Proposed conversion, confirmed per tender |
| Mixed currencies | Currency tokens in headers, cells or remarks; implausible magnitude | Proposed; never converted without an FX rate supplied by the user |
| Dates | Excel serials, multiple text formats; day/month ambiguity check (both ≤ 12) | Unambiguous: applied with record. Ambiguous: proposed |
| Missing fields | Per required canonical field | Field unavailable, so dependent features are reduced (e.g., no ceiling) |
| Invalid values | Negative capacity, award > quoted, final tariff > own opening bid, award flag vs MW mismatch, outcome inconsistent with the stated allocation rule | Flagged; row excluded from replay only with a record |
| Bidder identity | Normalised legal name (suffix stripping, case, punctuation); clusters proposed | Proposed merges; replay works per recorded name unless confirmed |
| Rule conflicts | Bid above the tender's stated ceiling; capacity outside min/max; non-multiple capacities | Flagged |
| Comparability | Category, technology, offtake (C&I vs DISCOM), unit (MW vs MW×hours), date window | Comparable set shown with an inclusion reason per auction |
| Sufficiency | n comparables < 3 → replay disabled; < 10 → low-evidence badge | – |

### 10.4 Original vs corrected model (N3)

```mermaid
flowchart LR
  ORIG[(Original workbook<br/>immutable, hashed)] --> PARSE[Parsed graph]
  PARSE --> V0[View: original]
  C[Corrections log<br/>projects.knowledge.corrections] -->|approved only| OV[Overlay]
  PARSE --> OV --> V1[View: corrected]
  V0 & V1 --> CMP[Scenario comparison<br/>side-by-side KPIs + deltas]
```

- Correction record: `{id, issue_id, cell, kind: value|formula, original, proposed, rationale, status: proposed|approved|rejected|reverted, created_by, decided_by, timestamps}`.
- Every status change is also written as a `runs` row (`kind=correction`), giving an append-only audit trail.
- The engine evaluates `original` or `original ⊕ approved corrections` in memory. The file is never edited.
- Reverting removes the correction from the overlay; tests assert outputs are bit-equal to the original.
- Exporting a corrected *copy* (new file with a change-log sheet) is P1. The original is never overwritten.

### 10.5 Recommendation outcomes, no-bid, replay disclosure (N4, N5)

```mermaid
flowchart TD
  A{Workbook L3, tender L3,<br/>auction L3?} -- no --> BLK[BLOCKED<br/>list missing items / interpretations]
  A -- yes --> W[Walk-away tariff W<br/>min tariff with IRR ≥ target and DSCR ≥ covenant<br/>on chosen view: original or corrected]
  W --> R[Replay over tariff grid<br/>k of n with allocation per tariff]
  R --> E{n ≥ 3?}
  E -- no --> IE[INSUFFICIENT_EVIDENCE<br/>show W and descriptive history only]
  E -- yes --> C{Any tariff ≥ W with<br/>k/n ≥ user threshold?}
  C -- no --> NB[NO_BID<br/>binding constraint explained +<br/>what-would-need-to-change analysis]
  C -- yes --> BR[BID_RANGE<br/>W … highest tariff meeting threshold]
```

- **Target IRR, DSCR covenant and the competitiveness threshold (k/n)** are user inputs. There are no hidden defaults; every value shown is labelled as an assumption.
- **What would need to change** (user-initiated, deterministic): goal seek on selected drivers (capex, CUF, interest rate, debt share, target IRR) to bring W down to the highest competitive tariff. Results are shown as required changes, not recommendations.
- **Wording (fixed):** "Received an allocation in *k* of *n* comparable historical auctions under the stated replay assumptions."
- **Mandatory disclosure fields:** `source_synthetic`, `n`, `comparability_criteria`, `historical_rule_differences`, `cni_examples_present`, `competitor_assumption` ("final historical tariffs held fixed; no e-RA response modelled"), `tie_assumption`, `partial_allocation_assumption`, `interpretations_used`.
- **Tender rule set** is typed. Each parameter carries `value`, `status: verified|conflicting|missing`, `citations[]` and `interpretation` (user-chosen, with a timestamp). Any `conflicting` or `missing` parameter used by the replay makes the run `BLOCKED` until resolved. Example: 2% bound rounding.

### 10.6 Authentication (N7)

- `POST /auth/register`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`.
- Passwords hashed with `hashlib.scrypt` (stdlib; n=2¹⁴, r=8, p=1, 16-byte salt); constant-time compare.
- Session: an HMAC-SHA256-signed token `{uid, token_version, exp}` (stdlib `hmac`), 12-hour expiry, sent as an **HttpOnly, SameSite=Strict** cookie.
- Secret from `PERCOLLATE_SECRET_KEY`, or generated once into `data/secret.key` (mode 0600, git-ignored).
- Logout and "log out everywhere" increment `users.token_version`, which invalidates existing tokens.
- A FastAPI dependency `current_user()` is required on every route except register and login. Repository functions take `user_id` from it and always filter on it. Foreign or unknown IDs return 404.
- No new tables, no auth library, no OAuth.

### 10.7 Calculation trust check (revised: the cache is evidence, not truth)

The cached values in an uploaded file may be stale, absent or wrong. The trust check therefore **triangulates** instead of assuming the cache is correct.

| Situation | Result |
|---|---|
| Engine recalculation = cached values on the output path | `verified_against_cache`, L3 |
| Engine ≠ cache, and a second independent engine (if the hybrid is adopted) agrees with the first engine | `cache_stale`, L3, flagged |
| Engine ≠ cache, and no second engine or the engines disagree | `BLOCKED`: the user sees both values and may explicitly accept "recalculated values, unverified" (recorded) |
| Cache absent | `unverified_no_cache`: second engine if available, otherwise explicit user acceptance |
| Unsupported function, circular or external reference on the output path | Numbers withheld for affected outputs; never approximated, never produced by the LLM |

The final form depends on the Phase 1 engine decision (D9).
