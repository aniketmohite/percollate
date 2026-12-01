# Documentation index

Start with the [repository README](../README.md). It covers what the application does, how to install and run it, the reviewer walkthrough, the architecture, test results, limitations and cost.

Everything below is supporting material. None of it is required reading.

## Submission documents

| Document | Purpose |
|---|---|
| [PRODUCT_VISION.md](PRODUCT_VISION.md) | One page on how this becomes a product renewable developers would pay for |
| [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) | Each assignment requirement mapped to the implementation, demo steps, evidence and limits |
| [FINAL_SUBMISSION_REPORT.md](FINAL_SUBMISSION_REPORT.md) | Submission status, verified results, limitations and the proposed repository contents |

## Design references

| Document | Purpose |
|---|---|
| [phase-1/ARCHITECTURE.md](phase-1/ARCHITECTURE.md) | Architecture (modular monolith, process model, storage) |
| [phase-0/DECISIONS.md](phase-0/DECISIONS.md) | Decision log (D1–D85) with status and source |
| [phase-1/CALC_ENGINE_DECISION.md](phase-1/CALC_ENGINE_DECISION.md), [CALC_ENGINE_COMPARISON.md](phase-1/CALC_ENGINE_COMPARISON.md) | Why LibreOffice; the supported workbook scope; measured comparison with Python formula libraries |
| [phase-1/DATA_CONTRACTS.md](phase-1/DATA_CONTRACTS.md), [FAILURE_AND_CAPABILITY_CONTRACTS.md](phase-1/FAILURE_AND_CAPABILITY_CONTRACTS.md) | API and data contracts, error codes. Later additive changes are in each phase's `CONTRACT_CHANGES.md` |
| [phase-0/DOMAIN_ANALYSIS.md](phase-0/DOMAIN_ANALYSIS.md) | The bidding domain: SECI tenders, e-reverse auctions, bid economics |

## Phase reports (chronological)

| Phase | Report | Scope |
|---|---|---|
| 0 | [PHASE_0_REPORT.md](phase-0/PHASE_0_REPORT.md) | Discovery: analysis of the supplied tender, model and auction data; requirements; feasibility |
| 1 | [PHASE_1_REPORT.md](phase-1/PHASE_1_REPORT.md) | Architecture and calculation-engine selection |
| 2 | [PHASE_2_REPORT.md](phase-2/PHASE_2_REPORT.md) | Foundation: accounts, projects, uploads, background runs |
| 3 | [PHASE_3_REPORT.md](phase-3/PHASE_3_REPORT.md) | Workbook intelligence: structure, dependency graph, health, recalculation, scenarios |
| 4 | [PHASE_4_REPORT.md](phase-4/PHASE_4_REPORT.md) | Semantic understanding, corrections, goal seek, AI assistant and providers |
| 5 | [PHASE_5_REPORT.md](phase-5/PHASE_5_REPORT.md) | Tender, market, auction replay, bid simulation and recommendation |
| 6A | [PHASE_6A_REPORT.md](phase-6/PHASE_6A_REPORT.md) | Generalisation on unfamiliar and public inputs |
| 6B | [PHASE_6B_REPORT.md](phase-6/PHASE_6B_REPORT.md) | Stress, security and operational reliability; native installation |
| 6C | [PHASE_6C_AUDIT.md](phase-6/PHASE_6C_AUDIT.md), [PHASE_6C_REPORT.md](phase-6/PHASE_6C_REPORT.md) | UI audit and the unified project workspace |

The JSON files beside the reports are their raw measurements: test results, live-AI runs, spend ledgers and dependency audits. The screenshots in `phase-4/screenshots/` come from the automated browser tests on synthetic fixtures. Screenshots of the supplied assessment files are kept locally and are not part of the repository.
