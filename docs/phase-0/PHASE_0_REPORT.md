# Phase 0 Report: Discovery, Domain Analysis & Feasibility

## Review outcome (2026-11-29): Phase 0 closed

- **Decisions:** recorded in [DECISIONS.md](DECISIONS.md). Stack, 3-table DB, plain-Python agent, Docker deferral, Claude via env, replay under verified rules, and pinned dependency installs are approved. **The calculation engine is not locked** until the Phase 1 comparison.
- **New mandatory requirements N1–N7:** health scanner, data-quality scanner, original vs corrected, no-bid, replay disclosure with interpretation gating, replaceable inputs, real local auth. They are in [REQUIREMENTS §3](REQUIREMENTS.md) and designed in [ARCHITECTURE_PROPOSAL §10](ARCHITECTURE_PROPOSAL.md), with tests in [ROBUSTNESS §5](ROBUSTNESS_AND_TEST_STRATEGY.md).
- **Roadmap:** re-baselined at about 8.5 h ([IMPLEMENTATION_ROADMAP](IMPLEMENTATION_ROADMAP.md)), with option B at about 6.5 h. Awaiting decision O1.
- **Phase 1 plan:** [docs/phase-1/CALC_ENGINE_TEST_PLAN.md](../phase-1/CALC_ENGINE_TEST_PLAN.md).
- **Scripts:** preserved in `spikes/phase-0/`; `run_all.sh` passes all 15 checks.
- **Repo hygiene:** `assessment-files/` and all generated data are git-ignored; nothing is committed yet.

The original Phase 0 report follows, unchanged except where marked superseded.

---

**Status: complete, with documented blockers.** Excel and LibreOffice recalculation could not be cross-checked because neither is installed. That is a verification gap, not a blocker for planning.

## Executive summary

The assessment asks for an agentic bid workbench with four parts:
1. Robust ingestion of *unseen* Excel models.
2. An agent that understands and acts on the model.
3. Tender-aware auction simulation that recommends a bid range and shows the win vs return trade-off.
4. A UI a non-technical bid manager can trust.

All four sources were inspected in full.

**Bid model.** All 558 formulas were reproduced exactly, both by a prototype evaluator and by an independently written Python model. The workbook contains **at least six deliberate defects** an agent should catch. The most material are: insurance not wired in, a year-6 O&M hardcode that also makes IRR depend on MW, a Project IRR range one year short, and a stale Goal Seek note.

**Tender.** The decisive rules are:
- winners must be **within L1 + 2%**;
- awarded capacity is **min(0.8 × total bids, 700 MW)**;
- partial award to the marginal bidder;
- time-stamp tie-breaks;
- **no tariff ceiling**.

**Auction history.** The data is synthetic and contains all bids including losers, but has planted data-quality defects. Only 13 comparable (non-C&I) solar auctions exist, and the history was allocated under different rules than this RfS.

**Central business finding (preliminary).** The 14% target equity IRR needs about ₹2.60/kWh (₹2.65 once defects are fixed). Bids at or above about ₹2.58 would have won almost none of the 13 comparable auctions, while winning most of them needs about ₹2.52, roughly a 12.3–12.9% IRR. Surfacing this trade-off honestly is the product.

## Findings, decisions, risks

**Verified findings:** see the individual documents.

| Topic | Document |
|---|---|
| Requirements | [REQUIREMENTS](REQUIREMENTS.md) |
| Domain | [DOMAIN_ANALYSIS](DOMAIN_ANALYSIS.md) |
| Files and checksums | [SOURCE_INVENTORY](SOURCE_INVENTORY.md) |
| Tender | [TENDER_ANALYSIS](TENDER_ANALYSIS.md) |
| Bid model | [FINANCIAL_MODEL_ANALYSIS](FINANCIAL_MODEL_ANALYSIS.md) |
| Auction data | [AUCTION_DATA_ANALYSIS](AUCTION_DATA_ANALYSIS.md) |
| How they connect | [CROSS_SOURCE_ANALYSIS](CROSS_SOURCE_ANALYSIS.md) |

**Proposed decisions (awaiting approval):**
- [ARCHITECTURE_PROPOSAL](ARCHITECTURE_PROPOSAL.md): FastAPI + React/TS/Vite + SQLite/SQLAlchemy/Alembic with 3 tables; a single controlled tool-calling agent with no LangGraph; an in-process allowlisted formula evaluator with a mandatory cache-fidelity gate.
- [IMPLEMENTATION_ROADMAP](IMPLEMENTATION_ROADMAP.md): 6 merged phases, about 6 hours.

**Major risks:**

| # | Risk | Mitigation |
|---|---|---|
| 1 | The evaluator's function coverage on reviewers' workbooks (unknown functions such as `OFFSET`, `XIRR`, `INDIRECT`) | Broad allowlist; gate blocks numbers rather than guessing; spike vs `formulas` |
| 2 | LLM semantic mapping errors on unseen labels | Schema + graph-consistency validation + user confirmation; numbers never come from the LLM |
| 3 | Over-claiming win probability from 13 synthetic points | Report k/n with the list of auctions, a low-evidence badge, no calibrated probability |
| 4 | Time budget overrun | Cut order defined in the roadmap; tests written inside each phase |
| 5 | Excel-exact semantics differ from our evaluator (blank vs `""`, IRR convergence) | Edge-case unit tests; gate catches divergence on the baseline |
| 6 | Tender extraction quality on a different RfS | Page-cited facts; regex re-verification of numbers; conflicts surfaced |

## Verification performed

| Check | Result |
|---|---|
| SHA-256 of all 4 originals, at download and again at end of Phase 0 | ✅ unchanged (`checksums.sha256`); files are read-only |
| All 558 workbook formulas recalculated vs cached values | ✅ 0 mismatches (rel. tol. 1e-9); about 5 ms |
| Independent first-principles model vs workbook | ✅ Equity IRR, Project IRR, min and average DSCR and cost match to 6 or more decimal places |
| Input perturbation (tariff 2.70) | ✅ workbook evaluator = independent model |
| Goal seek (tariff for 14% equity IRR) | ✅ 2.6039; note in the workbook (2.57) is stale |
| Capacity invariance test | ✅ found the F1 hardcode makes IRR MW-dependent; invariant once it is fixed |
| Auction Tenders ↔ Bids reconciliation and bucket-fill replay | ✅ exact after dedup; defects Q1–Q8 catalogued |
| Tender key figures re-checked by grep against the PDF text | ✅ 10 key facts matched verbatim |
| Rest of tender extraction (subagent full read) | ⚠ not individually re-verified; treat as a reviewed draft |
| Excel / LibreOffice / `formulas` recalculation | ❌ not tested; not installed and no installs allowed |

## Blockers and outstanding questions

1. **No Excel-grade engine locally.** To close the gap, install LibreOffice or `formulas`/`pycel` in a venv (needs approval), then compare the sample and H1 fixture outputs against the evaluator.
2. **Standard PPA/PSA not provided.** Shortfall compensation, payment security and change-in-law terms are unknown. These are documented as gaps; the app must not invent them.
3. **Open questions:**
   - Will reviewers swap the tender or auction file too, or only the workbook? (REQUIREMENTS Q1)
   - Auth level? (Q2)
   - LLM provider and key availability? (Q3)
4. **Tender ambiguities** (TENDER_ANALYSIS §6):
   - the shortlist example contradicts the rule text;
   - two different auto-extension triggers;
   - rounding of the L1 + 2% bound;
   - partial-award granularity.
   The proposal is to implement the rule text, with the 2% bound truncated per the example, and expose the choices.

## Decisions requiring your approval

1. **Architecture:** FastAPI + React/TS/Vite, SQLite + SQLAlchemy + Alembic (users, projects, runs), plain-Python agent loop (**no LangGraph**), no Docker in P0 (P1 instead).
2. **Recalculation strategy:** in-process allowlisted evaluator plus a mandatory cache-fidelity gate. Choose "extend the Phase 0 prototype" vs "adopt `formulas`" after a 20-minute spike in Phase 1.
3. **Dependency installs** for Phase 1 and later (via `uv` venv and `npm`): openpyxl, pypdf or pdfplumber, fastapi, uvicorn, pydantic, sqlalchemy, alembic, anthropic, pytest, httpx; plus vite, react, typescript, tailwind, recharts on the frontend. Optional for the spike: `formulas`.
4. **LLM provider:** Anthropic Claude (Sonnet for extraction and agent, Haiku for labelling), key read from env; the app is still usable without a key in deterministic-only mode.
5. **Scope:** the revised 6-phase roadmap and P0/P1/P2 split, including the cut order.
6. **Simulation method:** historical replay under the current RfS rules, reporting k/n win share. No parametric Monte Carlo and no calibrated "probability of winning".
7. **Repo hygiene:** whether `assessment-files/` should be committed to the private repo (useful as demo fixtures) or git-ignored. Currently untracked; nothing has been committed.
8. **Phase 0 scripts:** whether to move the prototype evaluator and analysis scripts (currently in the session scratchpad) into `spikes/` for reuse in Phase 1.

## Recommended next steps (after approval)

Phase 1: freeze schemas and contracts, run the evaluator spike, write a short ADR, and build fixture H1 (held out) plus H2 (dev). **Phase 1 has not been started.**
