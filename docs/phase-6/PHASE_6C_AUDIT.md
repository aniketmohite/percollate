# Phase 6C, step 1: UI audit and redesign plan

Date: 2026-12-01. Audit only: no UI code has been changed, and nothing is committed, pushed or deployed.

**Method**
- The running application (dev servers on :5173 and :8000, final Phase 6B code) was driven end to end in Chromium with the **supplied assessment files**: register, project, three uploads, model analysis, tender, interpretations, market, simulation at 14% and 12.5%, and both AI assistants. Desktop width is 1440 px, with extra captures at 1024 px and 390 px.
- **58 screenshots** are in `tmp/phase6c/screenshots/`. They are local and git-ignored, because they show supplied-file content. The index is in §1.
- The review is written from the point of view of a non-technical bid manager seeing the product for the first time.
- One element-level measurement was taken to confirm a layout bug.
- The live AI was used for 3 calls (model-concept review and 2 questions): **$0.0196**, recorded in the ledger (total $2.245 of $5; $2.755 left).

## 1. Screenshots of the current application

| # | Screen | # | Screen |
|---|---|---|---|
| 01–02 | Sign-in, sign-in error | 30 | Tender: requirements, decisions, structure checks, rules, compliance (one page) |
| 03–04 | Registration, disabled submit for a short password | 31 | Tender: citation → page text viewer |
| 05–06 | Projects: empty, one project | 32–33 | Tender: rules needing decisions; decisions resolved |
| 07–09 | Project: empty slots, upload error, three files uploaded | 34 | Tender: compliance check at 200 MW |
| 10–14 | Model workbench: not analysed, analysing, analysed, recalculating, overview after concepts | 35–38 | Market: not analysed, quality and proposed transformations, comparables after a decision, records (changed only) |
| 15–16 | Worksheet inspector; Equity IRR cell with formula and precedents | 39–41 | Bid simulation: before settings, settings ready, progress |
| 17–18 | Assumptions & mappings: all, needs confirmation | 42–43 | Recommendation at 14%: **No bid** (full page, viewport) |
| 19–20 | Model health; correction-group builder | 44 | Replay of one tariff with execution trace |
| 21–23 | Financial tools: initial, goal seek running, scenario and goal seek results | 45 | Recommendation at 12.5%: **Bid range 2.49–2.54**, with alternative capacities |
| 24–26 | Model AI assistant: empty, thinking, answer | 46–47 | Project AI assistant: empty, answer |
| 27 | Project page after analysis (model panel) | 48–53 | 1024 px and 390 px: project, bid, model overview |
| 28–29 | Tender: not analysed, analysing | 54–58 | Empty project: tender, market, readiness, blocked run; project not found |

## 2. Current user journey (as experienced)

```
Sign in → Projects (create) → Project page = 4 upload cards
   ├─ "Financial model" panel → [Open workbench] → Model workbench (separate page, 6 tabs)
   │      Analyse workbook → Recalculate baseline → Identify model concepts → confirm 3 mappings
   │      → Overview / Inspector / Assumptions & mappings / Model health / Financial tools / AI assistant
   └─ "Tender, market and bid simulation" panel → [Open bid workbench] → Bid workbench (separate page, 4 tabs)
          Tender: Analyse → 6 decisions → requirements (40 rows with quotes) → structure checks → rules → compliance
          Market: Analyse → 6 proposed transformations → quality list → comparables → records
          Bid simulation: 15 settings → Run → recommendation + frontier + replay + levers + alternatives
          AI assistant
```

What a first-time bid manager experiences:
- There is **no single place that answers "where am I and what should I do next?"** The project page is a file manager.
- The process is spread over **two separate "workbenches"** linked only by breadcrumbs.
- The correct order (model → tender → market → bid) is implied, not shown.
- The most important result, the recommendation, sits at the end of the third tab of the second workbench, **below a 15-field policy form**.

## 3. Main usability problems

Severity is judged by impact on a bid manager and on the demonstration. **Genuine** means it affects understanding, trust or task completion. **Cosmetic** means preference only.

| # | Problem | Evidence | Type | Severity |
|---|---|---|---|---|
| U1 | **No project overview.** Business state (tender summary, model results, eligibility, competitiveness, open decisions, recommendation) is never shown in one place; the project page shows sha256 hashes and file versions instead | 09, 27 | Genuine | **High** |
| U2 | **Two workbenches.** The model and bid workbenches are separate pages with different headers and tabs; the order of work is not shown; "AI assistant" appears in both with different scopes | 14, 30, 42 | Genuine | **High** |
| U3 | **The recommendation is not the hero.** The outcome is a small pill ("No bid"), the conclusion is a dense paragraph, and the result sits below the settings form. Levers are shown with raw keys ("target equity irr", "returns", "market"). Risks and assumptions are long flat lists, and include raw tender decision codes (`requirement:min_award_mw = inclusive; …`) | 42, 43, 45 | Genuine | **High** |
| U4 | **Financial values are formatted for machines.** IRRs show as fractions (0.113447, 0.142107), assistant answers print 0.142107489734805, the inspector ignores the workbook's `0.00%` format, deltas look like "Δ -0.002614", and tax rate shows as "0.2517 Sec 115BAA". There is a risk of misreading | 14, 23, 16, 26 | Genuine | **High** |
| U5 | **AI answers render as raw Markdown** (literal `**`), with internal codes (`BID_RANGE`, `interest_rate`), 15-digit numbers, token and cost telemetry and raw tool JSON in the main view | 26, 47 | Genuine | **High** for the demo |
| U6 | **Technical vocabulary throughout:**<br>• engine and process terms: "semantic mapping", "verified against cache", "Re-analyse structure", the LibreOffice build hash, "dependency coverage";<br>• tender codes: `model_health.formula_pattern`, `threshold_inclusivity`, `round_half_up`, `earlier_last_bid_time → lower_first_round_tariff → lots`, `min_award_mw, partial_award_step_mw` in a badge;<br>• replay terms: `S_E`, `outside_range` in traces | 14, 19, 30, 32, 44 | Genuine | Medium |
| U7 | **Information overload on Tender and Market.** Tender is a single 5,800 px page (stats → decisions → 40 requirements with verbatim quotes → 14 structure checks → rules → compliance). Market is 4,300 px, with a 316-row records table inline. Nothing is collapsed by default | 30, 36 | Genuine | Medium |
| U8 | **Citation viewer far from the citation.** Clicking "p.21" opens the page text below the 40-row requirements table, so the user must scroll to find it | 31 | Genuine | Medium |
| U9 | **Duplicated content.** The project page repeats every health finding and offers a cell-address "Try a scenario" form that duplicates Financial tools | 27 | Genuine | Medium |
| U10 | **Cell addresses before meaning.** Tools ask for "Inputs!C12", "as stored", "Model view: original"; outputs are listed as "Project IRR Returns!C9" | 23 | Genuine | Medium |
| U11 | **Settings form for policy experts.** 15 fields shown at once: ties, counts as an allocation, refusable partial awards, market shift, model view and others. Most are expert defaults | 39–41 | Genuine | Medium |
| U12 | **Model health list is long and flat.** 7 near-identical "hidden sheet value differs" items are not grouped, and Impact/Suggested text repeats on every item | 19 | Genuine | Low–Medium |
| U13 | **Blocked and empty states.**<br>• The empty project shows the full settings form, and the blocked run appears twice (red error plus orange detail);<br>• readiness codes show as "tender missing", "model missing";<br>• the "0/3 inputs uploaded" counter ignores the 4th slot type | 54–57, 06 | Genuine | Low–Medium |
| U14 | **Loading states.** Short runs show only a disabled "Analysing…" button. The simulation shows "recalculating … (34 recalculations)" without progress | 11, 13, 29, 41 | Genuine | Low |
| U15 | **Horizontal overflow at 1440 px.** On the model overview the "Key assumptions" table is 71 px wider than the window (element-level measurement; status labels clipped). At 390 px all pages overflow (bid page 872 px) | 14, 51–53 | Genuine (bug) | **High** at 1440 px; Low on phones (desktop-first) |
| U16 | **Visual hierarchy.**<br>• Every block is the same white card with the same weight;<br>• badges are frequent and similar ("analyzed", "verified against cache", "uploaded", "open", "met", "missed");<br>• headings are small; there is no page-level summary band | all | Partly cosmetic | Medium |
| U17 | Sign-in, registration and project list are plain but clear | 01–06 | Cosmetic | Low |

**What works well and should stay:**
- the tender **decisions panel** (plain questions, clause evidence, explicit choices);
- citations with verbatim quotes and page text;
- **frontier charts** (allocation count and equity IRR against tariff, with walk-away, ceiling and target lines);
- the frontier table;
- replay with traces;
- "what would make the model competitive" levers based on recalculation;
- alternative capacities;
- the proposed-transformation cards in Market;
- the cell inspector;
- correct outcome classes;
- consistent "k of n comparable auctions" wording (never probabilities);
- disclosures of synthetic data and product mismatch.

## 4. Proposed navigation structure

**One project workspace** replaces the project page and the two workbenches. A persistent left rail (or top tabs) shows the steps in order, each with a status. The AI assistant becomes a **contextual side panel** available on every tab, not a separate destination.

```
┌ Percollate ─────────────────────────────────────────────── engine ✓  user ▾ ┐
│ ← Projects   200 MW C&I solar bid                                          │
├───────────────┬────────────────────────────────────────────────┬───────────┤
│ Overview      │                                                │ Assistant │
│ 1 Documents ✓ │   (tab content)                                │ (toggle)  │
│ 2 Tender   ●6 │                                                │           │
│ 3 Financial ✓ │                                                │           │
│ 4 Market   ●1 │                                                │           │
│ 5 Bid decision│                                                │           │
└───────────────┴────────────────────────────────────────────────┴───────────┘
●n = decisions waiting   ✓ = done   – = not started
```

| Area | Content (existing components moved, not rebuilt) |
|---|---|
| **Overview** (new, the landing page) | Readiness by step, key business facts, open decisions with links, recommendation summary (§6 wireframe) |
| **Documents** | The 4 upload slots, compact: name, size, date, replace. Hashes and versions go into a "file details" disclosure |
| **Tender** | Sub-sections: Summary (key requirements) · Decisions · All requirements (filterable) · Document checks · Eligibility check |
| **Financial model** | Sub-sections: Summary (key results and assumptions in business units) · Mappings · Model health · What-if (scenario, sensitivity, goal seek, corrections) · Spreadsheet inspector |
| **Market** | Sub-sections: Summary (comparables, clearing-tariff range) · Data decisions · Data quality · Records |
| **Bid decision** | Recommendation first, then evidence (frontier, replay), alternatives, then a collapsed "Decision settings" form |

Existing URLs keep working through redirects: `/workbooks/:sid?tab=…` maps to Financial model and `/bid?tab=…` maps to Tender, Market or Bid decision, so existing tests and deep links keep resolving. **No router migration** (React Router 6 stays).

## 5. Proposed visual design direction

Professional financial-analysis styling within the existing hand-written CSS. **No new UI framework or dependency.**

- **Typography and numbers**
  - One type scale: page title 24, section 18, body 14–15, small 12.
  - Tabular numerals for every figure; right-aligned numeric columns.
- **Units and formatting**
  - One formatter module used everywhere:
    - IRR and rates as `14.21%`;
    - percentage-point deltas as `−0.26 pp`;
    - tariffs as `2.61 INR/kWh` (2 decimals per the RfS, more only where meaningful);
    - money in Indian grouping with lakh/crore labels;
    - MW and DSCR as `1.31×`.
  - Raw cell values appear only in the inspector and "evidence" disclosures.
- **Colour**
  - Current navy primary on neutral greys.
  - Status colours reserved for meaning: green met/ready, amber needs a decision, red blocked/missed. Each always comes with an icon and label, never colour alone.
  - No gradients or decorative animation; one subtle progress indicator.
- **Hierarchy**
  - A summary band at the top of each area (3–5 key facts), then detail.
  - Long technical sections collapsed by default ("Show all 40 requirements", "Show 316 records").
  - Fewer badges: one status per item.
- **Evidence**
  - A consistent "evidence chip" (`p.52 cl 41.2`, `Inputs!C12`) that opens a **side drawer** next to the content (page text or cell detail), instead of an inline viewer far below.
- **Decisions**
  - One decision-card component, already present in Tender, reused for model mappings and market proposals; a shared "N decisions needed" counter.
- **AI assistant**
  - Rendered Markdown (headings, lists, bold), numbers formatted.
  - Execution trace, tokens and cost moved into a "How this answer was produced" disclosure.
  - Answers sit in the side panel next to the screen they discuss. No chat-bubble styling.
- **Responsiveness**
  - Desktop and laptop first (1280–1600).
  - Tables scroll inside their own container, never the page.
  - At ≤ 900 px the rail collapses to a menu and grids stack. Phones get a readable but not optimised layout.

## 6. Screen-by-screen improvement plan

### Overview (new)
All values come from existing endpoints, and anything not yet computed is labelled "not calculated yet", never invented:
- `GET /projects/{id}`;
- `/bid/readiness`;
- `/tender`;
- `/workbooks/{sid}` + `/semantic` + `/baseline/values`;
- `/market`;
- `/tender/compliance`;
- `/bid/settings`;
- `/bid/simulations/latest`.

```
┌ Bid decision ──────────────────────────────────────────────────────────────┐
│  NO BID at 14.00% target                         last run 22:45 · up to date│
│  Walk-away 2.61 INR/kWh is above the competitive ceiling 2.54 INR/kWh.      │
│  [See recommendation]  [Change target]                                      │
└────────────────────────────────────────────────────────────────────────────┘
┌ Tender ───────────────┐ ┌ Financial model ──────┐ ┌ Market ───────────────┐
│ 700 MW · bids 50–700  │ │ Equity IRR  14.21%    │ │ 13 comparable auctions│
│ in 10 MW steps        │ │ at 2.62 INR/kWh       │ │ Clearing 2.52–2.60    │
│ PPA 25 yrs · EMD 8 L/MW│ │ Required tariff for   │ │ synthetic data · no   │
│ Eligible at 200 MW:   │ │ 14%: 2.6039 (goal seek│ │ C&I auctions          │
│ 8 met · 5 unknown     │ │ / simulation)         │ │                       │
└───────────────────────┘ └───────────────────────┘ └───────────────────────┘
┌ Decisions needed (9) ──────────────────────────────────────────────────────┐
│ Tender 6 · Financial model 3 mappings · Market 1 unit conversion  → links  │
└────────────────────────────────────────────────────────────────────────────┘
```

### Documents
- Compact list; upload errors inline (keep the current clear messages).
- File hashes and versions in a disclosure.
- Remove the duplicated health list and the cell-address scenario form from this page (U9).

### Tender
- Summary card of ~10 key requirements in business language, with evidence chips.
- **Decisions first** (keep the current panel; replace leftover codes with plain labels).
- Requirements table: collapsed to "key requirements", with "show all 40" and a category filter (exists).
- Structure checks renamed to **"Document checks"**, grouped (*references to missing documents*, *possibly wrong clause references*) and collapsed.
- Rules shown in plain language (tie-break "earlier last bid, then lower first-round tariff, then lots"), with no codes in badges.
- Eligibility check: keep the table; add a one-line verdict ("8 met · 5 cannot be checked from these files").
- Citations open in the side drawer (U8).

### Financial model
- Summary: Key results (Equity IRR 14.21%, Project IRR 11.34%, Min DSCR 1.31×, Avg DSCR 1.72×) and key assumptions in units.
- "Verified: recalculated values match the file" as one quiet line; the engine build moves to details.
- Fix the 1440 px table overflow (U15).
- Mappings: keep the decision UI; add "why" text from evidence.
- Model health: lead with the one structural defect, then group repetitive items ("7 values in a hidden old sheet differ from the live inputs"), hide raw categories.
- What-if tools: choose inputs and outputs by **name** (cell shown small), values in display units (percent entered as %), results with formatted deltas. Goal seek: "Tariff for 14.00% equity IRR: **2.6039 INR/kWh**", with technical detail in a disclosure.
- Inspector: apply number formats; keep it as the expert view.

### Market
- Summary: comparable count, clearing-tariff range, by-year chart (exists), and synthetic and product-mismatch disclosures.
- Data decisions (cards exist) with a counter.
- Quality list grouped by impact ("affects comparables" vs "informational"), collapsed.
- Records table behind "Show records", with friendly column names.

### Bid decision (the key screen)
- **Outcome banner** with 4 visually distinct states: *Bid range* (green), *No bid* (red), *Insufficient evidence* (amber), *Blocked* (grey, with a "resolve" link list). It shows the one-sentence conclusion and the key figures: target IRR, walk-away tariff, required (break-even) tariff, competitive ceiling, evaluated range, and "k of n comparable auctions" with the threshold.
- **Why** section: "Binding constraints" and "What would need to change" in plain sentences, with the existing levers table (formatted).
- Evidence: frontier charts and table (keep); replay and trace in a drawer, with trace steps described in words.
- Full vs partial allocation: one short paragraph plus the partial-award rows highlighted in the frontier table.
- Alternatives: alternative capacities and earlier simulations (keep), formatted.
- Assumptions, risks and disclosure: grouped headings, decision labels instead of codes, collapsed after the first 3 items. The fixed wording "counts, not probabilities" is kept prominent.
- **Settings**:
  - **target IRR, capacity and tariff range stay visible**;
  - the other ~11 policy fields go into "Decision policy (advanced)", with defaults explained;
  - when nothing can run, only the readiness list shows.

### AI assistant (side panel)
- Rendered Markdown with formatted numbers.
- Suggested questions per area (exist).
- Trace, tokens and cost in a disclosure.
- The "sent to OpenAI" notice stays, smaller.
- No chat bubbles; answers keep the "grounded / unverified number" signal.

### Loading, empty, error and blocked
- One progress component (step name plus spinner; simulation with "n of m recalculations").
- Empty states that say what to upload next.
- A single blocked message, not two.
- Readiness items as sentences with links ("Upload the tender PDF → Documents").

## 7. Existing components to retain

| Component | Where | Reuse |
|---|---|---|
| `LineChart`, `DotStrip` (SVG; one axis per chart; hover; reference lines) | `features/bid/charts.tsx` | As is, for frontier and market charts; restyle tokens only |
| Tender decision cards (question, evidence, options, decided state) | `TenderTab.tsx` | Promote to a shared `DecisionCard` for tender, mappings and market proposals |
| Requirements table with quote and page links; page text viewer | `TenderTab.tsx` | Keep; viewer moves into a drawer |
| Concept rows with candidates, evidence and confirm | `AssumptionsTab.tsx` | Keep logic; restyle |
| Cell inspector grid, cell detail and dependency lists | `InspectorTab.tsx` | Keep as the expert view; add number formats |
| Scenario, sensitivity, goal seek and compare tools | `ToolsTab.tsx` | Keep API calls; replace inputs with named selects (existing `CellSelect`, `mappedOptions`) |
| Correction groups (propose → preview → approve) | `HealthTab.tsx` | Keep |
| Frontier table, replay, trace, levers, alternatives, earlier simulations | `BidTab.tsx` | Keep data; reorganise under the outcome banner |
| Market proposal cards, quality list, comparables, records with pagination | `MarketTab.tsx` | Keep; collapse and summarise |
| `useJob` / `waitForRun` (run polling, cancel), `ErrorBanner`, `Spinner`, `Pill`, `CellLink` | `common.tsx`, `ui.tsx`, `api/client.ts` | Keep; one shared progress component on top |
| API client and types | `api/client.ts`, `types/api.ts` | Unchanged (no backend change) |
| Upload slots (validation messages, versioning) | `ProjectDetailPage.tsx` | Keep logic; compact layout |
| CSS custom properties | `styles.css` | Extend into a token set (type scale, spacing, status colours) |

## 8. Submission-blocking UI issues

These would visibly undermine the demonstration and should be fixed first, whatever redesign scope is chosen:

1. **Horizontal overflow at 1440 px** on the model overview, the first screen after analysis (U15).
2. **AI answers shown as raw Markdown**, with internal codes, 15-digit numbers and telemetry (U5).
3. **IRRs and rates displayed as raw fractions** across the overview, tools and inspector; there is a real risk of a bid manager misreading 0.142 (U4).
4. **The recommendation outcome is not prominent**, and internal decision codes appear in its assumptions and levers (U3, partly U6).
5. **No project overview or step order.** A first-time user does not know where to start or that a second workbench exists (U1, U2).

No functional blocker was found. Every workflow in the brief completes in the browser with the supplied files, and every number shown matched the earlier verified results (break-even 2.6039 INR/kWh at 14%; No bid at 14%; bid range 2.49–2.54 at 12.5%; 7 of 13 at 2.54).

## 9. Recommended implementation order

Each step is shippable on its own, keeps the existing tests passing (selectors are updated where the structure changes) and adds browser checks for the new layout. No backend change.

1. **Foundations (½ day):**
   - formatter module (percent, pp, tariff, money in lakh/crore, multiples) applied everywhere;
   - CSS tokens (type scale, spacing, status colours);
   - fix the 1440 px overflow;
   - render AI answers as sanitised Markdown with formatted numbers;
   - collapse the trace and telemetry.

   This clears blockers 1–3.
2. **Bid decision screen (1 day):** outcome banner for the 4 states, "why" and "what would change" in plain language, settings split into essentials and advanced, decision codes replaced by labels, grouped risks and assumptions. Clears blocker 4.
3. **Project workspace and Overview (1–1½ days):** single project shell with step rail and statuses; Overview from existing endpoints; Documents section; redirects from old URLs; remove the duplicated content on the project page. Clears blocker 5.
4. **Tender and Market decluttering (1 day):** summaries first, decisions first, collapsed long lists, plain-language rules and checks, citation drawer.
5. **Financial model polish (1 day):** named inputs in the what-if tools, formatted results, grouped health findings, number formats in the inspector.
6. **Assistant as a side panel and states (½ day):** contextual panel on every section; unified progress, empty and blocked components.
7. **Verification (½ day):**
   - full browser regression with the supplied files;
   - screenshots before and after;
   - keyboard and contrast checks;
   - 1280 / 1440 / 1920 px widths, and 1024 px.

**Total estimate: about 5–6 working days.** If time is short, steps 1–3 deliver most of the demonstration value: blockers cleared, a strong recommendation screen and a coherent overview.

Out of scope for this milestone, as instructed: new backend features, manual auction column mapping, React Router 7, a new UI framework, Docker, and further stress or security cycles.
