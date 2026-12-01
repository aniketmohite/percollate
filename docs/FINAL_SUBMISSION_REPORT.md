# Final submission report

Date: 2026-12-01. This milestone (documentation and submission readiness) introduced **no new application features**, no backend or architecture change, no UI redesign and no dependency change. **Nothing has been committed, pushed or deployed.**

## 1. Assessment deliverables

| Deliverable (from the assignment) | Status | Where |
|---|---|---|
| Excel ingestion: robust, template-free, works on an unseen workbook | Complete | [Traceability §1](REQUIREMENTS_TRACEABILITY.md#1-excel-ingestion) |
| Excel agent: model understanding, knowledge base, scenarios, breakeven, explanations; correct numbers | Complete | [Traceability §2](REQUIREMENTS_TRACEABILITY.md#2-the-excel-agent) |
| Tender context and bid simulation: RfS extraction, market history, auction simulation, bid range, win-versus-return trade-off | Complete. The "chance of winning" is presented as a historical allocation frequency, not a probability | [Traceability §3](REQUIREMENTS_TRACEABILITY.md#3-tender-context-and-bid-simulation) |
| UI for a non-technical bid manager | Complete | [Traceability §4](REQUIREMENTS_TRACEABILITY.md#4-the-ui) |
| LLM: any provider; state the running cost | Complete. Provider-independent; costs measured with OpenAI `gpt-5.4-mini` | [README: AI usage and cost](../README.md#ai-usage-and-cost) |
| Git repo with setup instructions | Ready for private submission (not yet committed) | [README: Installation](../README.md#installation), `setup.sh` |
| README: what was built and why, what was left out, where it breaks | Complete | [README](../README.md) |
| One page on how this becomes a product | Complete | [PRODUCT_VISION.md](PRODUCT_VISION.md) |

## 2. Final application capabilities

**Project workspace.** Sections: Overview, Documents, Tender, Financial model, Market, Bid decision, plus an AI side panel. It supports:
- multiple users with isolated projects;
- local persistence: SQLite with three tables, and a private data directory with immutable originals.

**Financial model**
- Template-free workbook ingestion and a dependency graph.
- A knowledge base of about 28 concepts, with evidence and user confirmation.
- Model health and a methodology review.
- LibreOffice baseline recalculation.
- Scenarios, sensitivity batches and adaptive goal seek.
- Grouped, human-approved corrections with an original-versus-corrected comparison.

**Tender**
- PDF analysis with optional OCR.
- 35 requirement concepts with page-verified quotations.
- Conflicts and missing information surfaced.
- User-recorded interpretations.
- Deterministic compliance checks.

**Market**
- Template-free auction-history ingestion and a data-quality report.
- Normalisations applied only with the user's approval.
- Comparable selection.

**Bid decision**
- Deterministic auction replay with traces.
- A recalculated bid frontier.
- A continuous break-even, levers and alternative capacities.
- A recommendation of Bid range, No bid, Insufficient evidence or Blocked, with evidence and assumptions.

**AI (optional)**
- One controlled agent with typed tools, budgets, a grounding check and a trace. It cannot approve, decide or change data.
- Provider-independent configuration.

## 3. Documentation created or updated in this milestone

| File | Change |
|---|---|
| `README.md` | Rewritten for a first-time engineering reviewer: product overview, capabilities, stack, prerequisites, installation, AI configuration, reviewer walkthrough, expected results, architecture diagram, testing, limitations, what was left out, AI usage and cost |
| `docs/PRODUCT_VISION.md` | New: the one-page product vision; commercial statements labelled as hypotheses |
| `docs/REQUIREMENTS_TRACEABILITY.md` | New: each assignment requirement mapped to the implementation, demonstration, evidence and limits |
| `docs/README.md` | New: an index of the supporting documents and phase reports |
| `docs/FINAL_SUBMISSION_REPORT.md` | New: this report |
| `docs/phase-0/DECISIONS.md` | D77–D84 marked approved (Phase 6C brief); D85 (one project workspace) added |
| `.gitignore` | Excludes a private-notes folder, plus six spike fixtures that are copies or byte-level variants of the supplied workbook |
| `docs/phase-6/crest_*.json` (2 files) | The local absolute path of the repository replaced by `<repo>` (privacy); measurements unchanged |

## 4. Setup commands (verified procedure)

```bash
git clone <repository-url> percollate && cd percollate
./setup.sh                                                        # .env from .env.example, locked deps, migrations
cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000   # terminal 1
cd frontend && npm run dev                                        # terminal 2
# open http://localhost:5173 and create an account (password: at least 10 characters)
```

**Prerequisites**
- uv and Node.js 20+.
- LibreOffice, for calculations.
- Tesseract (optional), for scanned pages only.

**Tested platform:** macOS 26.6 on arm64. Linux is expected to work but has not been verified. The clean-copy setup was verified in Phase 6B, using existing package caches. `setup.sh` has not changed since, so the check was not repeated.

## 5. Latest verified test results

These figures were not re-run for this milestone, because no code changed.

| Check | Result |
|---|---|
| Backend suite (Phase 6B, final backend code) | 405 passed, 27 skipped (not run: live-AI or environment-dependent), 0 failed |
| Browser suite (Phase 6C, final code) | 26 passed, 5 skipped (opt-in live-AI tests, not run), 0 failed |
| Walkthrough with the supplied files (Phase 6C) | 82 of 82 checks passed |
| Concurrency (Phase 6B) | 8 concurrent users; outputs equal an independent oracle and a serial run; no isolation failures |
| Installation (Phase 6B) | Clean-copy native setup verified (existing package caches) |

**Supplied-file results** (verified in the browser against the API):
- the model returns equity IRR 14.21%;
- the goal seek finds 2.6039 INR/kWh for a 14% equity IRR;
- at a 14% target the recommendation is **No bid** (walk-away 2.61, competitive ceiling 2.54, 7 of 13);
- at 12.5% it is **Bid range 2.49–2.54 INR/kWh**.

## 6. Known limitations

The full list is in [README: Limitations](../README.md#limitations-where-it-breaks). In summary:
- **Calculation:**
  - unsupported Excel features (data tables, VBA, Power Query, `.xls`) are detected and blocked;
  - external workbook links are not computable;
  - models that rely on Excel iteration are labelled, and may differ from Excel or fail.
- **Tender:** OCR values need confirmation, and material interpretations need the user's decision.
- **Market:** the supplied auction history is synthetic and unrepresentative (no C&I auctions), and historical replay is not a probability model.
- **AI:** live answer quality was verified on OpenAI only, and answers can contain unsupported suggestions in prose.
- **Operations:**
  - resource and concurrency limits are configurable, not OS-enforced;
  - one backend process per data directory;
  - two React Router advisories remain, assessed not applicable;
  - phone widths are not verified.

## 7. API expenditure

- **Recorded application API spend: US$2.253** across 472 ledger entries (all OpenAI `gpt-5.4-mini`), within an approved $5 testing budget. No further live calls were made in this milestone.
- **Running cost:** about $0.002–0.015 per assistant question, about $0.022 per tender AI pass, about $0.008 per model-concept review. Everything else uses no AI.
- **Coding agents and LLMs used during development** are disclosed in the README. Their costs were not separately measured and are not included in the figure above.

## 8. Proposed repository contents

**Proposed tracked files:** 421 files, about 9.4 MB. All are source or documentation; no secrets, databases, uploads or supplied documents.

| Area | Files | Contents |
|---|---|---|
| `backend/app`, `backend/migrations`, config | 110 | FastAPI application, Alembic migration, `pyproject.toml`, `uv.lock`, `alembic.ini`, one benchmark script |
| `backend/tests` | 79 | pytest suites, fixture generators, oracle reference models (synthetic data only) |
| `frontend` | 40 | React + TypeScript source, Playwright specs, `package.json`, `package-lock.json`, configuration |
| `docs` | 133 | Product vision, traceability, this report, index, decision log, architecture, contracts, phase reports, raw test evidence (JSON), browser-test screenshots of synthetic fixtures |
| `spikes` | 55 | Phase 0–1 investigation code, the calculation-engine comparison harness, generated synthetic workbooks and their results |
| Root | 4 | `README.md`, `setup.sh`, `.env.example` (placeholders only), `.gitignore` |

**Excluded** by ignore rules, verified by filename and configuration only (no secret values inspected):

| Excluded | Reason |
|---|---|
| `.env` and `.env.*` (except `.env.example`), `*.pem`, `*.key` | Secrets |
| `data/`, `*.sqlite*`, `*.db` | Local database, uploads, session secret |
| `assessment-files/` | Supplied assessment documents (redistribution not authorised) |
| Six spike fixtures derived from `bid_model.xlsx` (`W0_sample`, `W5_sample_renamed_reordered`, `W6_cache_*`) | Copies or byte-level variants of a supplied document; regenerated by `spikes/phase-1/fixtures/generate.py` when the supplied files are present |
| `tmp/` | Local screenshots of assessment content, the spend ledger, temporary artefacts |
| `private/` | The candidate's private notes |
| `frontend/e2e/.run/`, `frontend/test-results/`, `frontend/playwright-report/` | Browser-test run data and screenshots, including supplied-file runs |
| `backend/.venv/`, `frontend/node_modules/`, `frontend/dist/`, `__pycache__/`, `.pytest_cache/`, `*.tsbuildinfo`, `spikes/**/out/` | Environments, build output and caches |

**Checks performed**
- No proposed file is byte-identical to a supplied document; this was checked by SHA-256 after the exclusions above.
- The only credential-like strings found are synthetic test fixtures; their values were checked by shape with the values masked.
- No local home path or account email appears in any proposed file.

**Retained content that describes the supplied files.** The analyses and reports quote figures and clause wording from the supplied tender, model and auction data: `docs/phase-0/*_ANALYSIS.md`, the phase reports, `docs/phase-5/*.json` and test expectations. They are included because they document the assessment work. The tender is a public SECI document.

## 9. Unresolved submission blockers

None.

## 10. Recommendation

**Ready for private GitHub submission**, subject to the owner's review of this report, the README, the product vision and the proposed repository contents.

Once approved, the next step is to commit, add the private remote and push.
