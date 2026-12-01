# Implementation Roadmap (Option B, re-baselined after Phase 1)

Supersedes earlier drafts. Option B is approved (D16), targeting the assessment's 4–6 h guidance as closely as possible.

## 1. Actual elapsed time so far

Agent working time, from file timestamps. Your review time between phases is excluded.

| Phase | Window (2026-11-29, IST) | Elapsed |
|---|---|---|
| Repo setup and Drive access | 21:49–21:58 | about 0:09 |
| Phase 0 investigation and docs | 21:58–22:14 | about 0:16 |
| Phase 0 review closure (spikes, decisions, N1–N7, Phase 1 plan) | about 22:16–22:36 | about 0:20 |
| Phase 1 (engine evaluation, contracts, architecture) | 22:41–23:08 | about 0:27 |
| Phase 2 (foundation, auth, isolation, uploads, runs, frontend shell) | 23:44–00:01 | about 0:17 |
| Phase 3 (workbook ingestion, graph, health scanner, LibreOffice adapter, scenarios, goal seek, corrections, API, UI section) | 00:05–00:29 | about 0:24 |
| Phase 4 (semantic mapping, notes and methodology review, agent and tools, grouped corrections, adaptive goal seek, workbench UI, Playwright e2e, tests, report) | 2026-11-30 00:46–02:06 | about 1:20 |
| Phase 4 extension (provider-agnostic LLM layer, AI Settings, credential security, SSRF guard, adapter contract tests, e2e) | 2026-11-30 02:12–03:02 | about 0:50 |
| Phase 4 verification (server-side-only config, standard variables, OpenAI live verification, fixes, regression, docs) | 2026-11-30 (paced by key setup; agent time not separately measured) | – |
| Phase 5 (tender ingestion and extraction, market ingestion and quality, auction engine and replay, bid frontier and recommendation, agent tools, three workbench tabs, tests, live verification, docs) | 2026-11-30 (one working session; agent time not separately measured) | – |
| Phase 5 closure (Tesseract OCR, multi-column layout, contradiction review, decision-safety, policies, sensitivity, partial awards, regressions, docs) | 2026-11-30 (agent time not separately measured) | – |
| **Total to date** | | **about 4:03 + Phase 4 verification + Phase 5 sessions** |

Phase 4 had no time limit (brief: prioritise correctness and verification; record effort only). It was planned as a thin 0:35 phase; the brief widened it to the full semantic workbench.

Installation waits (LibreOffice 94 s, Python deps 287 s) are included.

## 2. Remaining estimate (Option B)

| Phase | Content (Option B) | Est. | Acceptance criteria (automated unless marked) |
|---|---|---|---|
| **2. Foundation + auth** ✅ done (0:17 actual) | FastAPI skeleton; contracts v1 promoted unchanged; SQLAlchemy plus Alembic (3 tables); auth (scrypt, HMAC cookie, `current_user`); project CRUD; upload validation and immutable storage plus L0 checks for all 3 input types; async run lifecycle on a process pool; Vite/React/TS shell with login and project list | 0:45 | Fresh `alembic upgrade head`; cross-user 404 on every route; tampered and expired token → 401; adversarial uploads (W12, W13, empty PDF, headerless CSV) → L0 with messages, no 500; original hashes unchanged |
| **3. Workbook core** ✅ done (0:24 actual) | Parser → graph → roles, labels and units; structural guards (macro, external, circular, unsupported); LibreOffice adapter (canary, batch, timeouts, per-run profile); trust check; scenario, sweep, batched goal seek, sensitivity; health scanner (N1); single-cell correction overlay plus comparison (N3) | 1:20 | Phase 1 corpus re-run through the **production** adapter: W0, W1 variants and W6 match references; W7–W10 flagged with the right error codes; canary catches a mis-configured profile; seeded-defect recall ≥ 90% with 0 false confirmed findings on clean W1; revert = bit-equal; CI grep finds no sample identifiers |
| **4. Mapping + agent** ✅ done (about 1:20 actual, scope widened by the Phase 4 brief) | LLM adapter (env model, retries, cost); concept-mapping suggestions with validation and confirmation; agent loop with ≤ 8 read-only tools, budgets, grounding check; minimal panel (answer plus tool trace) | 0:35 | Mocked-LLM tests (invalid JSON, timeout, bad cell refs, injection text); ungrounded-number detection; one recorded live run with cost |
| **5. Tender + auction + recommendation** ✅ done (awaiting approval) | PDF pages → LLM extraction of **P0 fields only** plus regex re-verification; typed rule set with conflict and interpretation flow (suggested, never applied); auction mapping plus data-quality scanner with provenance (N2); replay; outcomes incl. NO_BID (N4); disclosure (N5) | 1:15 | Tender P0 fields ≥ 90% against the TENDER_ANALYSIS answer key with correct pages; unresolved conflict → BLOCKED; auction mutation fixtures fully reported, nothing proposed is auto-applied; replay reproduces the Phase 0 table under the same interpretations; decision-table tests for all 4 outcomes |
| **6A. Held-out and unfamiliar inputs** ✅ done (approved 2026-12-01) | Unseal H1/H2 and evaluate; public and generated unfamiliar workbooks, tenders and auction data; reserved validation sets; generic fixes | – | PHASE_6A_REPORT |
| **6B. Stress testing, security and operational reliability** (2026-12-01, awaiting approval) | Route-level authorisation matrix, adversarial files, resource limits measured, multi-user load, soak, fault injection (crash, restart, engine crash/hang, database lock, disk full, provider faults), secrets and permissions, dependency audit, clean-copy native setup check. **No Docker (D76)** | – | PHASE_6B_REPORT |
| **6C. UI** (not started) | Workbench usability items recorded in 6A/6B (L8 etc.) | – | Approval required before starting |
| **Submission** (not started) | README (built and why, left out, where it breaks, product page, measured LLM cost); native setup instructions incl. the LibreOffice prerequisite (Docker removed, D76) | – | Clean-copy setup from the README works; walkthrough (manual) |
| **Remaining** | | **4:55** | |
| **Projected total** | | **about 6:07** | Slightly above 6 h. Cut order below |

**If time runs short, cut in this order:**
1. Sensitivity chart (keep the table).
2. LLM column mapping for auctions (synonyms plus a confirm dropdown).
3. Agent tool count 8 → 5.
4. Correction preview UI (keep the API plus a comparison table).

**Never cut:** the trust check and withheld numbers, independent-reference tests, held-out evaluation, citations, interpretation gating, no-bid, data provenance, auth and ownership, original immutability.

## 3. Priorities (unchanged in substance)

- **P0:** REQUIREMENTS §2 (T1–T21, with T5 superseded) plus N1–N7, at Option B depth.
- **P1:** explain-this-number path view; corrected-copy export; bidder-merge UI; market-shift adjustment; stress tests; second-tender smoke test.
- **P2:** OCR; `.xls`/`.xlsb`; e-RA dynamics; delay and PBG stress; SECI result PDFs. (Docker was listed here until 2026-12-01; it is now removed from the roadmap, D76.)

## 4. Dependencies

Phase 2 → {3, 5a tender, 5b auction}. Phase 3 → {4, 5c replay and recommendation}. 6A–6C need 3–5; each Phase 6 step starts only after approval of the previous one. Tender and auction work (5a/5b) can proceed in parallel with Phase 3 once Phase 2 is done.
