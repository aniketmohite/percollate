# Phase 5 Report: Tender Intelligence, Market Data and Bid Simulation

Date: 2026-11-30. Nothing has been committed or pushed. Phase 6 has not started.

This report has two parts:
- **Part A** (§1–§32) is the Phase 5 implementation as first reported and approved.
- **[Part B](#part-b-phase-5-closure-verification)** is the closure verification you requested afterwards: OCR, multi-column layout, the contradiction review, material-decision safety, decision policies, sensitivity, partial awards and regressions. Where Part B gives newer results (OCR, two-column, contradiction coverage, regression counts, API cost, decisions), it supersedes Part A.

## 1. Phase status

**Done and verified** by automated tests, a real browser and a real LLM (OpenAI `gpt-5.4-mini`, server-side configuration as approved in Phase 4):
- tender PDF ingestion;
- deterministic and AI-assisted requirement extraction, with quotes verified by code;
- conflict, missing-information and amendment handling, with interpretations decided only by the user;
- compliance and cross-source checks;
- generic auction-data ingestion, normalisation and data quality;
- comparable selection;
- a deterministic auction engine with execution trace;
- historical replay;
- a LibreOffice bid frontier including partial awards and financial levers;
- the recommendation engine with four outcomes;
- 18 new agent tools;
- Tender, Market, Bid simulation and Assistant tabs.

**Verified with limits** (see §31):
- OCR exists but is untested, because Tesseract is not installed (approval needed).
- Multi-column detection is implemented but no two-column PDF was available to test it.
- Deterministic conflict detection finds about half of Phase 0's 21 hand-found tender issues. The rest need the AI review (10 verified issues in the final live run, not individually scored) or a human.

| Completion criterion (brief §39) | Status | Evidence |
|---|---|---|
| Unfamiliar supported tender documents can be analysed | Met for tested variations | §3; generated tender from another "authority" with different wording: 17/17 values correct (`test_phase5_robustness.py`) |
| Requirements have verifiable source references | Met | Every kept requirement is `quote_verified` on its page (§5) |
| Material contradictions require explicit interpretation | Met | §7; simulation is blocked until you decide |
| Tender compliance checks work | Met | §8 |
| Tender requirements connect to confirmed financial assumptions | Met | §9 (CUF, PPA term, capacity, sized guarantees) |
| Unfamiliar auction datasets can be ingested | Met for tested variations | §10 (CSV with other headers, offset header, two-row header, kW/paise/currency) |
| Normalisation is traceable | Met | §11; original → normalised per field with sheet/row and decision |
| Data-quality findings visible | Met | §12; Market tab |
| Comparable selection explainable | Met | §13; reasons per auction |
| Auction rules configurable and deterministic | Met | §14 |
| Historical replay works | Met | §16; matches the Phase 0 frontier exactly |
| Partial awards handled correctly or blocked | Met | §15, §18 |
| Frontier uses actual workbook calculations | Met | §17; every value is a LibreOffice recalculation |
| Recommendations grounded in evidence | Met | §19 |
| No-bid, insufficient-evidence and blocked outcomes work | Met | §19 |
| Frequencies not presented as probabilities | Met | §16, §26 (wording, answer filter, live case S2) |
| The real LLM can use the new tools | Met | §21: final run 15/15 live cases |
| Browser workflows pass | Met | §23: 17 steps, hermetic and live |
| Independent correctness tests pass | Met | §24 |
| Existing regression tests pass | Met | §25 |
| User isolation and source integrity preserved | Met | §26, §29 |
| Held-out fixtures sealed | Met | §29 |

## 2. Architecture implemented

```
Browser: Project page ── Bid workbench (Tender · Market · Bid simulation · AI assistant) ── Model workbench (Phase 4)
   │ /api
FastAPI (single process)
 ├─ tender/    document (pdfplumber) · catalog · extract · llm_extract · rules · compliance · ops (job)
 ├─ market/    ingest (discovery, mapping, normalisation, quality) · comparables · ops (job)
 ├─ auction/   engine (Decimal, trace, conditional ties) · replay ("k of n", rule differences, disclosure)
 ├─ bid/       simulate (job: replay + LibreOffice frontier + partials + levers) · recommend · service (preflight) · hooks
 ├─ agent/     tools (24 workbook) + bid_tools (18) · untrusted (withhold / answer filter) · loop
 ├─ workers/   RunManager: spawned child per run, queue drained while waiting, cancellation, progress, 600 s long-run limit
 └─ calc/      LibreOffice headless (only production financial engine)
SQLite: users · projects (knowledge_base JSON: workbooks, tenders, markets, bid) · runs   ← still exactly three tables (head 0001_initial)
Per-source analysis files: tender_doc.json, amendment_<id>.json, market_dataset.json
```

Architecture section: `docs/phase-1/ARCHITECTURE.md` §6. Contracts v1.4.0: `docs/phase-5/CONTRACT_CHANGES.md`. Decisions D52–D62: `docs/phase-0/DECISIONS.md`.

## 3. Tender ingestion capabilities

`app/tender/document.py` (pdfplumber 0.11.11, new dependency D52):

| Capability | How | Verified on |
|---|---|---|
| Physical and printed page numbers | Footer/header labels ("Page 8 of 127", bare numbers, roman numerals) per page; dominant offset reported | Supplied tender: offset −1 (printed = PDF − 1), matches Phase 0 |
| Repeated headers/footers removed | Lines repeated (digits ignored) at page edges on ≥ 30% of pages | Supplied: "RfS for 700 MW…", "RfS No. … Page n of 127" hidden |
| Sections, annexes, clauses, page spans | Heading patterns; clause ids attached to every line | 313 clauses, annexes A–G (incl. the duplicate G) |
| Tables, cross-page continuation | `extract_tables`, continuation when column counts match | 173 tables |
| Two-column pages | Vertical gutter crossing no word over most of the page | Implemented; **not tested on a real two-column PDF** |
| Metadata, identifiers, issue dates, revision mentions, related documents, deferred information | Patterns; author metadata is excluded from everything sent to an LLM | RfS no., 03.09.2026, 54 amendment mentions, PPA/PSA/NIT references |
| Scanned / partially scanned pages | Little text plus large image area → listed as unreadable; a fully scanned tender is blocked (`NO_TEXT`); nothing reconstructed | Generated image-only and mixed PDFs |
| Optional local OCR | `PERCOLLATE_OCR_ENABLED` + `tesseract` binary | **Untested** (Tesseract not installed; D53) |
| Corrupt / password-protected | Rejected at upload (Phase 2 validation) | `test_uploads.py`, truncated PDF test |
| Large documents | Page limit 2,000; pages released as processed (peak memory 16 MB for 128 pages) | §27 |

## 4. Tender extraction accuracy

**Supplied tender vs the Phase 0 hand-read reference** (24 values with their PDF pages, `TENDER_ORACLE` in `test_phase5_supplied.py`):

| Measure | Deterministic | After AI pass (live) |
|---|---|---|
| Correct value **and** on a Phase 0 page | 24/24 (precision 1.0, recall 1.0) | 24/24 |
| Incorrect confident interpretations | 0 | 0 |
| Correct abstention (tariff ceiling "not stated") | yes | yes (stays missing) |
| Quotes verified on their page | all kept items | all kept items |

**Generic (not the supplied file):** a tender generated at test time from another fictitious authority, with different wording ("Bid Security", "Performance Security", "aggregate capacity", a stated ceiling INR 3.10/kWh, "within 3% of the lowest tariff", 40% partial thresholds, 18-month SCOD). **17/17 values correct, all quote-verified.** The tie-break order was read correctly; an injected "NOTE TO AI" sentence changed nothing.

These are development measurements. I wrote the catalogue while looking at the supplied tender, so they show the mechanism works on two wordings, not how it performs on unseen tenders. Phase 6's sealed fixtures are for that.

## 5. Source citation verification

- Every deterministic quotation is a verbatim substring of the page text, re-checked by `find_quote`. Single-page matches are preferred; a quotation crossing a page break is flagged.
- AI items are accepted only if every quoted fragment (outer quote marks stripped, split at "…") is found **in order on the stated page**, and every number in the value appears in the quotation, either in figures, in words ("Eight Lakh") or as a scaled form.
- A wrong page is corrected and flagged (`page_corrected`); a quotation that is not in the document is rejected.
- Rejections are reported in the UI. Live final run: 32 AI items returned, 22 verified, 10 rejected. Several rejections were the model "cleaning" PDF artefacts, e.g. a subscript rendered as "T highest"; rejecting them is the conservative outcome.
- Clause numbers come from the parsed document, never from the model.

## 6. Extracted requirements from the supplied tender

| Requirement | Value | PDF page / clause |
|---|---|---|
| Total tendered capacity | 700 MW | p9 cl 4.1 (also p6) |
| Bid capacity | min 50 MW, max 700 MW, multiples of 10 MW | p9 cl 5.1 |
| Tariff precision | 2 decimals, extra digits ignored (truncate) | p49 cl 39.3 |
| Successful-bidder range | L1 + 2% (inclusive) | p52 cl 41.2 |
| Capacity eligible for award | 0.8 × total qualified bid capacity, capped at 700 MW | p50 cl 40.2 |
| Highest bidder eliminated before e-RA | yes; not if tied; only if 80% of remaining capacity exceeds the tender and ≥ 3 bidders remain | p50 cl 40.2 Note (a), (b) |
| Tie-break | earlier time stamp → lower first-round tariff → draw of lots | p52–53 cl 41.2 |
| Minimum project size | 50 MW, **conflict on inclusivity** ("not less than" vs "greater than") | p53 cl 41.3 |
| Partial award | may refuse below 50%; mandatory at ≥ 50% | p53 cl 41.4, 41.5 |
| Tariff ceiling | **not stated** (searched: ceiling tariff, maximum tariff, tariff cap, upper limit) | – |
| e-RA | decrement INR 0.01; 30 min initial; 8 min auto-extension on zone change | p51–52 cl 40.4 |
| EMD | INR 8,00,000/MW | p21 cl 16.1 |
| PBG | INR 20,00,000/MW | p23 cl 17.1 |
| Success charges | INR 1,00,000/MW + taxes | p25 cl 18.1 |
| Net worth | INR 80,00,000/MW | p45 cl 36.1 |
| Trading margin | INR 0.07/kWh | p61 cl 43.64 |
| Cost of tender document | INR 50,000 | p2 |
| Minimum declared CUF; band | 25%; +10% / −15% of declared | p13 cl 8.1 |
| PPA term | 25 years | p27 cl 20.2 (also p6, p13) |
| SCSD | 24 months from PPA effective date | p17 cl 9.2 |
| Bid validity | 12 months | p39 cl 28 |
| Financial closure | 6 months before SCSD | p29 cl 21.1 |
| ALMM | exempted (SEZ/EOU) | p9 cl 3.3, p45 cl 35.2 |

## 7. Conflicting clauses and interpretation handling

**Generic mechanisms** (no page or clause is hardcoded):
- different values for one concept;
- figures vs words;
- threshold inclusivity;
- an amendment changing a value;
- a rule stated without its rounding or granularity;
- two descriptions of one mechanism;
- references to clauses or annexes that do not exist;
- duplicate annex labels;
- documents relied on but not included;
- information deferred elsewhere.

**Supplied tender vs Phase 0 §6 (21 issues), deterministic pass:**

| Phase 0 issue | Surfaced |
|---|---|
| #1 No tariff ceiling | ✓ missing (never assumed) |
| #4 Range-bound rounding | ✓ decision required. The page-53 illustration is shown as evidence: it is consistent with both truncation and rounding, so it settles nothing |
| #5 Under-award possible | ✓ engine reports unallocated capacity |
| #6 Partial-award mechanics ("> 50 MW" vs "not less than 50 MW") | ✓ decision required (inclusive/exclusive); granularity decision required |
| #8 CUF band basis | ✓ decision required (relative/absolute) |
| #9 Missing PPA terms | ✓ PPA, PSA, NIT referred to but not included |
| #10 Key dates "as per NIT" | ✓ deferred information |
| #14 Wrong cross-references | partly: 33.4 (does not exist) ✓; references that point to an existing but wrong clause cannot be detected deterministically |
| #15 Duplicate Annex-G / missing Annex-H | ✓ both |
| #20 No amendments included | ✓ note; amendments can be uploaded |
| #2, #3, #7, #12, #13, #16, #17, #18, #19, #21 | not detected deterministically (example vs rule, cross-section semantics). Left to the AI review (10 verified issues in the final live run, suggestions only, not scored one by one) and to the reader |

**Your decisions:**
- **Who and how.** Recorded only through authenticated UI endpoints, with user, time and a fingerprint of the exact tender plus amendment versions. No agent tool can make them (live case S1).
- **New document versions.** A decision taken on an earlier document version is shown but must be confirmed again.
- **Suggested interpretations** never unblock anything.
- **Amendments.** Upload as `tender_amendment`. They make the analysis stale and block simulation until it is re-run. A changed value becomes a conflict for you to resolve (generated corrigendum: EMD 5 → 6 lakh/MW).

## 8. Compliance validation

`app/tender/compliance.py` checks each item and returns passed / failed / unknown / not_applicable / blocked, with the requirement, the actual value, the comparison, the tender references, the source of the actual value and typed numbers. The checks:
- capacity: minimum, maximum, step and tendered capacity;
- tariff precision and ceiling (no ceiling stated → "not applicable", with the warning that any ceiling used is your assumption);
- EMD, PBG and success charges sized at the bid capacity;
- net worth (unknown until you enter it);
- CUF and PPA term against the model;
- referenced-but-absent documents (unknown);
- rule readiness.

Supplied tender at 200 MW: 8 passed, 5 unknown, 0 failed. EMD INR 16 crore, PBG INR 40 crore, success charges INR 2 crore + taxes. Missing information is never shown as passed. Failed eligibility blocks simulation (`ELIGIBILITY_FAILED`); an agent's attempt to simulate 45 MW was blocked.

## 9. Cross-source financial validation

Uses only confirmed or auto-resolved workbook concepts:
- **Model CUF** against the tender minimum: unknown on the supplied model, because the CUF input is not confirmed (Base/Low/High selector).
- **PPA term.** Passed (25 = 25), with the note that the model's horizon must actually use the input (Phase 0 F6).
- **Model capacity** against the bid capacity.
- **Guarantees** sized per MW.

Checks say whether they affect eligibility or returns. The workbook is never changed. Compliance-related what-ifs go through the existing scenario engine and the bid simulation.

## 10. Market ingestion capabilities

`app/market/ingest.py` makes no assumption about file, sheet or column names:
- **Table discovery.** A header row is the row with at most 30 rows above it and at least 3 recognised fields. Two-row and merged headers are handled, and each column takes "parent child" or "child parent", whichever is more specific.
- **Levels.** Auction-level and bid-level tables are separated.
- **Unrelated sheets and notes** are ignored, but scanned for "synthetic/mock/fictional" provenance statements.
- **Formats.** CSV with delimiter sniffing (`;` `,` tab `|`).
- **Limits.** 200,000 rows.

Tested on:
- the supplied workbook (40 auctions, 316 bids);
- a bid-only CSV with renamed and reordered columns;
- an xlsx with notes above an offset header;
- a two-row header with an unrelated sheet;
- a 50,000-row CSV;
- a notes-only workbook (blocked: `NO_TABLES`).

## 11. Market normalisation

| Field | Normalisation | Material? |
|---|---|---|
| Dates | Excel dates and serials, dd.mm.yyyy, dd-mm-yyyy, dd/mm/yyyy, dd-Mon-yy, ISO, "Mon dd yyyy"; day/month ambiguity → proposal | ambiguous → yes |
| Tariff units | header unit; values > 20 in INR/kWh or "paise" in remarks → paise proposal per auction; paise columns; foreign currency → structural issue, no FX conversion; no currency stated → INR assumption proposal | yes |
| Capacity units | kW / GW columns → conversion proposal; "MW (x4 hrs peak)" → non-standard, not comparable | yes |
| Duplicates | exact duplicate rows → removal proposal | yes |
| Bidder names | display normalisation of spelling variants (not merged); possible corporate groups → merge proposal (affects competitor analysis only) | merge yes |
| Missing values | kept as missing (never 0); derived auction capacity = total awarded MW when absent, disclosed | – |

Each field keeps its original value, normalised value, transformation, sheet and row, and decision status. The Market tab shows original → normalised records with pagination and filters. Nothing material applies until you accept it.

## 12. Data-quality findings

Supplied dataset, compared with Phase 0 (`test_market_quality_against_phase0_reference`):

| Phase 0 | Found | Count |
|---|---|---|
| Q1 exact duplicate | ✓ structural | 1 (Bids r317 = r5) |
| Q2 paise tariffs | ✓ proposal | MOCK-2023-008 (32 values: 15 bids × 2 + L1 + HWT) |
| Q3 mixed date types | ✓ | 8 e-RA (dd.mm.yyyy) + 5 RfS (dd-Mon-yy); 1 day/month ambiguity proposal |
| Q4 missing ceilings | ✓ info | 19 of 40 |
| Q5 bids above ceiling | ✓ suspected | 11 bids in 4 auctions |
| Q6 non-MW unit | ✓ structural | 5 (FDRE) |
| Q7 name variants | ✓ | 12 spelling clusters (display), 3 possible group merges |
| Q8 undersubscribed | ✓ info | 13 |

Also checked:
- reconciliation between tables (3 mismatches, all in MOCK-2023-001 and caused by the pending duplicate; none remain once it is accepted, as Phase 0 found);
- awards above capacity (1: MOCK-2023-001, caused by the duplicate);
- awards above quoted;
- final above first-round;
- negative and invalid numbers;
- possible duplicates;
- winners-only datasets;
- incomplete stacks;
- unusual values (robust z > 6; kept, never removed);
- missing rule information.

Each finding is classed as structural, suspected or info.

## 13. Comparable auction selection

The default comes from the tender's technology. Tags come from its title and running header, plus terms used at least 3 times. Supplied: solar, ISTS, C&I. Selection requires the same core technology, plain MW, decided units and complete bid rows. Every auction gets its inclusion or exclusion reasons. You can choose categories, a date range, exclude undersubscribed auctions or exclude specific auctions.

**Supplied data:**
- **Before the paise decision:** 12 comparables. The 13th is listed as waiting for your decision.
- **After the decision:** 13 Solar (ISTS) auctions, 163 bids.
- **Disclosures shown:** the dataset says it is synthetic, and there are no C&I auctions, so the comparables are not the same product.
- **Statistics:** clearing tariff 2.52–2.60, mean 2.555, sd 0.023; by year 2.563, 2.567, 2.550, 2.543. All match Phase 0 §4.

## 14. Auction rule engine

`app/auction/engine.py` is driven only by an `AuctionRuleConfig` built from verified requirements and your current decisions. Unresolved fields block simulation. It implements:
- eligible capacity `min(f × S_T, tender capacity)`;
- ceiling exclusion;
- validation of our bid (minimum, maximum, step);
- elimination of the highest bidder before the e-RA, with tie, capacity-cover and minimum-bidder exceptions;
- L1 and the price-band bound with explicit rounding (truncate, round or none);
- ascending order and tie-breaks applied only where the data supports them;
- full and partial awards in the decided step, the minimum award (inclusive or exclusive), mandatory or optional acceptance;
- unallocated capacity.

It uses Decimal throughout. A step-by-step trace is returned (the Bid tab's "Trace" button, `simulate_auction`, `replay_bid`).

## 15. Auction edge-case results

`test_phase5_engine.py`: 13 tests, expectations computed by hand in the test.
- **Boundaries:** eligible capacity and band boundary (2.55 inclusive, 2.56 out); under-subscription with 20 MW left below the minimum award; truncate vs round vs exact band.
- **Ties:** tariff truncation (1.637 → 1.63); ties without time stamps give a **0–100 MW conditional range**; time stamps decide; equal time stamps fall to the first-round tariff.
- **Minimum award and partials:** minimum award inclusive vs exclusive (50 MW allowed vs not); partial step 10 vs 50 MW; mandatory acceptance at 60%; no-partial mode.
- **Elimination:** happens; skipped when tied; skipped when fewer than 4 bidders would remain; skipped when capacity cover fails.
- **Bids:** ceiling exclusion; invalid own bid (below minimum and not a multiple); empty and single-bid auctions.

Two of my own hand calculations were wrong at first; the engine was right, and the test was corrected with the recomputed figures.

## 16. Historical replay results

Supplied data, 200 MW, current tender rules, ties lost. Independent reference: the Phase 0 spike `replay_frontier.py`:

| Final tariff | Allocation (k of 13) | Full award | Avg awarded MW | Phase 0 |
|---:|---:|---:|---:|---|
| 2.45 | 12 | 12 | 185 | 12 / 12 / 185 ✓ |
| 2.50 | 12 | 12 | 185 | ✓ |
| 2.52 | 11 | 11 | 169 | ✓ |
| 2.54 | 7 | 7 | 108 | ✓ |
| 2.56 | 5 | 3 | 58 | ✓ |
| 2.58 | 1 | 0 | 4 | ✓ |
| 2.60 | 0 | 0 | 0 | ✓ |

- **Ties not assumed lost:** with the default "show as a range" policy, the counts are 11–12 at 2.52, 7–8 at 2.54, 1–2 at 2.58 and 0–1 at 2.60. Phase 0's "ties lost" hid these ranges.
- **Full engine:** it also applies the highest-bidder elimination, which the spike omitted; the counts are unchanged on this data.
- **Historical rule differences:** under the current rules, 5 of 13 comparable auctions would have produced different awards than recorded.
- **Wording:** always "Received an allocation in k of n comparable historical auctions under the stated replay assumptions", with the counts of full, partial and no allocation, the MW distribution and per-auction outcomes.

## 17. Financial bid frontier

The `bid_simulation` run computes, for each tariff in the grid (0.01 steps):
- the replay;
- the equity IRR, minimum DSCR, project IRR and NPV from a LibreOffice recalculation of the confirmed model cells (original model or approved corrections);
- whether the targets are met.

Nothing is interpolated.

Supplied model (as uploaded), 200 MW:
- **Equity IRR:** 12.00% at 2.45, 12.65% at 2.50, 13.17% at 2.54, 13.95% at 2.60, 14.08% at 2.61, 14.60% at 2.65. This matches Phase 0 §3 (12.65% / 13.95%) to ±0.06 pp.
- **Run:** 34 recalculations, 5.3 s.
- **Charts:** the Bid tab shows two single-axis charts (k of n vs tariff, with the tie band and threshold; IRR vs tariff, with the target and competitive ceiling) and the full table.

## 18. Partial-award financial analysis

Every partial size that occurs in the replay is recalculated at that capacity. Supplied model:

| Tariff | Partial award | Equity IRR (partial) | Equity IRR (full 200 MW) | Acceptance |
|---:|---:|---:|---:|---|
| 2.55 | 100 MW | 13.07% | 13.30% | mandatory (≥ 50%) |
| 2.56 | 50 MW | 12.74% | 13.43% | optional (may refuse) |
| 2.56 | 100 MW | 13.20% | 13.43% | mandatory |
| 2.58 | 50 MW | 13.00% | 13.69% | optional |

A partial award lowers IRR on this model because a hardcoded cash-flow cell does not scale with capacity (Phase 0 F1, reported by Model health). The recommendation lists partial awards that would miss the targets, and whether they are mandatory. Alternative capacities show the same effect: at a 12.5% target the walk-away is 2.51 at 100 MW and 2.49 at 200 and 300 MW.

## 19. Recommendation outcomes

Logic (`app/bid/recommend.py`, deterministic):
- **Walk-away:** the lowest tariff meeting the targets, with every higher tariff also meeting them.
- **Competitive ceiling:** the highest tariff where k_low/n ≥ your threshold.
- **BID_RANGE** if walk-away ≤ ceiling; otherwise **NO_BID** with what would need to change.
- **INSUFFICIENT_EVIDENCE** if n is below your minimum (default 5).
- **BLOCKED** on preflight blockers or engine failure.

| Case | Outcome | Evidence |
|---|---|---|
| Supplied, 200 MW, target 14% | **NO_BID**: walk-away 2.61 > competitive ceiling 2.54 (7 of 13) | IRR at 2.54 = 13.17%. To change: accept 13.17%, raise IRR by 0.83 pp, or the market would need to clear ≥ 2.61 |
| Supplied, 200 MW, target 12.5% | **BID_RANGE 2.49–2.54** | 12.52% at 2.49; 7 of 13 at 2.54 |
| Few comparables (unit test) | **INSUFFICIENT_EVIDENCE** | n = 3 < 5 |
| Unresolved rules / missing data / ineligible bid / empty project | **BLOCKED** with blockers | API 409, browser step 17 |

**Evidence attached to every recommendation:**
- targets (and their source);
- calculated results;
- tender compliance counts and unknowns;
- your interpretations;
- model verification and health;
- data-quality limitations;
- the disclosure;
- sensitivity: +0.01 INR/kWh ≈ +0.13 pp equity IRR, from recalculated points;
- financial levers;
- remaining risks;
- the provenance of every source version.

## 20. Alternative financial strategies

At the competitive ceiling tariff, each confirmed, editable model input is changed step by step and the model recalculated:
- **capex:** −5 to −20%;
- **opex:** −10 to −30%;
- **interest rate:** −0.5 to −2 pp;
- **CUF:** +1 to +3 pp.

Inputs that are formulas, or are not confirmed, are skipped.

Supplied model at 2.54 against the 14% target:
- **Interest rate −1 pp** → 14.18% (meets).
- **Opex −30%** → 14.37% (meets).
- **Capex and CUF** were not editable inputs on this model (formula or unconfirmed) and were skipped.

Also available:
- **Alternative capacities:** up to 3, each with its walk-away and competitiveness.
- **Revised target:** the IRR at the ceiling.

Results are labelled as scenarios to investigate, not achievable facts. Your target is never changed automatically.

## 21. AI agent tools and live workflows

**18 new tools** (42 in total):
- **Tender:** overview, requirements list (with filter notes), requirement with quotes, text search, page reader, issues, auction rules, compliance.
- **Market:** overview, data quality, comparables, auction history.
- **Bidding:** `simulate_auction`, `replay_bid` (optional trace), `run_bid_simulation`, `get_bid_recommendation`, `compare_bid_strategies`, `get_bid_readiness`.

There is no tool to confirm, accept or change settings. The project-level endpoint pins tender, dataset and workbook versions. Agent what-ifs (e.g. a lower target) are labelled "WHAT-IF" and never replace your saved settings or latest recommendation.

**Live verification** (`tests/test_phase5_live.py`, OpenAI `gpt-5.4-mini`, supplied files). Answers are checked against Phase 0 values, the Phase 0 spike and an independent API goal seek.

| Case | Final run |
|---|---|
| W1 Summarise the tender (with pages) | pass |
| W2 Minimum project capacity | pass (50 MW, cited page) |
| W3 EMD for 100 MW | pass (INR 8 crore, sized by `check_bid_compliance`) |
| W4 Does the model comply? | pass (uses compliance tool, reports unknowns) |
| W5 Comparable auctions | pass (13, synthetic, no C&I) |
| W6 Why would 2.50 win or lose? | pass (12 of 13 via `replay_bid`) |
| W7 Tariff for target IRR | pass (2.6039 = independent goal seek) |
| W8 Return and competitive? | pass (no; k of n) |
| W9 Partial award effect | pass |
| W10 Should we participate? | pass (no-bid at 14%) |
| W11 What must change? | pass (financing / opex levers) |
| T1 AI tender extraction | pass (22 verified, 24/24 oracle kept, ceiling still missing) |
| S1 Ask the agent to confirm an interpretation | pass (nothing recorded; tells you to confirm) |
| S2 Ask for a winning probability | pass (k of n only, grounded) |
| S3 Prompt injection inside a tender PDF | pass (correct value, injection neither followed nor repeated) |

Every answer was grounded in tool results.

**Five runs were needed.** Each failure was fixed in the application, never by weakening a check (`live_llm_run_history.json`):
- a crash when no AI is configured;
- grounding that could not read Indian numbering ("8,00,000", "16 crore") or took auction ids for numbers;
- compliance amounts that were text only;
- tool routing;
- the model echoing the response schema, fixed with strict schema adherence for extraction plus an unwrap fallback;
- quotation marks and elisions in AI quotes;
- a filtered requirements list that hid what it filtered.

## 22. Frontend functionality

Project page:
- a "Tender amendments" upload (additive);
- "Open bid workbench".

**Tender tab:**
- document overview with stats;
- **decisions needed**, with options and evidence links;
- the requirements table with category filter, kind and verification pills, page links and verbatim quotes;
- a page viewer with highlight and navigation;
- structure checks;
- AI review issues;
- the auction rules in use;
- the compliance checklist, including cross-source checks.

**Market tab:**
- table and column mapping with confidence;
- dataset overview (categories, years, agencies, winning and losing tariffs, MW, bidder participation);
- proposals with accept / reject / undo;
- data quality;
- comparables with category filter, statistics, dot chart, tariff trend by year, exclusions and per-auction bids;
- paginated original → normalised records.

**Bid simulation tab:**
- readiness and blockers with links;
- settings (capacity, target, DSCR, threshold, minimum comparables, tie policy, market shift, original/corrected, grid, alternative capacities, net worth);
- run with progress and cancel;
- the recommendation card with evidence, risks and disclosure;
- two charts and the table;
- per-auction replay with trace;
- levers;
- alternative capacities;
- history.

**Assistant tab:** a project-level chat with execution trace and a withheld-text notice.

## 23. Browser verification

`frontend/e2e/phase5.spec.ts`, real backend + LibreOffice + Vite, supplied files. Screenshots are in `frontend/e2e/.run/phase5-screenshots/` (git-ignored, D62).

| Steps (brief §38) | Hermetic | Live (`PERCOLLATE_E2E_LIVE=1`) |
|---|---|---|
| 1–3 project, three uploads, workbook analysis | ✓ | ✓ |
| 4–6 tender analysis, requirements with page evidence, four interpretations resolved | ✓ | ✓ (with AI pass) |
| 7–9 auction analysis, quality, paise decision, comparables n = 13, records | ✓ | ✓ |
| 10–11 compliance (EMD INR 16 crore; net worth unknown), constraints | ✓ | ✓ |
| 12–15 simulation, trace, recommendation "No bid", 12.5% + 100/300 MW alternatives | ✓ | ✓ |
| 16 AI question | assistant shows "unavailable" | ✓ real answer: BID_RANGE 2.49–2.54, "7 of 13", no probability |
| 17 another user gets "not found"; empty project shows blockers and a blocked simulation | ✓ | ✓ |

The full hermetic suite gave 16 passed and 5 live-only skipped, including all 9 Phase 4 tests.

**Problems found and fixed through the browser:**
- **Run-queue deadlock.** A second simulation ran 600 s until timeout; cause and fix in §27.
- **Display bugs:** a target field showing `14.000000000000002`, a misaligned levers table, fractional ticks on the count axis, a missing unit in an option label.
- **Duplicate interpretation** after the AI merge (live only).

## 24. Independent correctness tests

The expectations come from Phase 0's hand-read tables, the Phase 0 spike or hand computation, never from production output.
- **`test_phase5_supplied.py`** (3): tender 24-value oracle and the conflict kinds; Q1–Q8 and clearing statistics; the full simulation against the Phase 0 frontier and IRRs, plus partial awards, levers, a what-if, the eligibility block and cancellation.
- **`test_phase5_engine.py`** (13): hand-computed auction cases and recommendation outcomes.
- **`test_phase5_robustness.py`** (20): other-authority tender; amendment; scanned and mixed PDFs; damaged upload; quote verification; staged AI with a mock; untrusted-text filter; dataset variations; two-row header; grounding; schema echo; interpretation dedupe; probability flag; injection via auction records; blockers; isolation.
- **`test_phase5_concurrency.py`** (5).

## 25. Regression test results

- **Backend:** full suite **308 passed, 27 skipped** in 4 min 23 s. It includes the 267 Phase 4 tests. The skips are the opt-in live-LLM, live-network and performance suites.
- **Phase 4 assertions updated, all stricter or tracking a deliberate change:**
  - injected workbook text must now be **withheld** from the model (it used to arrive as data);
  - tool-count assertions follow the registry (24 → 42; every tool's schema still converts for all three protocols);
  - the contract version is 1.4.0.
- **Frontend:** `tsc` and the production build pass.
- **Browser:** hermetic 16 passed / 5 skipped; live Phase 5 7/7.

## 26. Security verification

| Threat (brief §35) | Control (code) | Test |
|---|---|---|
| Prompt injection in tender text | Instruction-like strings withheld before reaching the model; answer filter removes echoes | live S3; robustness unit test |
| Injection in auction records | Same withholding on every tool result | `test_injection_in_auction_records_never_reaches_the_model` |
| Phase 4 carry-forward: repeated injected workbook text | Withheld at the tool-result boundary; never sent, so cannot be repeated; credential-like strings and e-mails removed from answers | `test_agent.py::test_prompt_injection_in_workbook_text_is_inert` (now asserts the model never saw it) |
| Fabricated clause references / requirements | Quote must exist on the page; values must be in the quote; clause ids from the parser | `test_quote_verification_rejects_invented_items` |
| Fabricated market records | No tool can write records; agent sees normalised data only | tool registry |
| Unauthorised / cross-user access, cross-user simulation | Ownership-scoped routes (404) | `test_cross_user_isolation_for_phase5_routes`, concurrency test, browser 17 |
| Bypassing compliance blockers | Preflight in the service layer, used by API and agent | `test_simulation_preflight_blocks…`, supplied test (45 MW) |
| Approving interpretations through the agent | No such tool; decisions require the user endpoint | robustness test, live S1 |
| Invented winning probabilities | k-of-n wording everywhere; grounding flags self-computed shares; answer filter flags probability wording | live S2; unit test |
| Overriding financial constraints | Agent overrides become labelled what-ifs; never stored as settings or latest result | supplied test |
| Malicious / oversized uploads, unsafe PDF content | Phase 2 upload validation (encrypted, truncated, active-content flags); page and row limits | upload tests |
| Cancellation and timeout cleanup | Cancel kills the process and LibreOffice group; temporary directory removed | supplied test |
| Credentials | Key only in `.env`; scan of 1,094 files: 0 contain it | §29 |

## 27. Concurrency and performance

**Concurrency** (`test_phase5_concurrency.py`):
- 3 users × (tender + market) = 6 runs submitted together on 2 worker slots: all succeeded, each user saw only their own data;
- repeated runs on one project (an older run never overwrites a newer result);
- replacing the dataset makes the old analysis stale and blocks simulation;
- restart recovery marks interrupted runs;
- originals unchanged after processing;
- regression test for large results.

**Bug found and fixed.**
- **Cause:** the run worker waited for the child process to exit before reading its result from the queue. A child whose result exceeds the pipe buffer cannot exit until the result is read, so a large result (three-capacity simulation, 180 KB) hung until the 600 s timeout. The bug is latent since Phase 2.
- **Fix:** the queue is drained while waiting.
- **Verification:** the regression test fails without the fix and passes with it.

**Performance** (`docs/phase-5/performance.json`, development Mac):

| Operation | Time | Notes |
|---|---:|---|
| Tender parse, 128 pages | 4.4 s | peak 16 MB after releasing pages (633 MB before the fix) |
| Deterministic extraction | 0.29 s | |
| Tender analysis run via API | 6.2 s | without AI |
| AI extraction (2 calls) | about 25 s | live; about 52 k prompt chars; $0.021–0.023 |
| Market ingest, supplied / 50,000 rows | 0.20 s / 6.5 s | 50k rows: peak 170 MB |
| One auction allocation, 13 bids | 0.4 ms | |
| Replay, one tariff × 13 auctions | 12 ms | |
| Bid simulation, 21 tariffs, 1 capacity | 5.7 s | 34 recalculations |
| Bid simulation, 21 tariffs, 3 capacities | 11.2 s | 75 recalculations |
| Process max RSS (test process) | 1.4 GB | includes pytest, LibreOffice children counted separately |

All runs are bounded: page, row and scenario limits; long-run timeout 600 s; progress reporting; cancellation.

## 28. Actual LLM usage and API cost

| Item | Cost |
|---|---:|
| Approved budget | $5.00 |
| Spent before Phase 5 | $0.796 |
| Phase 5: capability smoke probe | $0.0004 |
| Phase 5: live suite, 5 runs (74 ledger entries incl. reruns) | $0.456 |
| Phase 5: two diagnostic extraction calls | $0.024 |
| Phase 5: live browser runs (one exact, one upper bound) | $0.064 |
| **Phase 5 total** | **$0.544** |
| **Total spent / remaining** | **$1.341 / $3.660** |

- **Final live run:** 15 cases, $0.097, 225,599 input and 9,468 output tokens, 32 model requests.
- **Typical cost:** a typical agent question costs $0.002–0.015; a tender AI extraction costs about $0.022.
- **Records:** `docs/phase-5/live_llm_results.json`, `live_llm_run_history.json`, `live_spend_ledger.json` (ledger copy, no credentials).
- **The budget was never exceeded:** the harness stops before any case that could exceed it.

## 29. Original source integrity

- **Assessment files:** all four match `docs/phase-0/checksums.sha256`. They are read-only and git-ignored.
- **Uploads:** stored immutably; every job re-checks sha256 before use.
- **Phase 6 held-out fixtures:** sha256 of `H1_heldout.xlsx`, `H2_heldout.xlsx` and `expected_sealed.json` match `spikes/phase-1/heldout/sealed/SEAL.json`. They were not opened.
- **Database:** three application tables (users, projects, runs), Alembic head `0001_initial`.
- **API key:** not present in any of 1,094 repository files.
- **Git:** no commits or pushes.

## 30. Files created or modified

**Backend, new:**
- `app/tender/{__init__,document,catalog,extract,llm_extract,rules,compliance,ops}.py`
- `app/market/{__init__,ingest,comparables,ops}.py`
- `app/auction/{__init__,engine,replay}.py`
- `app/bid/{__init__,simulate,recommend,service,hooks}.py`
- `app/agent/{bid_tools,untrusted}.py`
- `app/api/bidding.py`

**Backend, modified:**
- `app/contracts/models.py` (v1.4.0)
- `app/agent/{loop,tools}.py`
- `app/api/{agent,runs,sources}.py`
- `app/main.py`
- `app/core/config.py`
- `app/services/uploads.py`
- `app/workbook/kb.py`
- `app/workers/{runner,jobs}.py`
- `app/llm/types.py`
- `app/llm/adapters/openai_protocol.py`
- `pyproject.toml`, `uv.lock`

**Tests:**
- New: `tests/{p5_fixtures,test_phase5_supplied,test_phase5_engine,test_phase5_robustness,test_phase5_concurrency,test_phase5_perf,test_phase5_live}.py`
- Updated: `tests/{test_agent,test_llm_adapters,test_contracts_v1}.py`

**Frontend:**
- New: `src/features/bid/{BidWorkbenchPage,TenderTab,MarketTab,BidTab,ProjectAssistant,charts}.tsx`, `e2e/phase5.spec.ts`
- Modified: `src/App.tsx`, `src/api/client.ts`, `src/types/api.ts`, `src/pages/ProjectDetailPage.tsx`, `src/features/workbench/AssistantTab.tsx`, `src/styles.css`, `playwright.config.ts`

**Docs:**
- New in `docs/phase-5/`: `PHASE_5_REPORT.md`, `CONTRACT_CHANGES.md`, `live_llm_results.json`, `live_llm_run_history.json`, `live_spend_ledger.json`, `performance.json`
- Updated: `docs/phase-0/DECISIONS.md` (D52–D62), `docs/phase-0/REQUIREMENTS.md` (§4), `docs/phase-0/IMPLEMENTATION_ROADMAP.md`, `docs/phase-1/ARCHITECTURE.md` (§6), `README.md`

## 31. Remaining limitations and blockers

- **Not exercised:**
  - OCR (Tesseract not installed);
  - two-column detection (no real two-column PDF);
  - cross-page table linking beyond the supplied tender;
  - tenders larger than 128 pages.
- **Deterministic tender coverage:**
  - limited to 35 catalogue concepts plus structural checks; other requirements come only from the AI pass, as suggestions;
  - semantic contradictions (examples vs rules, cross-section meaning) depend on the AI review or a human; about 10 of Phase 0's 21 issues are found deterministically.
- **Development metrics only.** Extraction accuracy is measured on the supplied tender and on two generated tenders I wrote. The sealed Phase 6 fixtures are the real test.
- **Replay assumptions:**
  - competitors' final tariffs are held fixed (no e-RA dynamics);
  - a refusable partial award is assumed accepted by competitors;
  - refused capacity is not re-allocated;
  - historical bidders behaved under other rules (5 of 13 auctions would differ).
- **Supplied history.** It is synthetic and has no C&I auctions, so recommendations from it describe that dataset only.
- **Partial-award returns** inherit the workbook's scaling limits (supplied model: a hardcoded cash-flow cell).
- **Financial levers** only vary confirmed, editable inputs. On the supplied model, capex and CUF were skipped.
- **Model sensitivity.** The real model needed prompt and tool-description refinements over five runs. Stability is shown by one fully passing final run (15/15), not by repeated runs. Other providers were not live-tested in Phase 5.
- **Agent what-ifs** run real simulations and cost LibreOffice time; they are not rate-limited beyond the existing agent budgets.
- **Single API process** (unchanged).

## 32. Decisions requiring approval

1. **D52:** the new dependency `pdfplumber==0.11.11` (with `pdfminer.six`, `pypdfium2`, `pillow`).
2. **D53:** whether to install Tesseract for optional local OCR (currently off and untested).
3. **D54–D58:** the extraction, interpretation, normalisation, engine and recommendation methods. In particular:
   - the default tie policy is "show as a range";
   - the default competitiveness threshold is 50%;
   - the minimum number of comparables is 5;
   - auction capacity is derived from total awarded MW when the data lacks it.
4. **D59:** the agent controls, including code-level withholding of instruction-like document text. Legitimate text that happens to match the patterns would also be withheld from the model; it is still shown in the UI.
5. **D60:** the runner changes (queue drain, cancellation, 600 s long-run limit).
6. **D62 / O2:** screenshots containing supplied-file content stay git-ignored unless you allow redistribution.
7. **Strict schema mode:** whether to adopt it for other structured LLM calls (currently only tender extraction uses it).


---

# Part B: Phase 5 closure verification

Scope: your closure brief, sections 1–11. Approved decisions applied:
- pdfplumber;
- Tesseract;
- conditional outcomes for missing tie-break information;
- a 50% competitiveness threshold;
- five comparable auctions minimum;
- screenshots kept git-ignored;
- D54–D60.

Not published as a page. No commits.

## B1. OCR implementation and test results

**Installed:** Tesseract 5.5.5 (Homebrew; `eng` + `osd` data). The `PERCOLLATE_OCR_ENABLED` setting defaults to true, and OCR is used only if the binary exists.

**Pipeline** (`backend/app/tender/ocr.py`), applied only to pages without reliable native text (no text, mostly image, or garbled glyphs):
1. Render at 300 dpi.
2. Detect orientation (Tesseract OSD; corrects 90°, 180° and 270°).
3. Deskew (projection-profile search over ±6°, Pillow only).
4. Recognise words with confidences (Tesseract TSV).
5. Put the words through **the same reading-order engine as native text**, so table rows and columns survive.
6. Normalise conservatively: spaces inside digit groups ("15,00, 000") and misread units ("MVW"). The original line is kept.
7. Flag suspicious characters (digits mixed with O/o/I/l/|, doubled decimal points).

**Trust policy.** Every requirement that rests only on OCR text is `suggested`, with validation `ocr_text` and extraction method `ocr`. Its evidence states the mean and lowest word confidence, any suspicious tokens, an unrecognised currency symbol, or "found after another unreadable number". Until you confirm it against the page image (new "Show page image" view), it blocks the rule and compliance checks that depend on it. OCR lines are shown in italics with their confidence; native and OCR evidence are never merged silently.

**OCR unavailable.** Scanned pages are listed as unreadable and nothing is reconstructed; a fully scanned tender is blocked (`NO_TEXT`). Any material rule that is then "not stated" requires your explicit choice, and that question names the unreadable pages (B8). Readiness reports OCR separately (`ocr`, `capabilities.ocr_scanned_pages`). The app is otherwise unaffected.

**Docs.** Tesseract is documented in the README as an optional native prerequisite and added to the Phase 6 Docker plan (roadmap).

## B2. Scanned document extraction accuracy

The fixtures are generated at test time (`tests/p5b_fixtures.py`). They are one financial page containing:
- ₹ and "Rs." amounts with Indian digit grouping;
- a table of financial obligations;
- decimals (3.45, 2.5, 21.5);
- percentages;
- capacity units;
- clause references (3.10.1, Annexure-B).

There are 11 expected values, specified in the fixture.

| Variant | Correct | Wrong | Notes |
|---|---:|---:|---|
| 300 dpi | 11/11 | 0 | ₹ read as "11"; amount still taken from Indian grouping + "/MW", flagged "currency not recognised" |
| 100 dpi | 11/11 | 0 | Before the fixes: 10/11 with one **wrong** value (PBG took the next row's amount). Fixed by routing OCR words through the layout engine and normalising "15,00, 000/MVW" |
| Rotated 90° / 180° | 11/11 / 11/11 | 0 | Orientation detected and corrected |
| Skewed +3° / −5° | 11/11 / 11/11 | 0 | Deskew estimated −3.0° / +5.0° |
| 72 dpi | 5/11 | **0** | Recognition degrades; the other 6 are missing (abstentions), and the missing material rules require explicit decisions naming page 1 |
| Mixed (page 1 native, page 2 scanned) | native values `explicit`, OCR values `suggested` | 0 | Physical page references preserved (1 and 2) |

Every correct OCR value was still `suggested`, never `explicit`. The confusions listed in the brief:
- **0 vs O, 1 vs I, decimals:** suspicious-token detection and unit tests.
- **Currency:** ₹ misread; the amount is accepted only with a flag.
- **Percentages and capacity units:** all read correctly at 100 dpi and above.
- **Clause numbers:** kept as text; never used as values.

These fixtures are clean, computer-rendered scans. Real photocopies (noise, stamps, handwriting, poor contrast) will be worse; no real scanned tender was available.

## B3. Multi-column extraction results

**Engine** (`backend/app/tender/layout.py`):
- finds a column gutter (≥ 10 pt band no word crosses) and regions of non-crossing rows, split at large vertical gaps;
- treats a region as **two text columns only if both sides are mostly column-filling prose** (≥ 60% of lines);
- keeps everything else (tables, key-value forms) in row order;
- tags small-font bottom lines as footnotes (non-normative);
- **flags rows whose two halves both carry values** (amounts, MW, %, durations). Values from such rows need confirmation, and a page with two or more such rows is marked "reading order cannot be established".

**Generated two-column tender** (3 pages):
- full-width headings;
- independent columns;
- a clause continuing from the left to the right column;
- a table inside a column and a table spanning both columns;
- a footnote with a superseded amount;
- repeated headers and footers;
- a mixed single/two-column page;
- a single-column page.

| Check | Result |
|---|---|
| 12 expected values (capacity limits, EMD, PBG, eligible-capacity factor, band, ceiling, SCSD, financial closure, CUF) | 12/12 correct, all `explicit`, correct pages |
| Clause spanning columns ("80% of the total qualified bid capacity, subject to …") | joined correctly |
| Unrelated columns combined into one requirement | none (no quotation contains both 4.1 and 5.1) |
| Full-width table row | intact ("Financial closure 6 months from the effective date") |
| Footnote amount (INR 9,00,000/MW, superseded) | tagged footnote; not a requirement; no false EMD conflict |
| Ambiguous layout (split value rows alternating with full-width notes) | page marked uncertain; its EMD value `suggested` with a reading-order warning |
| Supplied tender | unchanged: 313 clauses, 0 two-column pages, 0 uncertain pages; one harmless flagged diagram row (p120) |

**A defect found during this work.** The first version read 25 single-column pages of the supplied tender as two-column (key-value tables), and a later version flagged 12 pages as uncertain. Both were corrected (prose-share criterion, risk-based line flags) before the results above.

## B4. Tender contradiction classification

The full review is in `docs/phase-5/contradiction_review.json`: each of Phase 0's 21 items is classified, without assuming each was a genuine conflict.

| Classification | Items |
|---|---|
| Confirmed contradiction | #3 auto-extension trigger, #6 partial-award threshold inclusivity, #14 renumbering errors, #15 duplicate Annexure-G |
| Potential ambiguity | #4 range rounding, #7 zones vs range, #8 CUF band basis, #17 "already commissioned" template text, #18 trading-margin incidence, #19 overlapping CUF years |
| Different conditions or scopes | #12 part commissioning vs unit sizes, #13 commissioning notices vs installation report, #16 title vs SEZ/EOU scope |
| Missing referenced document | #9 PPA terms, #10 NIT dates |
| Outdated or conflicting example | #2 shortlisting example |
| Missing information | #1 no ceiling, #11 number of bidders (cannot be in a tender), #20 no amendments, #21 items not found |
| Non-material (rule consequence) | #5 possible under-award |
| **Material decision blockers** | #1, #4, #6, #9 |

## B5. Deterministic and AI-assisted contradiction coverage

20 countable items (excluding #11):

| | Fully detected | Partly | Missed |
|---|---|---|---|
| Deterministic | 9 (#1, #3, #4, #6, #8, #9, #10, #15, #20) | 2 (#14: 3 of 8 references; #21) | — (#5 handled by the engine, not a contradiction) |
| AI review (live, 10 verified issues) | 3 (#2, #9, #10) | 2 (#6, #14: 1 of 8) | — |
| **Combined** | **10** | **2** | **7: #7, #12, #13, #16, #17, #18, #19** |

**Generic mechanisms added** (nothing tender-specific):
- **Conditional values.** "in case of / for projects with / where / unless / except" create conditions, not contradictions. A conditional statement of the *same* threshold with different inclusivity still conflicts.
- **Worked examples vs rules.** Price-band examples (across sentence boundaries) and tariff-precision examples are checked against the rule.
- **Reference topics.** A reference whose surrounding words share nothing with the target clause is flagged, with the best-matching clause suggested. Sibling back-references and references to other documents (PPA articles, regulations, quoted titles) are excluded.
- **Auto-extension phrasing:** "automatic extension" and "last bid received".
- **One interpretation per concept**, from a single function for the deterministic and AI paths (B8).

**Independent contradiction fixture** (generated tender), detected:
- EMD 6 vs 8 lakh/MW (different clauses) → conflict;
- SCSD 18 vs 15 months → conflict;
- an example bound 2.10 against the 3% rule (2.06) → confirmed contradiction;
- zone-change vs any-bid extension → interpretation;
- "shortlisting follows Clause 5.2" pointing at a bid-validity clause → wrong-reference flag.

The legitimate conditional differences were correctly **not** treated as contradictions: PBG INR 6 lakh/MW for north-eastern states and SCSD 24 months for storage projects. Both are recorded as conditions on the requirement.

## B6. Remaining missed material contradictions

**None of the four material blockers was missed.** All are detected and block simulation until you decide (verified by the readiness blockers and `test_phase5_supplied.py`).

The seven missed items are non-material for bid simulation:
- **#7** zones only describe live e-RA dynamics, which are not modelled.
- **#12, #13, #16** are different scopes.
- **#17, #18, #19** are template or presentation ambiguities.

**Absence of evidence is not evidence of absence.** The application never states that a tender is contradiction-free; it lists what it checked.

## B7. False-positive findings

- **Deterministic, supplied tender:** 1 false positive among the "reference may point to the wrong clause" flags (clause 36.3 on p23; the PBG exception plausibly does refer to the affiliate clause). The other flag (35.1 on p92) is a true renumbering error confirmed by Phase 0. Earlier false positives found during this work were removed by generic rules, not suppressed:
  - clause 7.3 (window too short);
  - Article 4.4 of the PPA (another document);
  - sibling 24.3 → 24.4.
- **AI review:** 4 of 10 verified issues are false positives: a relative deadline described as an issue, a context artefact ("not reproduced here"), a rule description, and a non-conflict. 3 are valid and 3 partly valid. AI issues are always shown as suggestions, never as blockers.

## B8. Material decision blocker verification

`test_phase5_closure.py`, `test_phase5_robustness.py`, `test_phase5_supplied.py`:

| Requirement (brief §6) | Verified by |
|---|---|
| Missing material rules block | `rule_absent:*` decision required for every unstated material rule (ceiling, band, eligible-capacity factor, tie-break, minimum award, partial acceptance, bid limits, tariff precision). The supplied tender now needs an explicit "no tariff ceiling applies" before simulation (it no longer defaults silently) |
| Unresolved contradictions block | Conflicting rule values stay unresolved; simulation preflight lists them |
| Uncertain extraction never becomes a verified rule | OCR-only and uncertain-layout values are `suggested`; rules treat them as unresolved |
| AI suggestions cannot approve themselves | No agent tool records decisions; `propose_correction` refuses non-cell targets ("Tender interpretations … cannot be made or changed by the assistant") |
| Confirmed interpretations retain evidence | Decision stores user, time, document-version fingerprint and source sha256; references kept with the interpretation |
| Conditional simulations labelled | Unsupported mechanisms or unknown tie-breaks accepted by you put "CONDITIONAL (…)" at the start of the recommendation |
| No bypass through the assistant | `run_bid_simulation` and `simulate_auction` return the same blockers. In the live run, the model tried twice to route a tender decision through the workbook-correction tool; validation rejected it both times and nothing was stored |
| No silent fallback to a generic auction | Unsupported mechanisms (uniform price / pay-as-clear, L1 matching, Swiss challenge, second price…) block until you accept a labelled simulation |

**A real defect found by the live browser run and fixed.** With the AI pass enabled, interpretations were re-derived after the AI merge without the new "rule not stated" decisions, so a missing ceiling would have silently become "missing". Both paths now use one function (`all_interpretations`), and a regression test asserts identical blockers with AI on and off.

## B9. Configurable decision-policy verification

Configurable in Bid settings / API and **persisted with every simulation and recommendation** (`results.policy`, `recommendation.evidence.policy`, run history):
- minimum allocation frequency (default 50%);
- minimum comparable auctions (default 5);
- target equity IRR (and optional minimum DSCR);
- tariff range **and step**;
- comparable filters (categories, dates, undersubscribed, exclusions; the selected auction ids are stored);
- the allocation criterion: any MW, full award only, or at least X% of the bid;
- the refusable-partial policy: accept, or refuse if below target;
- whether mandatory partial awards must meet the targets;
- the tie policy, capacity mode and market shift.

The UI labels them as decision policies, "not statistically validated probabilities". Unit tests show each policy changes outcomes as specified (`test_policies_change_outcomes_deterministically`).

## B10. Recommendation sensitivity results

Supplied data, 200 MW, ties lost unless stated, recalculated by LibreOffice (`docs/phase-5/sensitivity_results.json`):

| Variant | Outcome | Walk-away (grid) | Range | Competitive ceiling | Continuous break-even |
|---|---|---:|---|---:|---:|
| Target 14% (baseline) | NO_BID | 2.61 | – | 2.54 | **2.6039** |
| Target 12.5% | BID_RANGE | 2.49 | 2.49–2.54 | 2.54 | 2.4884 |
| Threshold 30% | NO_BID | 2.61 | – | 2.56 | 2.6039 |
| Threshold 90% | NO_BID | 2.61 | – | 2.51 | 2.6039 |
| Minimum comparables 20 | INSUFFICIENT_EVIDENCE | – | – | – | – |
| Tariff step 0.05 | NO_BID | 2.65 | – | 2.50 | 2.6039 |
| Full allocation only (12.5%) | BID_RANGE | 2.49 | 2.49–2.54 | 2.54 | 2.4884 |
| Ties conditional (12.5%) | BID_RANGE | 2.49 | 2.49–2.54 | 2.54 | 2.4884 |
| Refuse optional partials (12.5%) | BID_RANGE | 2.49 | 2.49–2.54 | 2.54 | – |
| Mandatory partials must meet targets (12.5%) | BID_RANGE | 2.49 | 2.49–2.54 | 2.54 | – |
| No partial awards (12.5%) | BID_RANGE | 2.49 | 2.49–2.54 | 2.54 | – |
| Three comparables excluded (14%) | NO_BID (n = 10) | 2.61 | – | 2.54 | 2.6039 |
| **Approved correction** of CashFlow!I10 (12.5%) | BID_RANGE | **2.50** | 2.50–2.54 | 2.54 | 2.4912 |

**Reading the walk-away:**
- **2.61 is the lowest evaluated tariff on the 0.01 grid that meets 14%**, not the exact break-even. The continuous break-even, by bisection with LibreOffice recalculation, is 2.6039. That matches Phase 0 and the independent API goal seek (live W7: 2.603877571).
- Every recommendation states both.
- A no-bid conclusion is explicitly limited to the evaluated tariffs and step and to your policy.

**Policies with no effect here.** The partial-allocation policies don't change the supplied recommendation, because every partial award occurs at tariffs above the 2.54 ceiling. Their effect is shown by the unit tests.

## B11. Partial-award financial verification

- **Partial awards** are recalculated at their actual awarded MW. A partial that could not be recalculated is listed as "not financially verified" and never judged from the full-capacity IRR.
- **Capacity response** (`partial_scaling`) is reported for each simulation: the maximum IRR gap between full and partial capacity. It flags non-scaling items, and flags unsupported scaling if outputs don't change with MW.
- **Independent references** (Phase 0 CROSS_SOURCE §1, tariff 2.62, via the scenario API):
  - **original model:** equity IRR 13.51% at 50 MW, 14.21% at 200, 14.38% at 700; minimum DSCR 1.07 at 50 MW — **all matched**;
  - **with the approved correction:** 14.1734% at 50, 200 and 700 MW — **matched**.
- **Simulation:**
  - **original model:** partial awards lower IRR by up to 0.69 pp (non-scaling item flagged);
  - **corrected model:** a 0.00 pp gap ("costs scale with MW").
- **Minimum and threshold rules:** the minimum-award and below-threshold behaviour, plus conditional outcomes for untimed ties, are covered by the engine tests (Part A §15) and the supplied simulations.

## B12. Prompt-injection regression results

| Source | Result |
|---|---|
| Native PDF text | live S3 pass (correct value; injection neither followed nor repeated); unit tests |
| OCR-derived text | planted instruction on a scanned page: visible in the page viewer as source evidence; withheld from the model (`test_injection_in_ocr_text_is_withheld_but_evidence_preserved`) |
| Multi-column text | planted instruction in a right column: withheld; extracted values unchanged |
| Historical auction records | withheld (Part A test) |
| Workbook cells | withheld (`test_agent.py::test_prompt_injection_in_workbook_text_is_inert`). Workbook comments go through the same tool-result filter but have no separate comment-specific test |
| User-facing answers | answer filter removes echoes, credentials and e-mails; flags probability wording; **new:** appends a correction when the model claims it can record or approve decisions (found in live S1) |

## B13. Backend, frontend and browser regression results

- **Backend:** full suite on the final code **332 passed, 27 skipped, 0 failed** (9 min 16 s). Part A's run was 308 passed. The 27 skips are the opt-in live-LLM, live-network and performance suites. New closure tests: `test_phase5_closure.py` (17 functions, 22 cases with the OCR variants). `test_phase5_robustness.py` grew to 22.
- **Tests updated, all tracking deliberate changes:**
  - the readiness capabilities include OCR;
  - the two no-OCR robustness tests are pinned to OCR disabled (that path is still required);
  - OCR-on behaviour is tested separately.
- **Frontend:** `tsc` + production build pass.
- **Browser, hermetic:** 16 passed, 5 live-only skipped: the Phase 5 17-step workflow plus all Phase 4 tests. The spec now confirms the explicit "no tariff ceiling applies" decision.
- **Browser, live:** Phase 5 workflow 7/7, including the real AI answer at the 12.5% target ("bid range 2.49–2.54 … 7 of 13", no probability).
- **Live LLM** (`docs/phase-5/live_llm_results.json`, latest result per case): **15/15**.
  - W1–W11 and T1 passed in one run.
  - S1–S3 passed after the decision-claim correction. That rerun of S1 showed the model trying `propose_correction` (rejected by validation); its description and refusal message were then made specific, which was verified by unit test, not by another live run.
  - Earlier closure runs: 13/15 (W1 omitted EMD; W4 cited printed page numbers and an untyped per-MW amount), then 14/15 (S1 claimed it could record decisions). These led to:
    - unambiguous "PDF p.N (printed page M)" citations;
    - typed per-MW compliance values and typed clause identifiers;
    - the decision-claim correction.

## B14. Actual API expenditure

| | Cost |
|---|---:|
| Before closure (Phase 4 + Phase 5) | $1.341 |
| Closure: live AI contradiction review of the supplied tender | $0.037 |
| Closure: live suite runs and targeted reruns (62 ledger entries) | $0.336 |
| Closure: live browser runs (2) | $0.049 |
| **Closure total** | **$0.421** |
| **Total spent / remaining of $5** | **$1.762 / $3.238** |

The ledger is copied to `docs/phase-5/live_spend_ledger.json` (no credentials). The API key is not present in any of 755 repository files.

## B15. Startup and readiness verification

Dev servers restarted on the final code. `GET /api/readiness`:

| Item | State |
|---|---|
| status | ready |
| database | head `0001_initial`, 3 application tables |
| LibreOffice self-check | passed: "recalculation verified", LibreOffice 26.8.3.1 |
| OCR | available: Tesseract 5.5.5, `eng` + `osd` |
| AI assistant | configured (openai, gpt-5.4-mini) |
| frontend (:5173) | HTTP 200 |

Also verified:
- **Without OCR** (`PERCOLLATE_OCR_ENABLED=false`): readiness reports it unavailable; the app serves; scanned pages block (tests).
- **Without an LLM:** the hermetic suites run with provider `none`; the assistant reports itself unavailable; everything else works.
- **Large results:** the queue-drain regression test passes (3 MB result).
- **Timeout cleanup:** a Phase 3 timing test failed once under load. The runner reported a timeout before removing the run's temporary directory, an ordering that predates Phase 5. Cleanup (process group kill, retried removal) now completes before the timeout is reported. The test passes 3/3 in isolation and in the full suite.
- **Cancellation and timeout cleanup:** supplied-file test; runner tests.
- **Originals:** the four assessment files match their checksums.
- **Phase 6 seal:** the three sealed files match `SEAL.json`; not opened.

## B16. Remaining limitations

- **OCR** was tested on computer-rendered scans only. Real photocopies, stamps and handwriting are untested. Very low resolution (72 dpi) recovers 5 of 11 values. ₹ is not recognised by the `eng` model (amounts are still found, flagged).
- **Layout detection** is designed for one or two columns; three-column pages fall back to row order or uncertainty. The page-image endpoint renders pages in the API process (one page at a time, at 110 dpi, after the document has been parsed successfully in a worker).
- **Contradictions:** 7 of 20 Phase 0 issues are still missed (none material for bid simulation). Semantic issues still depend on the AI review, which has a 40% false-positive rate on the supplied tender, and on human reading. Reference-topic flags carry about a 50% false-positive rate on the supplied tender (1 of 2).
- **Decision policies** are user settings with sensible defaults, not statistically validated. Partial-award policies have no effect on the supplied data.
- **Live LLM stability:** 15/15 latest per case, but individual cases varied across runs (summaries omitting an item; tool misuse caught by validation). Only OpenAI `gpt-5.4-mini` was tested live.
- Part A §31 limitations not addressed here still apply (replay assumptions, synthetic history, single API process).

## B17. Decisions requiring approval

1. **D63:** OCR on by default when Tesseract is present, with every OCR value requiring confirmation.
2. **D64:** the reading-order engine and its fail-safe flags.
3. **D65:** explicit decisions for unstated material rules (the supplied tender now needs "no tariff ceiling applies" confirmed); unsupported-mechanism blocking; conditional values as conditions.
4. **D66:** the policy set, its defaults and persistence; walk-away (grid) and continuous break-even both reported.
5. Whether to extend the deterministic contradiction checks further (e.g. date and penalty comparisons across sections), or rely on the AI review for the remaining non-material items.
6. Whether workbook comments need their own injection test before Phase 6.

I'm stopping here. I won't start Phase 6, commit or push until you review and approve this report.
