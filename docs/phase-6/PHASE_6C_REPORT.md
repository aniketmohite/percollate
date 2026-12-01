# Phase 6C: UI/UX implementation and closure

Date: 2026-12-01. The approved focused UI pass from [PHASE_6C_AUDIT.md](PHASE_6C_AUDIT.md) is implemented and verified. Nothing has been committed, pushed or deployed. **The backend was not changed** (§8).

## 1. Summary

- **One workspace.** The two workbenches (model and bid) are merged into a single persistent project workspace.
  - A left navigation rail has six sections: **Overview, Documents, Tender, Financial model, Market, Bid decision**.
  - Each rail entry shows its readiness state and how many decisions are waiting.
  - It is a workspace, not a wizard: every section is always reachable.
- **Overview.** A new business overview is the first screen of a project.
- **Bid decision.** The decision now comes first: one of four outcomes, written in words, followed by the key figures.
- **Shared formatting.** A shared formatter displays values by their known meaning and unit, never by magnitude: 14.21%, −0.26 pp, 2.6039 INR/kWh, 1.31×, INR 8 lakh, 200 MW. The full-precision value stays on hover and in `data-value`.
- **AI assistant.**
  - Answers render as safe Markdown, with status words and internal codes translated.
  - Telemetry and the tool trace sit in an optional "How this answer was produced" section.
  - The assistant opens as a side panel in any section.
- **Five blockers resolved.** All five submission-blocking issues from the audit are resolved (§4).
- **Verification.**
  - Browser regression: 26 passed, 0 failed.
  - A walkthrough with the supplied files passed 82 of 82 automated checks. Each figure on screen was compared with the API response.
  - No horizontal overflow at 1280, 1440 or 1920 px.
- **AI cost.** This phase made one AI call (the model-concept review during the walkthrough), costing **$0.00796**. The budget ledger total is now $2.253 of $5.

## 2. What changed

The changes are frontend only: 6 new files, 16 edited files and 3 removed files under `frontend/src`, plus 3 updated e2e specs. No dependency was added or upgraded (React 18.3.1, React Router 6.30.6), and the existing CSS architecture is kept.

| Area | Change |
|---|---|
| Navigation | `features/project/ProjectWorkspace.tsx` (new) adds the rail, the project header, the workspace status (from existing endpoints only), the assistant side panel and the legacy redirects. The old pages (`ProjectDetailPage`, `BidWorkbenchPage`, `WorkbookPanel`) are removed; their content now lives in the sections. |
| Overview | `features/project/OverviewPage.tsx` (new) shows tender identity and capacity, bid size, PPA, EMD, tariff ceiling, eligibility counts, project capacity, model tariff, equity and project IRR, minimum DSCR, target IRR, comparables, clearing range, competitive ceiling, the latest recommendation with its key figures, the outstanding decisions with links, and document status. A value is shown as "unavailable" or "not set" when absent; nothing is filled in. |
| Documents | `features/project/DocumentsPage.tsx` (new) holds the existing upload slots, with version, format, SHA-256 and earlier versions moved into "File details". Rename and delete project also live here. |
| Formatting | `lib/format.ts` (new) has `pct`, `pp`, `tariff`, `multiple`, `mw`, `years`, `inr` (lakh/crore), `conceptValue` (keyed by the concept kinds of the backend semantic catalogue), `words` and the outcome names. `Val` in `features/workbench/common.tsx` formats a model cell by its identified concept and unit. |
| Bid decision | `features/bid/Outcome.tsx` (new) has the outcome banner and key figures, plus plain-language names for tender decisions and levers. `BidTab.tsx` is reordered: decision → key figures → why (targets, required tariff, tender constraints, what would need to change, risks) → assumptions and evidence → readiness → settings (essentials visible; "Advanced decision policy" collapsible, with its current values summarised in the heading) → frontier charts and table → replay and trace → levers → alternative capacities → earlier runs. |
| Tender | Key facts summary; a decision count; requirements grouped under category headings (quotations long enough to clutter the row are collapsed); structure checks collapsed; tie-break and rule codes in words; the page viewer is a side drawer that keeps its place on the page and closes with Escape. Citations and the confirm/reject controls are unchanged. |
| Market | Summary of comparables (n of the dataset), clearing range, decisions waiting, quality count and comparability note; the synthetic-data disclosure is prominent; the dataset breakdown and the auction-by-auction table are collapsed; raw records appear only on "Show records". Quality findings and proposals stay visible. |
| Financial model | The former model workbench, without its own page chrome. Sub-sections: Summary, Assumptions & mappings, Model health, Scenarios & goal seek, Spreadsheet inspector. Status pills are in words ("recalculation matches the file", "concepts identified"); the engine build is under "Calculation engine". Key results and assumptions are formatted by concept; worksheet roles are collapsed. Health findings show readable categories, and truncation is disclosed: per-kind caps and the case where the server holds more findings than are listed. Scenario, batch, goal-seek and compare results are unit-aware, with changes in pp or a signed unit. The inspector keeps raw cell contents, as a spreadsheet does, and adds a "Reads as" line. |
| AI assistant | `components/Markdown.tsx` (new) is a safe Markdown subset turned into React elements; no HTML is injected. Answer status is shown in words: Answer, Partial answer (with a note), Needs clarification, No answer. The ungrounded-numbers warning, errors and proposal notices are kept as they were. |
| Visual | Restrained palette from the existing tokens; tabular figures throughout; no gradients and no new animation (only the existing spinner, which honours reduced motion); focus rings on links, buttons, tabs and summaries; the layout collapses at ≤ 1180 px (assistant moves below) and ≤ 900 px (rail becomes a wrapped bar). |
| States | Empty, not analysed, outdated, blocked (readiness blockers with their codes translated), AI unavailable, upload error and not found all have a plain sentence and a next step. |

## 3. Navigation

| Section | URL | Rail state (from existing APIs) |
|---|---|---|
| Overview | `/projects/:id` | none (it summarises the others) |
| Documents | `/projects/:id/documents` | n of 3 required documents |
| Tender | `/projects/:id/tender` | no document / not analysed / outdated / *n* to decide / reviewed |
| Financial model | `/projects/:id/model[?tab=…&sid=…]` | no workbook / not analysed / outdated / *n* to confirm / ready |
| Market | `/projects/:id/market` | no dataset / not analysed / outdated / *n* to decide / reviewed |
| Bid decision | `/projects/:id/decision` | Bid range / No bid / Insufficient evidence / Blocked (marked if outdated) / ready to simulate / not ready |

- **Assistant.** `?assistant=1` opens the assistant beside any section. In the Financial model section it is the workbook-scoped assistant; elsewhere it is the project assistant.
- **Rail refresh.** The rail updates after every action. The tender count went 1 → 2 → 1 when a decision was undone and re-made, without navigating.
- **Old URLs still work.**
  - `/projects/:id/workbooks/:sid?tab=…` → `/projects/:id/model?sid=…&tab=…`; `tab=assistant` opens the side panel.
  - `/projects/:id/bid?tab=tender|market|bid|assistant` → `tender`, `market`, `decision` and `decision?assistant=1`.

## 4. The five submission-blocking issues

| # | Audit finding | Resolution | Evidence |
|---|---|---|---|
| 1 | Horizontal overflow at 1440 px on the model overview (scrollWidth 1511) | The value cells no longer force a single line. `grid2` uses `minmax(min(100%, 380px), 1fr)`. Workspace grid children use `min-width: 0`; this also fixed a second overflow found during this phase, the spreadsheet inspector at 1280 px. | Walkthrough probe: 11 screens × 3 widths, 0 overflows (scrollWidth 1440 = clientWidth 1440 on the model summary). |
| 2 | AI answers as raw Markdown, with internal codes, 15-digit numbers and telemetry | Safe Markdown rendering. Outcome codes, snake_case identifiers and long hex ids are shown in words or as a short reference. Numbers with 5 or more decimals are shortened to 4, with a dotted underline and the exact value on hover, so the change is visible, not silent. Provider, tokens, cost, duration and the tool trace move into a collapsible section. Partial, failed and blocked answers are labelled. The "numbers that could not be traced" warning is unchanged. | Saved live answers render as headings and lists (`aside.ws-assistant`). Hermetic test: unavailable state, no simulated answer. |
| 3 | IRRs and rates shown as raw fractions | `conceptValue`/`Val` format by concept kind and unit everywhere a model value is shown: overview, summary tables, tools, health previews, levers and the inspector's "Reads as" line. A cell whose value discovery had to normalise (e.g. 9.25 meaning 9.25%) keeps its stored convention in tool results, so a typed scenario value is never shown with a different meaning. | The overview shows 14.21%, 11.34% and 1.31×; the check "no raw fraction like 0.1421 on the overview" passed. The goal seek shows `2.6039 INR/kWh` with `data-value` 2.603871794585185. |
| 4 | Recommendation not prominent; internal codes in assumptions and levers | The outcome banner comes first, coloured by outcome and labelled in words, with a headline ("No bid at the 14.00% equity IRR target"; "Recommended bid range 2.49–2.54 INR/kWh"). Then come the key figures, which keep the continuous break-even ("Required tariff") apart from evaluated-grid results (walk-away, competitive ceiling, evaluated range); an explicit note says that "allocation in k of n" is a historical frequency, not a probability. Tender decisions, levers, blockers and policy are shown in words. | Checks passed at both targets: outcome, required tariff, walk-away, ceiling with k of n, target and range all equal the API; no probability wording; no raw outcome codes. |
| 5 | No overview or step order | Overview page; rail with readiness and decision counts; "Decisions and next steps" list with links; an empty project leads to "Continue the analysis". | Screenshots `01`, `26`, `31` (§6). |

## 5. Browser verification

**Static checks.** `npx tsc --noEmit`: clean. `npm run build`: succeeds (351 kB JS, 105 kB gzip).

**Hermetic regression.** `PERCOLLATE_E2E_API_PORT=8766 PERCOLLATE_E2E_WEB_PORT=5175 npx playwright test`, with a fresh backend, the real LibreOffice engine and no AI:

| Run | Result |
|---|---|
| 1 (after the restructure) | 15 passed, 2 failed, 9 not run (serial dependants), 5 skipped |
| 2 (after fixes) | **26 passed, 0 failed, 5 skipped** |
| Final (after the rail-refresh and sign fixes) | **26 passed, 0 failed, 5 skipped** (2.6 min) |

The 5 skipped tests are the opt-in live-AI browser tests (`PERCOLLATE_E2E_LIVE=1`); they were not run in this phase.

The two failures in run 1 were both caused by this phase's changes:
- **Market quality label.** The spec expected the lowercase "duplicate rows", but quality labels are now capitalised. The spec now matches case-insensitively; it checks the same content.
- **Tender decisions moving.** Decided items re-sorted under the cursor, so the spec's loop clicked the wrong item. This was a UX defect, not just a test issue: re-sorting on click was removed from the tender and market lists.

The specs were updated for the new navigation, not weakened:
- rail links replace "Open workbench" and the tab buttons;
- uploads happen in Documents;
- the advanced policy is opened before choosing the tie policy;
- records are opened with "Show records";
- the EMD is asserted in the new "INR 8 lakh per MW" form;
- compliance is asserted on the net-worth row itself ("cannot check");
- numeric oracles read the full-precision `data-value` instead of formatted text. The Phase 6A scenario oracle still holds at 1e-6.

The legacy workbook URL is still exercised: the workbench spec navigates through it.

**Walkthrough with the supplied files.** `frontend/e2e/.run/walkthrough6c.mjs` (local, git-ignored) drives the dev servers through the full journey:
- register and create the project; reject a non-workbook; upload the three files;
- analyse the model, recalculate, identify concepts;
- every model sub-section; a scenario; goal seek for 14%;
- tender analysis (AI second pass off), the citation drawer, five decisions, compliance at 200 MW;
- market analysis, accepting the paise conversion, records on request;
- simulation at 14%, then at 12.5% with 100 MW and 300 MW compared;
- the overview, the assistant panel, the legacy redirects, three widths, keyboard checks;
- an empty project's blocked states.

**82 of 82 checks passed; 0 failed steps; 0 page errors.** Figures on screen compared with the API:

| Figure | Screen | API / verified earlier |
|---|---|---|
| Equity IRR / project IRR / min DSCR | 14.21% / 11.34% / 1.31× | equal to the recalculated values |
| Goal seek: tariff for 14% equity IRR | 2.6039 INR/kWh (`data-value` 2.603871794585185) | 2.6039 |
| Compliance at 200 MW | 8 met, 0 failed, 5 cannot be checked | equal |
| Comparables / clearing range | 13 of 40 / 2.52–2.60 INR/kWh | equal |
| 14% target | No bid; required 2.6039; walk-away 2.61; ceiling 2.54 (7 of 13); frontier 2.54 → 7 of 13 | equal |
| 12.5% target | Bid range 2.49–2.54; required 2.4884; walk-away 2.49; ceiling 2.54 (7 of 13) | equal |

**Accessibility (lightweight).**
- Every visible control on all 11 screens has an accessible name at 1440 px.
- The rail is a labelled `nav` with `aria-current` on the active section.
- A citation opens from the keyboard (focus, Enter) and the drawer closes with Escape.
- Tabs keep `role="tab"`/`aria-selected`.
- The assistant panel is a labelled `aside`; the page drawer is a labelled dialog.
- Focus rings are visible.

**Widths.** 1280, 1440 and 1920 px across overview, documents, tender, the five model sub-sections, market, decision and decision with the assistant open: no horizontal overflow.

**Final regression run** (on the final code, after the walkthrough's fixes): 26 passed, 0 failed, 5 skipped (live AI, opt-in).

## 6. Before and after screenshots

All screenshots show supplied-file content, so they stay local and git-ignored:
- **before:** `tmp/phase6c/screenshots/` (58, from the audit);
- **after:** `tmp/phase6c/screenshots_after/` (37, from the walkthrough and the rail check).

| Screen | Before | After |
|---|---|---|
| First screen of a project | `07_project_empty` | `01_overview_empty_project`, `31_empty_overview_next_step` |
| Uploads | `09_project_three_uploads` | `04_documents_three_uploaded_with_file_details` |
| Model overview (overflow, raw fractions) | `14_workbench_overview_after_concepts` | `07_model_summary` |
| Model health | `19_health_findings` | `09_model_health` |
| Inspector | `16_inspector_equity_irr_cell` | `10_model_inspector_equity_irr_cell` |
| Scenario and goal seek | `23_tools_scenario_and_goal_seek_results` | `11_model_scenario_and_goal_seek` |
| Tender | `30_tender_analysed_requirements`, `31_tender_citation_page_viewer` | `13_tender_summary_and_decisions`, `14_tender_citation_page_drawer`, `15_tender_full_after_decisions` |
| Market | `36_market_quality_and_proposals`, `38_market_records_changed_only` | `16_market_summary_and_proposals`, `17_market_records_on_request` |
| Recommendation, 14% | `42_bid_recommendation_full`, `43_bid_recommendation_viewport` | `21_decision_no_bid_14pct_viewport`, `22_decision_no_bid_14pct_full` |
| Recommendation, 12.5% | `45_bid_recommendation_12_5_with_strategies` | `24_decision_bid_range_12_5_viewport`, `25_decision_bid_range_12_5_full` |
| Settings | `40_bid_settings_ready` | `19_decision_settings_advanced_open` |
| AI answer | `47_project_assistant_answer` | `27_overview_with_assistant_drawer`; the saved live answer was checked in the side panel (headings, lists, no raw Markdown) |
| Project overview after analysis | `27_project_with_model_panel` | `26_overview_complete`, `30_desktop_1920_overview` |
| Laptop | `48–50_*_laptop1024` | `28_laptop_1280_decision`, `29_laptop_1280_model` |
| Empty and blocked | `54–57` | `32–35` |

The hermetic e2e screenshots in `docs/phase-4/screenshots/` were regenerated by the regression run, as in earlier phases, and now show the Phase 6C interface. They use synthetic fixtures only.

## 7. Limitations

- **Values shown as written.** Where the semantic catalogue gives no unit meaning, the value is shown exactly as written, with its unit text, and is not reinterpreted. Example: insurance is "0.0025 % of capex p.a." as written in the workbook.
- **Normalised percentages.** Model cells whose percentage was stored as a whole number (e.g. 9.25 meaning 9.25%) keep their stored convention in tool results, so that typed scenario values keep one meaning. The Summary tab shows them normalised.
- **Markdown subset.** The renderer handles paragraphs, headings, lists, emphasis and inline code; an AI answer containing a table renders the table as text.
- **AI checked on saved answers only.** The live-AI browser tests were not re-run in this phase. Assistant rendering was checked on answers saved by the audit's live calls; the hermetic tests cover the unavailable state.
- **Rail freshness across tabs.** The rail refreshes after actions taken in this browser tab. A change made in another tab or session appears on the next navigation.
- **Widths checked.** Layouts below 900 px collapse to a single column, but only laptop and desktop widths (1280–1920 px) were verified in this phase, as requested.
- **Sticky rail in screenshots.** Full-page screenshots taken after scrolling show the sticky rail part-way down the page. This is an artefact of the capture, not of the layout.
- **Findings list cap.** Health findings are fetched up to the API's maximum of 500 per page. When the server holds more, the screen says so and does not page further.

## 8. Backend business logic unchanged

- No file under `backend/` was modified in this phase: no files are newer than the audit report. The database still has exactly three tables.
- The UI uses only existing endpoints. The one client change is a page-size parameter: the health findings request now asks for `limit=500`, the API's existing maximum, instead of 200.
- No calculation, simulation, recommendation, compliance or AI logic was changed. All figures in §5 equal the API values and the results verified in earlier phases.

## 9. Deferred

These were not in the approved focused pass and are left for later, if wanted:
- the remaining items of the audit's wider 5–6-day programme (audit §6 and §9) beyond this focused pass;
- live-AI browser tests;
- phone-width verification;
- a Markdown table renderer;
- cross-tab status sync.

Earlier deferrals are unchanged: O6 is deferred, and there is no React Router 7 migration and no Docker.
