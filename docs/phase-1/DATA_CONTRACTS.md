# Data Contracts v1.0

**Source of truth:** `spikes/phase-1/contracts/models.py` (Pydantic v2). It moves unchanged to `backend/app/contracts/` in Phase 2.
**JSON Schema export:** `spikes/phase-1/contracts/schema_v1.json`.
**Self-test:** `contracts/test_contracts.py`, 16/16 invariant checks passing.

## Principles

- **Independent of any sample.** No sheet names, addresses, labels or values appear anywhere. Concepts are open: `concept=None` means unknown, and `custom:<label>` is allowed.
- **Provenance everywhere.** Every extracted value carries a `SourceReference`: cell or range, PDF page and clause, table row, or `derived` with parents.
- **Explicit missingness.** `Normalized.missing=True` plus `missing_reason`, and a missing value may not carry a value. Nothing defaults to 0.
- **Normalisation is auditable.** `Normalized` stores the original value and unit, the normalised value and unit, the `transformation`, the `status` (`applied | proposed | rejected | not_needed`) and the `confidence`. Only `applied` values feed calculations; `proposed` values wait for user confirmation.
- **Versioned.** `CONTRACT_VERSION = 1.0.0`; top-level documents carry `schema_version: "1.0"`. A breaking change bumps the major version, with an Alembic data migration for stored JSON.
- **Strict.** `extra='forbid'` on every model, so unknown fields are rejected.

## Entities

| Entity | Purpose | Key invariants (enforced by the model) |
|---|---|---|
| `SourceDocument` | An uploaded file: id, project, filename, detected format, sha256, size, opaque `storage_ref`, status, capability level, issues | sha256 format; `storage_ref` is server-generated, never a client path |
| `SourceReference` | Provenance pointer | `ref_type` enum; page ≥ 1; excerpt ≤ 600 chars; `derived_from` chain |
| `WorkbookStructure` | Summary of sheets (visibility, counts, merges), named ranges (scope, used, broken), tables, functions used, edge count, cache presence, unsupported features with affected outputs, per-operation capability | Summary only: the full cell graph lives in derived storage (`graph_ref`) and is paged on request, not sent wholesale |
| `FinancialAssumption` | An input cell with semantic mapping | Stable id; open concept; `Normalized` value; `editable` = constant feeding formulas; mapping status (`unmapped → suggested → confirmed/rejected`) with confidence |
| `FinancialMetric` | An output | `concept='irr'` is **rejected**: it must be `equity_irr` or `project_irr` (or custom); records engine and verification status |
| `TenderRequirement` | A tender fact or rule | Category enum; clause text; conditions and exceptions; citations; `validation` (`regex_verified`, `llm_only`, `user_confirmed`, `unverified`); `conflict='conflicting'` requires ≥ 2 interpretations; `blocks_replay` stays true until a user has *chosen* one (a `suggested` interpretation never unblocks) |
| `AuctionRecord` | A normalised bid row | Every field is `Normalized` (tariff, capacity, allocation, date, name); outcome enum including `unknown` |
| `ValidationIssue` | Health, data-quality, file or rule issue | `issue_class`: `confirmed_defect` or `suspected_issue`; evidence; deterministic impact; `blocks` lists the operations it blocks |
| `CorrectionPatch` | A proposed fix to the model | `applied=True` only when `status='approved'`; full audit (created, decided, reverted); impact snapshot |
| `SimulationRequest` | Run inputs | View (`original` or `corrected`); approved patch ids; overrides; tariff grid (1–200 points); target IRR; DSCR covenant; user competitiveness threshold; chosen tender interpretations |
| `SimulationResult` | Run outputs | `succeeded`/`partial` with points **requires** a `ReplayDisclosure`; `blocked` **requires** `blocking_issues`; carries engine, verification and duration |
| `ReplayDisclosure` | Mandatory caveats (N5) | Fixed statement template "Received an allocation in {k} of {n} comparable historical auctions under the stated replay assumptions."; synthetic flag; n; criteria; rule differences; C&I presence; competitor, tie, partial and timing assumptions; interpretations used |
| `Recommendation` | `BID_RANGE`, `NO_BID`, `INSUFFICIENT_EVIDENCE` or `BLOCKED` | Only `BID_RANGE` may carry a range, and it must; binding constraints; what-would-need-to-change |
| `AgentExecution` / `ToolCall` | Agent audit | ≤ 12 tool calls; validated arguments; result summaries; references; tokens and estimated cost; `ungrounded_numbers`; **no chain-of-thought field** |
| `ApiError` | Error envelope | `ErrorCode` enum plus a plain-language message plus a request id; no stack traces (extra fields forbidden) |

## Canonical concepts (starter list; extensible, never forced)

- **Inputs:** `capacity_ac_mw`, `capacity_dc_mwp`, `cuf`, `degradation`, `tariff`, `capex_total`, `capex_per_mw`, `opex_year1`, `opex_escalation`, `debt_share`, `interest_rate`, `debt_tenor`, `tax_rate`, `depreciation_life`, `ppa_term`, `cod_date`, `discount_rate`, `insurance`.
- **Outputs:** `equity_irr`, `project_irr`, `npv`, `min_dscr`, `avg_dscr`, `lcoe`, `revenue_year1`.

Anything else becomes `custom:<label>`, or `None` if it cannot be identified. Mapping a cell to a concept is a **suggestion** until it is confirmed or validated against graph facts (role, unit, plausibility range).

## Storage mapping (3 tables, D2)

| Table | Contract documents stored as JSON |
|---|---|
| `projects.files` | `SourceDocument[]` |
| `projects.knowledge` | `WorkbookStructure`, `FinancialAssumption[]`, `FinancialMetric[]`, `TenderRequirement[]` (with chosen interpretations), `ValidationIssue[]`, `CorrectionPatch[]`, auction normalisation summary |
| `runs.input` / `runs.output` | `SimulationRequest`/`SimulationResult`, `AgentExecution`, and correction-transition events |

Large artefacts (full dependency graph, normalised auction table, PDF page text) live in `data/projects/<id>/derived/` and are referenced by key.
