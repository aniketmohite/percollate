# Requirements traceability

Each requirement of the original Percollate take-home assignment, mapped to what was built, where it lives, how to demonstrate it, the evidence, and the known limits.

Paths are relative to the repository root. "Walkthrough" means the reviewer walkthrough in the [README](../README.md#reviewer-walkthrough).

## Areas to build

### 1. Excel ingestion

**Requirement:** make sense of workbooks without assuming a fixed template: sheets, tables, formulas, named ranges, merged headers, hardcoded values, units. Must be reliable and robust on an unseen workbook.

**Built**
- Streaming, template-free structural analysis covering:
  - sheets (including hidden), used ranges, formulas and saved values;
  - workbook- and sheet-scoped defined names, merged and multi-row headers;
  - hardcoded values inside formula series;
  - unit and percent conventions.
- A cell-level dependency graph.
- Limits are enforced before anything is loaded.
- Macros and external links are never executed or followed; such files are stored but marked calculation-ineligible.

**Where:** `backend/app/workbook/` (`ingest.py`, `xmlread.py`, `graph.py`, `refs.py`), `backend/app/services/uploads.py`

**Demonstrate:** walkthrough step 5 (Financial model → *Analyse workbook*), then *Spreadsheet inspector* (any cell: formula, saved and recalculated value, precedents and dependents).

**Evidence**
- [Phase 3 report](phase-3/PHASE_3_REPORT.md).
- [Phase 6A report](phase-6/PHASE_6A_REPORT.md): held-out and public workbooks, sealed by hash before use.
- Clean-copy setup check: equity IRR matched an independent oracle.
- Tests: `backend/tests/test_workbook*.py`, `test_phase6a*.py`.

**Known limits**
- Only `.xlsx`/`.xlsm` are accepted; `.xls`/`.xlsb`, encrypted files, data tables, pivots, VBA and Power Query are detected and blocked.
- Most generalisation evidence comes from development-generated variants plus a few public workbooks.

### 2. The Excel agent

**Requirement:** build an understanding of the model: which inputs drive which outputs, which assumptions matter, what looks wrong. Act on it: run scenarios, find a breakeven, explain a number. Chat should not be the main output; show what the agent understands. Depth of understanding, knowledge base, speed, correct numbers.

**Built**
- A per-workbook **knowledge base**:
  - concept discovery for 28 renewable-project concepts, with evidence, confidence and unit normalisation;
  - ambiguous concepts are listed for confirmation, never guessed;
  - worksheet roles and dependency paths.
- **Model health:**
  - formula errors, broken series, incomplete ranges, disconnected inputs, percent conventions, competing hidden assumptions, circularity, external links;
  - outdated notes and a methodology review.
- **Actions**, all on **LibreOffice recalculations** of a copy:
  - scenarios, sensitivity batches;
  - adaptive goal seek, which reports every solution, invalid regions and unreachable targets;
  - grouped corrections with preview, approval and an original-versus-corrected comparison.
- An **AI assistant** that calls the same typed tools and never does arithmetic itself. It has budgets, a grounding check that flags numbers not traced to a tool result, and a full trace.

**Where:** `backend/app/semantic/`, `backend/app/workbook/` (`health.py`, `kb.py`, `patching.py`, `ops.py`), `backend/app/calc/`, `backend/app/agent/`, `backend/app/llm/`, `frontend/src/features/workbench/`

**Demonstrate**
- Financial model → *Summary* ("What this model is", key results and assumptions).
- *Assumptions & mappings* (confirm an ambiguous concept).
- *Model health*.
- *Scenarios & goal seek*: the tariff for a 14% equity IRR (walkthrough step 7).
- *Ask the assistant*.

**Evidence**
- [Phase 4 report](phase-4/PHASE_4_REPORT.md) (semantic metrics, live AI cases).
- Phase 6C walkthrough: goal seek **2.6039 INR/kWh** for 14% equals the independently verified value; equity IRR 14.21% equals the recalculated value.
- About 1 s per recalculation and 25 scenarios in one engine batch (Phase 1).

**Known limits**
- Concept discovery uses a fixed catalogue; other inputs are listed as "other labelled inputs".
- AI explanations are checked for ungrounded numbers but not proven correct.
- Live answer quality was measured on OpenAI `gpt-5.4-mini` only.

### 3. Tender context and bid simulation

**Requirement:** extract what matters from the RfS (capacity limits, eligibility, auction rules, timelines, penalties, guarantees), combine it with the market history and the bid model, simulate the auction, recommend a bid range, and show the trade-off between the chance of winning and the return.

**Built**
- **Tender**
  - Generic PDF ingestion: printed and physical pages, clauses, tables, two-column layout, optional local OCR.
  - 35 requirement concepts, each with a **verbatim quotation verified on its page**: capacity limits, EMD, PBG, fees, net worth, CUF, PPA term, timelines, auction rules.
  - Conflicts, missing information and amendments are surfaced.
  - The user records decisions where the tender is silent or contradictory.
  - Deterministic compliance checks: "unknown" is never "passed".
- **Market**
  - Template-free auction-history ingestion with a quality report.
  - Material normalisations (e.g. paise → INR) wait for the user's decision.
  - Comparable-auction selection with reasons.
- **Simulation**
  - A deterministic auction engine with an execution trace.
  - Historical replay of each candidate tariff under the tender's rules.
  - A LibreOffice-recalculated bid frontier: equity IRR versus allocation frequency, including partial awards.
  - A continuous break-even, levers and alternative capacities.
- **Recommendation:** Bid range / No bid / Insufficient evidence / Blocked, with evidence and assumptions.

**Where:** `backend/app/tender/`, `backend/app/market/`, `backend/app/auction/`, `backend/app/bid/`, `frontend/src/features/bid/`

**Demonstrate:** walkthrough steps 4, 8, 9 and 10. Tender → citations and decisions; Market → quality and proposals; Bid decision → frontier charts, *Auctions* → *Trace*.

**Evidence**
- [Phase 5 report](phase-5/PHASE_5_REPORT.md).
- Phase 6C walkthrough with the supplied files:
  - at a **14%** target: **No bid** (walk-away 2.61, competitive ceiling 2.54, allocation in 7 of 13 comparables);
  - at **12.5%**: **bid range 2.49–2.54 INR/kWh**;
  - compliance at 200 MW: 8 met, 5 cannot be checked from these files.

**Known limits**
- **"Chance of winning" is shown as a historical allocation frequency** ("allocation in k of n comparable auctions"), deliberately not as a probability.
- Replay holds competitors' historical tariffs fixed and cannot model live e-RA behaviour.
- The supplied auction file declares itself synthetic and has no C&I auctions, so results describe that dataset.

### 4. The UI

**Requirement:** the user is a non-technical bid manager, short on time and responsible for a large amount of money. It must be intuitive, trustworthy, and usable without the author present.

**Built**
- One project workspace with six sections (Overview, Documents, Tender, Financial model, Market, Bid decision). Each shows its readiness and the number of open decisions.
- The overview gives the decision first.
- Values are formatted by meaning and unit (14.21%, 2.6039 INR/kWh, 1.31×, INR 8 lakh).
- Every figure is traceable to a page, a cell or a run.
- Plain-language empty, blocked and error states.
- An AI side panel.

**Where:** `frontend/src/` (`features/project/`, `features/bid/`, `features/workbench/`, `lib/format.ts`)

**Demonstrate:** the whole walkthrough.

**Evidence**
- [Phase 6C audit](phase-6/PHASE_6C_AUDIT.md) and [Phase 6C report](phase-6/PHASE_6C_REPORT.md).
- 82/82 walkthrough checks: on-screen figures equal the API values.
- No horizontal overflow at 1280–1920 px.
- Every control has an accessible name.

**Known limits**
- Phone widths not verified.
- The UI is served by the Vite development server; there is no production web-server build.

## Constraints

| Constraint | How it is met | Evidence | Known limits |
|---|---|---|---|
| Stack: Python backend and TypeScript frontend preferred | FastAPI (Python 3.12) and React 18 + TypeScript | `backend/pyproject.toml`, `frontend/package.json` | n/a |
| LLM: any provider; say what it costs to run | Provider-independent configuration (OpenAI, Anthropic, Gemini, DeepSeek, OpenRouter, Groq, OpenAI-compatible, Ollama, LM Studio). Cost is recorded per question. | README "AI configuration" and "AI usage and cost"; ledger total **$2.253** for all live testing | Live answer quality was verified with OpenAI only |
| AI tools: any | Coding agents and LLMs were used during development | README "AI usage and cost" | Development tool costs were not separately measured |
| Time: about 4–6 hours of work | Not met: the work went well beyond the suggested effort, across several documented phases | Phase reports in `docs/` | The README states this openly |

## Deliverables

| Deliverable | Where | Status |
|---|---|---|
| A Git repo with setup instructions | [README](../README.md#installation), `setup.sh`, lockfiles (`backend/uv.lock`, `frontend/package-lock.json`), `.env.example` | Ready for private submission; nothing committed yet |
| README: what you built and why | README "Product overview", "Core capabilities", "Architecture" | Done |
| README: what you left out | README "What was left out" | Done |
| README: where it breaks | README "Limitations" | Done |
| One page on how this becomes a product a renewable developer would pay for | [docs/PRODUCT_VISION.md](PRODUCT_VISION.md), summarised and linked from the README | Done |
| 45-minute walkthrough and live extension | Reviewer walkthrough in the README; preparation notes kept privately by the candidate | Ready |
