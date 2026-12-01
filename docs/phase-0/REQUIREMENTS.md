# Requirements & Traceability

## Sources

- **[A]** `Percollate - Take at home assignment.docx`, cited by paragraph number in document order (for example A·P11).
- **[I]** Interviewer instructions relayed in the Phase 0 brief. These are *not* in the docx; they were reported verbally or separately.
- **[P]** Our own proposal or inference. These are kept separate from what is required.

## 1. Requirements by category

### Mandatory (explicit in [A])

| ID | Original wording (abridged quote) | Source |
|---|---|---|
| M1 | "Excel ingestion: Make sense of the workbooks without assuming a fixed template: sheets, tables, formulas, named ranges, merged headers, hardcoded values, units." | A·P11 |
| M2 | "We'll run it on a workbook you haven't seen." | A·P11 |
| M3 | "The agent should build an understanding of the model: which inputs drive which outputs, which assumptions matter, and what looks wrong." | A·P12 |
| M4 | "…act on that understanding by running scenarios, finding a breakeven, or explaining a number." | A·P12 |
| M5 | "Chat can be one way in, but it shouldn't be the main output. Show us what the agent understands about the model." | A·P12 |
| M6 | "Pull out what matters from the RfS (capacity limits, eligibility, auction rules, timelines, penalties, guarantees)" | A·P16 |
| M7 | "combine it with the market history and the bid model, and simulate the auction to recommend a bid range." | A·P16 |
| M8 | "Show the trade-off between the chance of winning and the return." | A·P16 |
| M9 | "The user is a bid manager: not technical, short on time, and responsible for a large amount of money." / "Can they trust it and act on it without you there?" | A·P17 |
| M10 | "A Git repo with setup instructions" | A·P26 |
| M11 | "A README covering what you built and why, what you left out, where it breaks, and one page on how this becomes a product a renewable developer would pay for" | A·P27 |
| M12 | "LLM: any provider. Tell us what it costs to run." | A·P23 |

### Evaluation criteria ("→ We're measuring…" in [A])

| ID | Criterion | Source |
|---|---|---|
| E1 | How reliable and robust the ingestion pipeline is, including on an unseen workbook | A·P11 |
| E2 | Depth of understanding and the knowledge base the agent builds | A·P12 |
| E3 | Speed, and whether the numbers are correct | A·P12 |
| E4 | How much useful context is extracted from *this specific* tender and carried through to the recommendation | A·P16 |
| E5 | UI intuitiveness and trust: can the bid manager act on it without us there | A·P17 |
| E6 | Product thinking as much as engineering | A·P5 |

### Technical constraints

| ID | Constraint | Source |
|---|---|---|
| C1 | About 4–6 hours of work, submitted within 24 hours of starting | A·P20 |
| C2 | Any stack; **bonus for a Python backend and TypeScript frontend** | A·P21 |
| C3 | Any AI tools and any LLM provider | A·P22–23 |
| C4 | Must demonstrate meaningful agentic capability | I |
| C5 | Business problem-solving and architecture matter more than UI polish | I |
| C6 | Multiple users without interfering with each other | I |
| C7 | No cloud deployment required; must run locally after cloning a private GitHub repo | I |
| C8 | Minimal database (ideally 2–3 tables) **with migrations** | I |
| C9 | Must not be designed around the sample files only; reviewers will use their own files and questions | I (consistent with A·P11) |

### Submission requirements

M10, M11 and M12 above. There is also a 45-minute walkthrough call with live extension (A·P28), so the code must be easy to extend live: readable, modular, with a fast dev loop.

### Inferred requirements [P]

| ID | Inference | Basis |
|---|---|---|
| R1 | Numbers shown to the user must come from deterministic calculation, never from LLM text | E3 and M9 ("responsible for a large amount of money") |
| R2 | Every extracted tender fact and model fact must cite its source (page or clause, sheet!cell) | E5 (trust), E4 |
| R3 | Workbook issues ("what looks wrong") must be shown as a first-class list, not hidden in chat | M3, M5 |
| R4 | The app must degrade safely on workbooks it cannot calculate (show understanding, block numbers) | M2, R1 |
| R5 | Original uploaded files are never modified; scenarios run on copies or in-memory overrides | Integrity |
| R6 | The auction "chance of winning" must expose its sample size and assumptions | M8 with thin data (AUCTION_DATA_ANALYSIS §5) |
| R7 | The tender ingestion must handle *this* RfS deeply (E4); generalising to other tenders is secondary | E4 wording "a specific tender" |

### Open questions

| ID | Question | Why it matters | Proposed default if unanswered |
|---|---|---|---|
| Q1 | ~~Will reviewers also upload a different tender PDF or auction file?~~ **Resolved:** assume any of the three may be replaced (N6) | A·P11 | – |
| Q2 | ~~Authentication?~~ **Resolved:** minimal but real local auth with backend ownership checks (N7) | C6 | – |
| Q3 | ~~LLM provider?~~ **Resolved:** Anthropic Claude, model and key configured by env; deterministic-only mode without a key (D5) | M12 | – |
| Q4 | Should the README's product page and cost estimate use measured token usage? | M12 | Yes, measured from logged runs |
| Q5 | Are the real SECI result PDFs expected to be ingested, or is the compiled Excel enough? | A·P8 | Excel only (time budget) |

## 2. Traceability matrix

Priority: P0 = must have for the assessment; P1 = important robustness or usability; P2 = optional.

| Req ID | Original requirement | Source | Interpretation | Proposed functionality [P] | Priority | Acceptance criteria | Verification method |
|---|---|---|---|---|---|---|---|
| T1 | Ingest workbooks without a fixed template | M1, M2, E1 | Structural parse that does not depend on sheet names or addresses | Workbook parser → normalised Cell/Formula/Name graph; label-value pairing heuristics; unit detection from adjacent cells and number formats | P0 | Parses the sample plus ≥1 independently structured fixture; metamorphic variants yield identical semantic mappings | Unit, metamorphic and held-out fixture tests |
| T2 | Detect named ranges, merged headers, hardcoded values, units | M1 | These must be surfaced, not ignored | Inventory panel: names (used or unused), merged ranges, hidden sheets, hardcodes inside formula rows, unit annotations | P0 | Sample: finds `Tariff`, unused `Scenario`, hidden `Inputs_old_v2`, `CashFlow!I10` hardcode | Fixture assertions |
| T3 | Input → output understanding | M3, E2 | Dependency graph plus semantic roles | Precedent/dependent graph; classify inputs, calcs, outputs; LLM labels semantic roles from labels and units, validated against graph facts | P0 | Equity IRR traced to its 30+ leaf inputs; roles shown with evidence cells | Graph tests; check LLM mapping against a hand-labelled answer key |
| T4 | Which assumptions matter | M3 | Sensitivity ranking | Deterministic tornado (±x% on each input) via the evaluator | P0 | Ranks CUF, tariff and capex top 3 on the sample | Compare with independent model numbers |
| T5 | What looks wrong | M3 | Model-audit checks | Rule-based checks (hardcode in a formula row, unreferenced inputs, inconsistent ranges, whole-number percent, stale text, hidden sheets) plus LLM explanation | P0 | Finds F1–F6 and F9 on the sample | Fixture assertions; seeded-defect fixtures |
| T6 | Run scenarios | M4 | Override inputs → recompute | Scenario API with overrides on a copy; results via evaluator | P0 | Tariff 2.70 → equity IRR 15.26% (±0.01 pp) | Regression vs independent model |
| T7 | Find a breakeven | M4 | Goal seek | Bisection or Brent on any input for any output target | P0 | Tariff for 14% equity IRR = 2.6039 (±0.0005) | Regression vs independent model |
| T8 | Explain a number | M4 | Trace plus narrative | Calculation-path view (formula chain with values) plus LLM explanation grounded in that trace | P1 | Explanation cites cells actually in the precedent set | Grounding check: every cited cell ∈ precedents |
| T9 | Chat is not the main output | M5 | Structured views first | "Model understanding" page: KPIs, drivers, issues, graph; chat as a side panel | P0 | All of T2–T7 are visible without using chat | Manual review |
| T10 | Extract tender context | M6, E4 | Specific RfS facts with citations | PDF → page text → sectioned extraction (LLM with schema) + deterministic regex for numbers → requirement list with page and clause | P0 | Capacity limits, EMD, PBG, timelines, e-RA rules extracted with correct page refs | Answer key from TENDER_ANALYSIS |
| T11 | Combine with market history | M7 | Comparable selection plus normalisation | Auction file ingestion with column mapping, unit and date normalisation, dedup | P0 | Q1–Q4 defects detected and handled | Fixture tests |
| T12 | Simulate auction, recommend a bid range | M7 | Rule-based replay | Historical replay with tender allocation rules (bucket filling, partial) | P0 | Reproduces historical awards exactly; recommendation = tariff range with stated assumptions | Replay-equals-history test |
| T13 | Win vs return trade-off | M8 | Frontier chart | For a tariff grid: historical win share, expected MW, equity IRR, min DSCR | P0 | Chart with walk-away tariff (IRR ≥ target) and win-share curve | Numbers cross-checked against T6 and T12 |
| T14 | Non-technical, trustworthy UI | M9, E5 | Plain language, provenance, warnings | Source badges, confidence and evidence on every number, blocked states explained | P0 (basic) / P1 (polish) | Bid manager can answer "what should I bid and why?" from one screen | Walkthrough script |
| T15 | Git repo plus setup | M10, C7 | One-command local run | `./setup.sh` then the two documented start commands (native only; Docker removed, D76); seed data optional | P0 | Fresh clone runs on macOS and Linux | Clean-copy setup test (Phase 6B) |
| T16 | README content | M11 | Required sections | Built and why; left out; where it breaks; product page; LLM cost | P0 | All sections present | Checklist |
| T17 | LLM cost | M12 | Measure tokens | Per-run token and cost logging; README table | P0 | Cost per typical run reported | Logged runs |
| T18 | Multi-user isolation | C6 | Per-user projects and runs | Users → projects → runs; per-project storage dirs; no shared mutable state | P0 | Two users' parallel runs do not see each other's files or results | Concurrency test |
| T19 | Minimal DB plus migrations | C8 | 3 tables, Alembic | users, projects, runs (JSON columns) | P0 | `alembic upgrade head` on a fresh DB | Migration test |
| T20 | Agentic capability | C4 | LLM chooses tools, deterministic tools compute | Tool-calling agent over the model knowledge base (inspect, trace, scenario, goal-seek, sensitivity, audit) with step limits | P0 | The agent answers an unseen-workbook question by invoking tools; transcript shows tool calls | Integration test with a mocked LLM plus one live run |
| T21 | Safe failure on unsupported inputs | C9, R4 | Explicit blocked or partial states | Cache-fidelity gate, unsupported-function list, file validation | P0 | Corrupt or encrypted file → clear error; unsupported function → "calculations blocked" | Adversarial tests |

## 3. Mandatory requirements added at the Phase 0 review [I, 2026-11-29]

All of these are **P0**. Robustness is a primary acceptance criterion, not an enhancement.

| ID | Requirement | Interpretation | Acceptance criteria | Verification |
|---|---|---|---|---|
| N1 | **Generic financial model health scanner** covering: disconnected or unused assumptions; hardcodes inside formula patterns; incomplete calculation ranges; inconsistent units and percentage representations; hidden or stale assumptions; written notes contradicting recalculated outputs; broken references; calculation errors; suspicious financial relationships | Detectors work on structure (dependency graph, R1C1 formula patterns, time-axis extents, labels, units, sheet state), never on sample names, addresses or values. Every finding is classified as **confirmed structural defect** (provable from structure) or **review required** (possible business-model issue) | On the sample, finds the Phase 0 defects F1–F6 and F9–F10 without sample-specific code. On seeded-defect fixtures built from *independent* workbooks, finds ≥ 90% of seeded defects. On clean independent fixtures, no false "confirmed" findings | Seeded-defect fixtures (defects injected by a separate generator with a recorded answer key); clean held-out fixture; grep check that no sample sheet name or address appears in `backend/` |
| N2 | **Generic data-quality scanner** for auction data covering: duplicates; mixed tariff units; mixed currencies; inconsistent dates; missing fields; invalid values; inconsistent bidder identities; bids conflicting with documented auction restrictions; insufficient comparable data | Every normalised field keeps `source_value`, `normalized_value`, `transformation`, `confidence`. Ambiguous normalisations (unit or date ambiguity, identity merges) are **proposed, not applied**, until confirmed | Detects Q1–Q8 on the sample. On a mutated auction file (renamed and reordered columns, mixed date formats, paise rows, USD rows, duplicates, missing columns) every defect is reported and nothing ambiguous is silently converted | Mutation-generated fixtures with an answer key; property test: a round trip from normalised back to source is lossless |
| N3 | **Original vs corrected model** | Original workbook immutable. Corrections are user-approved overlay patches (cell value or formula), each with rationale, linked issue, author, timestamp and status, reversible. Scenarios can run on original, corrected, or both side by side | No correction is applied without explicit approval. Reverting restores identical outputs to the original (bit-equal). Original file hash unchanged after any number of corrections. Comparison view shows original vs corrected KPIs | Unit tests on the overlay; hash check; API test that a correction cannot be activated without an approve call |
| N4 | **No-bid outcome** | Recommendation outcomes: `BID_RANGE`, `NO_BID`, `INSUFFICIENT_EVIDENCE`, `BLOCKED`. `NO_BID` when the walk-away tariff (financial floor) exceeds every tariff that is competitive under the stated replay criteria, or when tender constraints cannot be met. The explanation states which constraint binds. Users can explore alternative assumptions (deterministic "what would need to change") | A fixture where the floor exceeds all competitive tariffs yields `NO_BID` with the binding-constraint explanation. A fixture where they overlap yields `BID_RANGE`. Missing interpretations or an uncalculable model yields `BLOCKED`, never a range | Decision-table unit tests over constructed inputs |
| N5 | **Historical replay methodology and disclosure** | Output wording: *"Received an allocation in k of n comparable historical auctions under the stated replay assumptions."* Never called a probability. A disclosure block must always be present: synthetic source, n, comparability criteria, rule differences between history and current RfS, absence of C&I examples, competitor-behaviour assumptions (final tariffs held fixed), limits on timing, ties and partial allocation. **Conflicting tender clauses that affect the replay block the simulation until the user records an interpretation** | The UI and API never emit a percentage "probability of winning". Disclosure fields are mandatory in the response schema. Simulation returns `BLOCKED` with the list of required interpretations until they are provided; chosen interpretations are stored with each run | Schema tests; API test for the blocked state; snapshot test of the wording |
| N6 | **Unknown-input compatibility for all three inputs** (workbook, tender, auction data) | Structure and semantics are discovered dynamically. A declared support matrix with capability levels (L0 rejected → L3 fully usable) per input type. Unsupported files fail safely: no crash, no corruption, no misleading output | Adversarial suite passes for all three input types. A second tender PDF (different layout) and a second auction file (different schema) reach at least L1 with correct, explicit messages about what is unavailable | Adversarial and fixture tests per input type |
| N7 | **Minimal real authentication and ownership** | Local username and password (scrypt hash, stdlib); signed, expiring session token in an HttpOnly cookie; every project and run query scoped to the authenticated user on the backend; foreign IDs return 404 | No endpoint accepts a user ID from the client. Cross-user access tests return 404 for projects, runs, files and downloads. Tokens are tamper-evident and expire | API tests with two users; tampered and expired token tests |

### Traceability additions

| Req ID | Linked to | Phase | Priority |
|---|---|---|---|
| T22 | N1 health scanner | 3 | P0 |
| T23 | N2 data-quality scanner | 5 | P0 |
| T24 | N3 corrections overlay plus comparison | 3 (engine), 6 (UI) | P0 |
| T25 | N4 recommendation outcomes incl. no-bid | 5 | P0 |
| T26 | N5 replay disclosure plus interpretations | 5 | P0 |
| T27 | N6 support matrix plus safe failure, all inputs | 2–5 | P0 |
| T28 | N7 auth plus ownership | 2 | P0 |

T5 (audit rules) is superseded by T22.

## 4. Phase 5 status (2026-11-30)

| Req ID | Status after Phase 5 | Evidence |
|---|---|---|
| T10 Extract tender context | **Met** for the catalogue concepts: deterministic extraction with verbatim quotes verified on their page; optional AI pass with code-side quote verification. Supplied tender: 24/24 Phase 0 reference values correct, on the right pages | `test_phase5_supplied.py::test_tender_extraction_against_phase0_reference`; Phase 5 report §4–6 |
| T11 Combine with market history | **Met**: generic ingestion, traceable normalisation, Q1–Q8 detected on the supplied data | `test_phase5_supplied.py::test_market_quality_against_phase0_reference`, `test_phase5_robustness.py` |
| T12 Simulate auction, recommend a bid range | **Met**: deterministic rule engine from tender rules + user decisions, historical replay, recommendation with four outcomes. Replay reproduces the Phase 0 frontier exactly | `test_phase5_engine.py`, `test_phase5_supplied.py::test_full_bid_simulation_matches_phase0_frontier` |
| T13 Win vs return trade-off | **Met**: frontier of k/n and LibreOffice-recalculated equity IRR / min DSCR per tariff, walk-away and competitive ceiling, partial awards, levers | Browser steps 12–15 |
| T14 Non-technical UI | **Met (basic)**: Tender, Market, Bid simulation tabs; blocked, no-bid and insufficient-evidence states shown as outcomes | `frontend/e2e/phase5.spec.ts` |
| T23 / N2 data-quality scanner | **Met**: duplicates, possible duplicates, unit/currency, dates, missing values, invalid numbers, award vs quoted/capacity, ceilings, winners-only, incomplete stacks, undersubscription, unusual values, reconciliation | `market/ingest.py`; report §12 |
| T25 / N4 outcomes incl. no-bid | **Met**: `BID_RANGE`, `NO_BID`, `INSUFFICIENT_EVIDENCE`, `BLOCKED` | `test_phase5_engine.py::test_recommendation_outcomes` |
| T26 / N5 replay disclosure + interpretations | **Met**: "k of n" wording, disclosure block, interpretations confirmed only by the user and bound to the document version | report §7, §16 |
| T27 / N6 unknown inputs | **Met for tested variations** (other authority wording, amendments, scanned/mixed PDFs, CSV with other headers, offset/two-row headers, kW/paise/currency units, winners-only). Held-out fixtures remain sealed for Phase 6 | `test_phase5_robustness.py` |

## 5. Phase 5 closure status (2026-11-30)

| Requirement | Status | Evidence |
|---|---|---|
| Scanned PDF support (OCR) | **Met** for generated scans: 300 and 100 dpi, rotated 90°/180°, skewed ±3–5°: 11/11 values correct (≥ 10/11 required by test), 0 wrong; 72 dpi: 5/11 correct, 0 wrong (abstentions). All OCR values require confirmation | `test_phase5_closure.py` |
| Multi-column extraction | **Met** for generated two-column tenders (12/12 values, citations, no cross-column mixing, footnotes non-normative); unreliable reading order flagged | `test_phase5_closure.py` |
| Contradiction detection | **Partly met**: 10 of 20 Phase 0 issues fully detected (det. + AI), 2 partly; all 4 material blockers detected; 7 non-material missed | `docs/phase-5/contradiction_review.json` |
| Material decision safety | **Met** | `test_phase5_closure.py` (absent rules, OCR values, unsupported mechanisms, agent bypass) |
| Configurable decision policies | **Met**; persisted per simulation; sensitivity verified on the supplied data | `docs/phase-5/sensitivity_results.json` |

## 6. Phase 6A status: held-out and unfamiliar inputs (2026-11-30)

| Requirement | Status | Evidence |
|---|---|---|
| Robustness to unfamiliar financial workbooks | **Met for the tested structures** (15 generated + 2 held-out + 2 public). First attempt: 0 incorrect confident mappings on generated models, 1 on H1, 2 per CREST model (all fixed); financial values match independent oracles to ≤ 1e-12. Circular models needing iteration are blocked (unsupported) | `docs/phase-6/PHASE_6A_REPORT.md` §3–6, §19 |
| Tender extraction on unfamiliar tenders | **Met for the tested documents** (U1, U7, C2, public RTC-V: 0 incorrect explicit values); citations valid except one subscript formula excerpt | Report §7–8 |
| Scanned / OCR documents | **Met**, with mandatory confirmation; a scanner's embedded OCR layer is now treated as OCR (genuine public scan) | Report §9 |
| Material contradiction detection | **Met for the tested material cases** (C2 3/3 post-fix); not a complete legal review | Report §10 |
| Unsupported mechanisms blocked | **Met** (8/8 dev, 11/12 reserved at first evaluation, 12/12 post-fix; 0 false positives on real tenders) | Report §3, §19 |
| Unfamiliar auction datasets | **Met for header-row layouts** (public CERC values, reserved 24/24); sheet-per-auction / group-header layouts blocked with an explanation | Report §11 |
| Cross-source safety (units, versions, comparables) | **Met** after D69 (unit guard); source replacement invalidates results | Report §12 |
| Four recommendation outcomes | **Met** against independently specified cases | Report §13 |
| Prompt-injection resistance (workbook comments and other carriers) | **Met by code-enforced controls**; filter (defence in depth) 11/12 on reserved phrasings | Report §14–15 |

## 7. Phase 6B status: stress, security and operational reliability (2026-12-01)

| Requirement (Phase 0 §13–15, N7) | Status | Evidence |
|---|---|---|
| Authorisation on every route | **Met**: 64 routes × unauthenticated / anti-forgery / cross-user / mixed-id / malformed probes, 0 violations (initial and post-fix); a regression test enumerates the routes from the app | `docs/phase-6/PHASE_6B_REPORT.md` §4.1, `tests/test_phase6b.py` |
| Adversarial files (corrupt, bombs, XXE, external links, oversized) | **Met after fixes**: 43 cases; no file read, network fetch or crash; memory bounded before allocation | Report §4–6 |
| Concurrent users, no leakage, results equal to independent references | **Met**: 8 users end to end; outputs equal to the oracle (≤ 4e-15) and to a serial run | Report §10 |
| Interrupted / failed runs, DB contention, storage exhaustion | **Met after fixes**: no run lost, stuck or falsely successful; 503/507 with retry guidance; recovery without restart | Report §6–7 |
| Resource limits chosen from measurements | **Met**: limits table with measured time and memory at and over each limit | Report §9 |
| Credential and personal-data protection | **Met**: canary key, password and email absent from logs, responses and files; owner-only permissions | Report §6 |
| Abuse resistance (sign-in) | **Met after fixes**: per-account throttling, bounded locks, known-device protection | Report §6–7 |
| Reproducible native setup (no Docker) | **Met**: clean-copy setup from `setup.sh` in an isolated directory | Report §11 |
