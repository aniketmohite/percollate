# Architecture (final, v1)

A **modular monolith**: one FastAPI process plus a bounded process pool for CPU and LibreOffice work, SQLite, local storage, and a React SPA. There are no microservices, queues, graph or vector databases, or orchestration frameworks.

This supersedes the overlapping parts of `docs/phase-0/ARCHITECTURE_PROPOSAL.md`. Contracts: [DATA_CONTRACTS](DATA_CONTRACTS.md). Capability and failure rules: [FAILURE_AND_CAPABILITY_CONTRACTS](FAILURE_AND_CAPABILITY_CONTRACTS.md).

## 1. Modules and boundaries

Python package `backend/app/`. Each module exposes plain functions or classes over contract types. Lower layers never import higher ones.

| Module | Responsibility | Interface (main functions) | Depends on | Must not |
|---|---|---|---|---|
| `contracts` | Pydantic v1 contracts | models | – | contain logic beyond invariants |
| `files` (validation) | Size limits, magic bytes, zip-bomb ratio, encryption detection, sha256, immutable storage | `validate_and_store(user, project, upload) -> SourceDocument` | contracts, storage | parse business content |
| `workbook.ingest` | Parse xlsx: cells, formulas, cached values, names (both scopes), merges, styles, hidden state, comments | `parse(path) -> ParsedWorkbook` | openpyxl (+ stdlib fallback) | evaluate formulas |
| `workbook.structure` | Dependency graph, structural roles (input, calc, output), time-axis detection, label and unit pairing, function inventory, external, circular and unsupported detection | `analyze(parsed) -> WorkbookStructure, Graph` | ingest | use sample names or addresses |
| `workbook.semantics` | Map cells to concepts (LLM-suggested, schema-validated, checked against graph facts); confirmation flow | `suggest(structure) -> [FinancialAssumption/Metric]`, `confirm(...)` | structure, llm | write numbers |
| `calc.engine` | `CalculationEngine` adapter (LibreOffice): canary, batch recalc of copies with overrides and patches, timeouts, cleanup | `recalc(src, scenarios[]) -> [values]`, `health()` | files (read-only), soffice | touch originals; accept formula-cell overrides |
| `calc.trust` | Cache-vs-recalc check, verification status, path capability | `assess(structure, recalc) -> OperationCapability[]` | engine, structure | hide mismatches |
| `calc.ops` | Scenario, sweep, goal seek (batched bracketing), sensitivity | `scenario()`, `sweep()`, `goal_seek()`, `sensitivity()` | engine, trust | run when not permitted |
| `health` | Model health detectors (N1) | `scan(structure, graph, values) -> ValidationIssue[]` | structure, calc (optional for impact) | auto-correct |
| `corrections` | Patch lifecycle (propose, approve, reject, revert), overlay application, comparison | `propose()`, `decide()`, `overlay(view)` | contracts, calc.ops | apply without approval |
| `tender` | PDF text and pages, clause segmentation, LLM extraction into `TenderRequirement` plus regex re-verification, rule-set assembly, interpretation recording | `extract(pdf) -> [TenderRequirement]`, `rule_set(reqs, interpretations)` | llm, pypdf/pdfplumber | apply a suggested interpretation |
| `auction.normalize` | Column mapping (synonyms plus LLM suggestion plus confirmation), data-quality scanner (N2), provenance-preserving normalisation | `profile()`, `map_columns()`, `normalize() -> [AuctionRecord], issues` | contracts, llm | apply ambiguous conversions |
| `auction.replay` | Comparable selection, allocation under the rule set, k/n per tariff, disclosure | `replay(records, rules, bid) -> points, disclosure` | normalize, tender | emit probabilities |
| `recommend` | Combine the sweep (IRR, DSCR) and replay into an outcome (`BID_RANGE`, `NO_BID`, `INSUFFICIENT_EVIDENCE`, `BLOCKED`); what-would-need-to-change | `recommend(request) -> SimulationResult` | calc.ops, replay | force a positive bid |
| `agent` | Tool-calling loop over an allowlisted read-only toolset; budgets; grounding check | `ask(project, question) -> AgentExecution` | llm, structure, calc.ops, tender, replay | store chain-of-thought; write anything except run records |
| `llm` | **Provider-agnostic** layer (Phase 4 extension, see §5): application-owned `LLMProvider` interface; adapters for the OpenAI Chat Completions, Anthropic Messages and Gemini protocols over one SSRF-guarded `httpx` client; capability detection; normalised errors, usage and pricing | `LLMProvider.chat/stream/list_models`, `build_provider(ProviderConfig)` | httpx | receive secrets in prompts; treat document text as instructions; switch provider silently |
| `persistence` | SQLAlchemy models (users, projects, runs), repositories that always take `user_id`, Alembic | `ProjectRepo.get(user_id, project_id)` … | SQLAlchemy | expose unscoped queries |
| `auth` | Register, login and logout; scrypt; HMAC session cookie; `current_user` dependency | FastAPI dependency | stdlib | trust client-supplied user ids |
| `runs` | Async run lifecycle on a bounded `ProcessPoolExecutor`; status, progress, interruption recovery | `submit(kind, fn, input) -> run_id` | persistence | share mutable state between runs |
| `api` | Routers, request validation, `ApiError` mapping, request ids | REST JSON | everything above | return stack traces |
| `frontend` (React + TS + Vite) | 4 pages (Option B): Model, Tender, Market data, Bid decision, plus an agent side panel | REST client generated from OpenAPI | api | compute any financial number |

## 2. Request flow: upload to verified recommendation

```mermaid
sequenceDiagram
  actor U as Bid manager
  participant FE as React SPA
  participant API as FastAPI (auth: cookie)
  participant RUN as runs (process pool)
  participant WB as workbook.* / health
  participant CALC as calc.* (LibreOffice)
  participant TD as tender
  participant AU as auction.*
  participant REC as recommend
  U->>FE: login, create project, upload 3 files
  FE->>API: POST /projects/{id}/files (multipart)
  API->>API: files.validate_and_store (L0 checks, sha256, read-only)
  API->>RUN: submit ingest runs (one per file)
  RUN->>WB: parse → structure → health (L1)
  RUN->>CALC: canary + baseline recalc of a COPY → trust check (L3 per path)
  RUN->>WB: semantics.suggest (LLM) → mapping proposals (L2 pending confirmation)
  RUN->>TD: pages → extraction + regex verify → rule set (conflicts flagged)
  RUN->>AU: profile → column map proposals → data-quality issues
  FE-->>U: Model / Tender / Market pages: findings, proposals, confirmations needed
  U->>FE: confirm mappings, choose interpretations, approve or reject corrections, acknowledge cache mismatch
  U->>FE: target IRR, DSCR covenant, capacity, competitiveness threshold
  FE->>API: POST /projects/{id}/runs {kind: simulation}
  API->>RUN: submit
  RUN->>CALC: batched tariff sweep on original and/or corrected view
  RUN->>AU: replay over the grid under the chosen rule set
  RUN->>REC: outcome + disclosure + what-would-need-to-change
  FE-->>U: Bid decision page (frontier, outcome, binding constraints, caveats)
```

## 3. Execution model and isolation

- **Workers:** `ProcessPoolExecutor(max_workers=cores-1)` for CPU work, plus a semaphore limiting concurrent soffice processes (default 3).
- **Per run:** a fresh temp dir `data/tmp/<run_id>/`, a fresh LibreOffice profile copied from the hardened template, and `finally:` cleanup. No module-level mutable state.
- **Storage:** `data/projects/<project_uuid>/originals/` (chmod 0444, sha256 re-checked before each use) and `derived/`. Paths are always server-generated.
- **Ownership:** every repository call takes `user_id` from `auth.current_user`. Foreign ids return 404. Runs inherit ownership from their project.
- **DB:** SQLite in WAL mode, `busy_timeout`, short transactions; three tables (D2).
- **LLM:** asyncio semaphore (default 4 in flight); per-run token budget; costs recorded in `runs.metrics`.

## 4. What changed from the Phase 0 proposal

- The engine is decided: LibreOffice only, with batching and a canary.
- The trust check is simplified to a single engine with user acknowledgement (§5 of the failure contracts).
- Option B surfaces: 4 pages, a minimal agent panel, single-cell value or formula correction patches, one held-out pair.
- LibreOffice is a system prerequisite. Python 3.12 is pinned for the backend, because 3.15 lacks wheels for numpy and scipy.

## 5. LLM provider layer (Phase 4 extension, provider-agnostic)

```
agent/loop.py, semantic/llm_review.py ──▶ app/llm (types · errors · base.LLMProvider · retry · pricing · capabilities)
                                             │ build_provider(ProviderConfig)
                    ┌────────────────────────┼─────────────────────────┐
     adapters/openai_protocol.py   adapters/anthropic_protocol.py   adapters/gemini_protocol.py
     OpenAI, DeepSeek, OpenRouter,       Anthropic Messages          Gemini generateContent
     Groq, Ollama, LM Studio, other
                    └──────── netguard.GuardedTransport (resolve → check → pin IP, no redirects) ──── httpx
```

- **Business code depends only on `app/llm`.** Messages, tool calls and results, usage and capabilities are provider-neutral types. Provider wire formats exist only inside the adapters.
- **Provider resolution** (`services/ai.provider_for_user`): the server configuration from the environment or `.env` (provider, model, key, endpoint), else unavailable. End users cannot choose providers or supply keys, and there is no automatic fallback.
- **Capabilities** (text, native tools, structured output, streaming, usage, context window) come from model metadata and bounded probes, never from the provider name. The agent requires verified native tool calling. Structured output falls back to prompt mode, with the same strict application-side validation.
- **Agent runs.** Calculations still go through the run process pool and LibreOffice. The agent records the provider, model, requests, tool calls, tokens (unknown when not reported) and cost (unknown without a configured price).
- **Endpoint security.** Endpoints are administrator-configured only. Metadata and link-local ranges are never allowed, connections are pinned to the checked address, and redirects are refused.

## 6. Tender, market and bid simulation (Phase 5)

Same modular monolith: no new services and still three tables. New packages under `backend/app/`:

| Package | Responsibility | Key functions |
|---|---|---|
| `tender.document` | PDF → pages (physical number, printed label), lines without repeated headers/footers, two-column split, clauses and their page spans, sections/annexes, tables (with cross-page continuation), identifiers, dates, revision mentions, related documents, deferred references; scanned-page detection; optional local OCR (off by default); quote lookup | `parse_pdf`, `find_quote` |
| `tender.layout` / `tender.ocr` (closure) | Reading order from word positions: column gutter, two-column prose regions, tables in row order, footnotes, uncertain-order flags. Optional Tesseract OCR for pages without reliable text: orientation, deskew, word confidences, suspicious-character flags; OCR words go through the same layout engine | `analyse`, `ocr_page`, `status` |
| `tender.catalog` / `tender.extract` | Generic requirement catalogue (35 concepts) and deterministic extraction: sentences with provenance → candidates → consolidation (agreement, conflicts, illustrations excluded, figures-vs-words, threshold inclusivity, amendments) → missing items → structural checks (unresolved clause/annex references, duplicate labels, referenced-but-absent documents, deferred information) → interpretations | `run` |
| `tender.llm_extract` | Staged AI extraction (relevance-ranked bounded context; extraction call; consistency-review call) with application-side quote and value verification and deterministic-precedence merge | `run`, `verify`, `merge` |
| `tender.rules` / `tender.compliance` | `AuctionRuleConfig` from verified requirements + current user decisions (unresolved / missing fields listed); deterministic compliance checks incl. cross-source checks against confirmed workbook concepts | `build`, `check` |
| `market.ingest` / `market.comparables` | Table and header discovery (incl. two-row headers), synonym column mapping, normalisation with provenance and proposals, data-quality checks; comparable selection with reasons, statistics, dataset summary | `build`, `select`, `market_stats`, `dataset_summary` |
| `auction.engine` / `auction.replay` | Deterministic allocation with execution trace; conditional outcomes for untimed ties; historical replay ("k of n"), rule-difference check, disclosure | `allocate`, `our_outcome`, `replay_point` |
| `bid.simulate` / `bid.recommend` / `bid.service` / `bid.hooks` | Bid simulation job (replay + LibreOffice frontier at full and partial capacities + financial levers), recommendation, preflight and blockers, knowledge-base hooks | `bid_simulation`, `recommend`, `preflight`, `submit_simulation` |
| `agent.bid_tools` / `agent.untrusted` | 18 agent tools for tender, market and bidding; code-level handling of untrusted document text | `BID_TOOLS`, `sanitize_result`, `filter_answer` |

**Flow.** Upload → `tender_analysis` / `market_analysis` runs (child processes; results persisted by post-run hooks before the run reports success) → the user resolves interpretations and data proposals in the UI (only route) → `GET /bid/readiness` (preflight blockers) → `bid_simulation` run (replay is in-process Python; every financial value is a LibreOffice recalculation of a patched copy) → recommendation with evidence → the project-level agent can read all of it and run the same jobs, but cannot decide anything for the user.

**Closure additions.** OCR-derived or uncertain-layout values are `suggested` until confirmed; material rules the tender does not state require an explicit choice; unsupported auction mechanisms block; decision policies are persisted with each simulation; a continuous break-even is computed by bisection with recalculation next to the discrete walk-away; readiness reports OCR capability separately.

**Controls enforced in code, not prompts.** Decision endpoints exist only for authenticated users; preflight blocks simulation on unresolved rules, undecided data proposals, failed eligibility, unconfirmed model concepts, unverified baselines or an unavailable engine; agent overrides are labelled what-ifs; tender and dataset text that looks like instructions to an AI is withheld from the model and echoes are removed from answers.
