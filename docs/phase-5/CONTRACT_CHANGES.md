# Contract changes: v1.3.0 → v1.4.0 (Phase 5)

`backend/app/contracts/models.py`. All changes are additive; every v1.0–v1.3 invariant still holds (`backend/tests/test_contracts_v1.py`).

| Change | Kind | Why | Test |
|---|---|---|---|
| `SourceReference.printed_page` | additive, optional | A tender citation carries both the physical PDF page and the page label printed on it (they differ by −1 in the supplied tender) | `test_phase5_supplied.py::test_tender_extraction_against_phase0_reference` |
| `TenderRequirement`: `validation` gains `quote_verified`; new optional fields `concept`, `name`, `interpretation_text`, `unit`, `currency`, `kind` (explicit, derived, suggested, missing, conflicting, unresolved_reference, user_confirmed), `extraction_method` (deterministic, llm, deterministic+llm, user), `confidence` (high, medium, low), `interpretation_status` (not_needed, required, suggested, confirmed), `source_sha256`, `evidence` | additive | The requirement record the brief (§7) asks for: verified quotation, normalised reading, provenance and uncertainty | `test_phase5_robustness.py` (extraction, amendment, AI merge) |
| New `ComplianceCheck` (status passed / failed / unknown / not_applicable / blocked; expected, actual, comparison, explanation, affects, references, actual_source) | new | One deterministic compliance result per check; missing information is `unknown`, never `passed` | `test_phase5_supplied.py`, browser step 10 |
| New `AuctionRuleConfig` (capacity, eligible-capacity factor, bid limits and step, ceiling, tariff precision and mode, price band and its rounding, minimum award and its inclusivity, partial-award step and acceptance, highest-bidder elimination and its exceptions, tie-break order, `sources`, `unresolved`, `missing`) | new | Deterministic auction rules built only from verified requirements plus the user's recorded decisions | `test_phase5_engine.py` |
| `Recommendation.evidence` (dict) | additive | Structured evidence behind every outcome (targets, calculated results, compliance, replay, interpretations, data quality, sensitivity, risks) | `test_phase5_engine.py::test_recommendation_outcomes` |
| `CONTRACT_VERSION = '1.4.0'` | version | Minor bump | `test_contracts_v1.py` |

**Used unchanged:** `Interpretation` (decision options), `ReplayDisclosure` (fields mirrored in the simulation disclosure), `Recommendation` outcomes `BID_RANGE | NO_BID | INSUFFICIENT_EVIDENCE | BLOCKED`.

## Not contract changes (storage and API additions)

**Knowledge-base JSON** in the `projects` table (still exactly three tables: users, projects, runs; Alembic head `0001_initial`):
- `tenders[<tender source id>]`: requirements, structural findings, interpretations, user decisions (bound to a document-version fingerprint), rules, AI-extraction metadata.
- `markets[<dataset source id>]`: table mapping, proposals, quality findings, user decisions on proposals.
- `bid`: settings, bidder profile, comparable filter, simulation history, latest run id.
- Large artefacts on disk in the source's analysis directory: `tender_doc.json`, `amendment_<id>.json`, `market_dataset.json`.

**Upload category:** `tender_amendment` (PDF). Additive: several can be active; any tender upload makes the tender analysis stale.

**Run types:** `tender_analysis`, `market_analysis`, `bid_simulation` (with knowledge-base hooks). `bid_simulation`, `tender_analysis` and `market_analysis` can be cancelled; long runs are bounded by `PERCOLLATE_LONG_RUN_TIMEOUT_SECONDS` (600). `GET /runs/{id}` returns `progress` while a run is executing.

**API** (all ownership-scoped):
- `/api/projects/{id}/tender`: `POST analysis`, `GET`, `GET pages/{n}`, `GET search`, `POST decisions`, `DELETE decisions/{id}`, `GET compliance`.
- `/api/projects/{id}/market`: `POST analysis`, `GET`, `POST decisions`, `PUT comparables`, `GET records` (paginated, original → normalised), `GET auctions/{id}`.
- `/api/projects/{id}/bid`: `GET/PUT settings`, `PUT profile`, `GET readiness`, `POST simulations`, `GET simulations/latest`, `POST auction-check`.
- `POST /api/projects/{id}/agent`: project-level assistant pinning the active tender, dataset and (if analysed) workbook versions.
