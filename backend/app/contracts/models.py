"""Percollate internal data contracts, version 1.0 (Phase 1 deliverable).

Status: APPROVED v1.0 (Phase 1); v1.1.0 adds documented, tested changes (docs/phase-2/CONTRACT_CHANGES.md).
Rules embodied here:
  * Nothing references the sample workbook (no sheet names, addresses or values).
  * Missing values are explicit (Normalized.missing=True + reason); never silently 0.
  * Every extracted fact carries SourceReference provenance.
  * Unknown financial concepts are allowed (concept=None or a free-text 'custom:' concept).
  * No chain-of-thought is stored; agent records keep tool calls, validated args, results, and a short summary.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Generic, Literal, Optional, TypeVar, Union
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTRACT_VERSION = '1.5.0'
T = TypeVar('T')


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=False, use_enum_values=False)


# ============================================================ enums
class RunStatus(str, Enum):
    pending = 'pending'; running = 'running'; succeeded = 'succeeded'; partial = 'partial'
    blocked = 'blocked'; failed = 'failed'; cancelled = 'cancelled'


class CapabilityLevel(str, Enum):
    L0_rejected = 'L0_rejected'; L1_structural = 'L1_structural'; L2_semantic = 'L2_semantic'; L3_usable = 'L3_usable'
    unassessed = 'unassessed'            # v1.1: accepted at upload, structural analysis not yet run


class SourceKind(str, Enum):
    workbook = 'workbook'; tender_pdf = 'tender_pdf'; auction_data = 'auction_data'


class Severity(str, Enum):
    info = 'info'; low = 'low'; medium = 'medium'; high = 'high'; critical = 'critical'


class IssueClass(str, Enum):
    confirmed_defect = 'confirmed_defect'      # provable from structure / data
    suspected_issue = 'suspected_issue'        # needs human (business) review


class Verification(str, Enum):
    verified_against_cache = 'verified_against_cache'      # engine == cached value
    recalculated_cache_mismatch = 'recalculated_cache_mismatch'  # engine != cache; user acknowledgement required
    recalculated_no_cache = 'recalculated_no_cache'
    acknowledged_unverified = 'acknowledged_unverified'   # v1.1 (was 'user_acknowledged'): user accepted a cache mismatch; still NOT verified
    not_computable = 'not_computable'


def is_verified(v: 'Verification') -> bool:
    """Only an engine/cache agreement counts as verified. Acknowledgement never promotes a result."""
    return Verification(v) is Verification.verified_against_cache


class ErrorCode(str, Enum):
    # file / validation
    FILE_EMPTY = 'FILE_EMPTY'; FILE_TOO_LARGE = 'FILE_TOO_LARGE'; FILE_TYPE_MISMATCH = 'FILE_TYPE_MISMATCH'
    FILE_CORRUPT = 'FILE_CORRUPT'; FILE_ENCRYPTED = 'FILE_ENCRYPTED'; ZIP_BOMB_SUSPECTED = 'ZIP_BOMB_SUSPECTED'
    PDF_NO_TEXT_LAYER = 'PDF_NO_TEXT_LAYER'; LIMIT_EXCEEDED = 'LIMIT_EXCEEDED'
    # workbook / calculation
    MACROS_PRESENT = 'MACROS_PRESENT'; EXTERNAL_REFERENCE = 'EXTERNAL_REFERENCE'; CIRCULAR_REFERENCE = 'CIRCULAR_REFERENCE'
    UNSUPPORTED_FUNCTION = 'UNSUPPORTED_FUNCTION'; CALC_ERROR_VALUE = 'CALC_ERROR_VALUE'; CACHE_MISMATCH = 'CACHE_MISMATCH'
    ENGINE_TIMEOUT = 'ENGINE_TIMEOUT'; ENGINE_FAILURE = 'ENGINE_FAILURE'; INPUT_NOT_EDITABLE = 'INPUT_NOT_EDITABLE'
    GOAL_SEEK_NO_SOLUTION = 'GOAL_SEEK_NO_SOLUTION'
    # semantics / domain
    MAPPING_AMBIGUOUS = 'MAPPING_AMBIGUOUS'; MAPPING_MISSING = 'MAPPING_MISSING'; UNIT_AMBIGUOUS = 'UNIT_AMBIGUOUS'
    TENDER_RULE_CONFLICT = 'TENDER_RULE_CONFLICT'; TENDER_RULE_MISSING = 'TENDER_RULE_MISSING'
    INTERPRETATION_REQUIRED = 'INTERPRETATION_REQUIRED'; INSUFFICIENT_HISTORY = 'INSUFFICIENT_HISTORY'
    DATA_QUALITY_BLOCKING = 'DATA_QUALITY_BLOCKING'
    # platform
    LLM_UNAVAILABLE = 'LLM_UNAVAILABLE'; LLM_INVALID_OUTPUT = 'LLM_INVALID_OUTPUT'; LLM_BUDGET_EXCEEDED = 'LLM_BUDGET_EXCEEDED'
    AGENT_STEP_LIMIT = 'AGENT_STEP_LIMIT'; UNGROUNDED_NUMBER = 'UNGROUNDED_NUMBER'
    NOT_FOUND = 'NOT_FOUND'; UNAUTHENTICATED = 'UNAUTHENTICATED'; CONFLICT = 'CONFLICT'; INTERNAL = 'INTERNAL'
    # v1.1 additions
    INVALID_REQUEST = 'INVALID_REQUEST'; CSRF_REJECTED = 'CSRF_REJECTED'; RUN_INTERRUPTED = 'RUN_INTERRUPTED'
    RUN_TIMEOUT = 'RUN_TIMEOUT'; UNSUPPORTED_FORMAT = 'UNSUPPORTED_FORMAT'; ENGINE_UNAVAILABLE = 'ENGINE_UNAVAILABLE'
    # v1.2 additions
    LLM_RATE_LIMITED = 'LLM_RATE_LIMITED'
    # v1.3 additions (provider-agnostic LLM layer)
    LLM_MISSING_CREDENTIALS = 'LLM_MISSING_CREDENTIALS'; LLM_AUTH_FAILED = 'LLM_AUTH_FAILED'; LLM_MODEL_UNAVAILABLE = 'LLM_MODEL_UNAVAILABLE'
    LLM_UNSUPPORTED_CAPABILITY = 'LLM_UNSUPPORTED_CAPABILITY'; LLM_QUOTA_EXCEEDED = 'LLM_QUOTA_EXCEEDED'; LLM_PROVIDER_ERROR = 'LLM_PROVIDER_ERROR'
    LLM_CONNECTION_FAILED = 'LLM_CONNECTION_FAILED'; LLM_LOCAL_UNAVAILABLE = 'LLM_LOCAL_UNAVAILABLE'; LLM_TIMEOUT = 'LLM_TIMEOUT'
    LLM_CONTEXT_LIMIT = 'LLM_CONTEXT_LIMIT'; LLM_REQUEST_REJECTED = 'LLM_REQUEST_REJECTED'; LLM_ENDPOINT_BLOCKED = 'LLM_ENDPOINT_BLOCKED'
    LLM_CANCELLED = 'LLM_CANCELLED'
    # v1.5 additions (Phase 6B: storage failures are explained and retryable; sign-in throttling)
    STORAGE_UNAVAILABLE = 'STORAGE_UNAVAILABLE'; STORAGE_FULL = 'STORAGE_FULL'; RATE_LIMITED = 'RATE_LIMITED'


# ============================================================ provenance & values
class SourceReference(Contract):
    source_id: UUID
    ref_type: Literal['cell', 'range', 'sheet', 'defined_name', 'pdf_page', 'pdf_clause', 'table_row', 'table_cell', 'derived']
    sheet: Optional[str] = None
    cell: Optional[str] = None            # A1 notation, no sheet prefix
    range: Optional[str] = None
    page: Optional[int] = Field(None, ge=1)               # PHYSICAL page number (1-based) for PDFs
    printed_page: Optional[str] = None                    # v1.4: page label printed on the page, when identifiable
    clause: Optional[str] = None
    row_index: Optional[int] = None
    column: Optional[str] = None
    excerpt: Optional[str] = Field(None, max_length=600)   # original text/value as found
    derived_from: list['SourceReference'] = Field(default_factory=list)
    extractor: Optional[str] = None       # e.g. 'structural-parser@1', 'llm:tender-extract@1', 'regex-verify@1'


class Normalized(Contract, Generic[T]):
    """A value with full provenance of its normalisation. Missing stays missing."""
    original: Any = None
    original_unit: Optional[str] = None
    value: Optional[T] = None
    unit: Optional[str] = None
    transformation: Optional[str] = None      # e.g. 'paise->INR (/100)', 'excel-serial->date', 'percent-points->fraction (/100)'
    status: Literal['applied', 'proposed', 'rejected', 'not_needed'] = 'not_needed'
    confidence: float = Field(1.0, ge=0, le=1)
    missing: bool = False
    missing_reason: Optional[str] = None

    @model_validator(mode='after')
    def _missing_consistent(self):
        if self.missing and self.value is not None:
            raise ValueError('missing values must not carry a value')
        if self.status == 'proposed' and self.transformation is None:
            raise ValueError('a proposed normalisation must state its transformation')
        return self


class ValidationIssue(Contract):
    id: UUID
    severity: Severity
    category: str                            # e.g. 'model_health.pattern_break', 'data_quality.duplicate', 'file.encrypted'
    code: Optional[ErrorCode] = None
    issue_class: IssueClass
    description: str
    references: list[SourceReference] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)   # expected vs found, formulas, values
    impact: Optional[str] = None             # quantified only when computed deterministically
    suggested_resolution: Optional[str] = None
    blocks: list[str] = Field(default_factory=list)          # operations it blocks, e.g. ['scenario', 'replay']


# ============================================================ sources
class SourceDocument(Contract):
    schema_version: Literal['1.0'] = '1.0'
    id: UUID
    project_id: UUID
    kind: SourceKind
    original_filename: str = Field(max_length=255)
    detected_format: Literal['xlsx', 'xlsm', 'csv', 'pdf', 'unknown']
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    size_bytes: int = Field(ge=0)
    storage_ref: str                         # opaque server-side key; never a client-supplied path
    status: RunStatus
    capability: CapabilityLevel
    issues: list[ValidationIssue] = Field(default_factory=list)
    uploaded_at: datetime


# ============================================================ workbook
class SheetInfo(Contract):
    name: str
    index: int
    visibility: Literal['visible', 'hidden', 'veryHidden']
    used_range: Optional[str] = None
    populated_cells: int
    formula_cells: int
    merged_regions: list[str] = Field(default_factory=list)


class NamedRange(Contract):
    name: str
    scope_sheet: Optional[str] = None        # None = workbook scope
    refers_to: str
    used_by_formulas: bool
    broken: bool = False


class UnsupportedFeature(Contract):
    feature: Literal['function', 'external_reference', 'circular_reference', 'macro', 'data_table', 'dynamic_array', 'other']
    detail: str
    references: list[SourceReference] = Field(default_factory=list)
    affects_outputs: list[str] = Field(default_factory=list)   # 'Sheet!A1' keys of outputs on the affected path


class OperationCapability(Contract):
    operation: Literal['inspect', 'trace', 'health_scan', 'explain', 'scenario', 'goal_seek', 'sensitivity', 'replay', 'recommend']
    allowed: bool
    reason: Optional[str] = None
    scope: list[str] = Field(default_factory=list)    # outputs for which it is allowed (path-level capability)


class WorkbookStructure(Contract):
    """Summary-level structure. Full cell graphs stay server-side (derived storage) and are paged on request."""
    schema_version: Literal['1.0'] = '1.0'
    workbook_id: UUID
    source_id: UUID
    sheets: list[SheetInfo]
    named_ranges: list[NamedRange] = Field(default_factory=list)
    tables: list[str] = Field(default_factory=list)
    populated_cells: int
    formula_cells: int
    functions_used: dict[str, int] = Field(default_factory=dict)
    dependency_edges: int
    has_cached_values: bool
    unsupported: list[UnsupportedFeature] = Field(default_factory=list)
    capability: CapabilityLevel
    operations: list[OperationCapability] = Field(default_factory=list)
    graph_ref: str                           # storage key of the full dependency graph


# ============================================================ financial semantics
class FinancialAssumption(Contract):
    id: str                                  # stable: hash(source_id, sheet, cell)
    concept: Optional[str] = None            # canonical (e.g. 'tariff', 'capacity_ac_mw') or 'custom:<label>' or None if unknown
    label: str
    value: Normalized[Union[float, str, date, bool]]
    reference: SourceReference
    editable: bool                           # constant cell that feeds at least one formula
    dependents_count: int
    feeds_outputs: list[str] = Field(default_factory=list)
    mapping_status: Literal['unmapped', 'suggested', 'confirmed', 'rejected'] = 'unmapped'
    mapping_confidence: float = Field(0.0, ge=0, le=1)
    issues: list[UUID] = Field(default_factory=list)


class FinancialMetric(Contract):
    id: str
    concept: Optional[str] = None            # 'equity_irr' | 'project_irr' | 'min_dscr' | ... | 'custom:<label>' | None
    meaning: str
    value: Optional[Union[float, str]] = None
    unit: Optional[str] = None
    formula: Optional[str] = None
    reference: SourceReference
    engine: Optional[str] = None             # e.g. 'libreoffice-26.8.3.1'
    verification: Verification
    precedents_count: int = 0
    cached_value: Optional[Union[float, str]] = None

    @model_validator(mode='after')
    def _irr_distinct(self):
        if self.concept == 'irr':
            raise ValueError("ambiguous concept 'irr': use 'equity_irr' or 'project_irr' (or 'custom:...')")
        return self


# ============================================================ tender
class Interpretation(Contract):
    option_id: str
    text: str
    suggested: bool = False                  # offered as a suggestion; never auto-applied
    chosen_by: Optional[UUID] = None
    chosen_at: Optional[datetime] = None


class TenderRequirement(Contract):
    id: str                                  # stable: '<concept>' or '<concept>@<page>.<clause>' for repeated concepts
    category: Literal['overview', 'technical', 'financial', 'eligibility', 'auction_rule', 'penalty', 'timeline', 'other']
    original_clause: str = Field(max_length=1200)   # exact source quotation (verified to exist in the document)
    value: Normalized[Union[float, str, date, bool]]
    conditions: list[str] = Field(default_factory=list)
    exceptions: list[str] = Field(default_factory=list)
    references: list[SourceReference]
    validation: Literal['regex_verified', 'quote_verified', 'ocr_text', 'llm_only', 'user_confirmed', 'unverified']
    conflict: Literal['none', 'conflicting', 'missing'] = 'none'
    interpretations: list[Interpretation] = Field(default_factory=list)
    used_by_replay: bool = False
    # v1.4 additions (all optional / defaulted)
    concept: Optional[str] = None            # catalogue concept, or 'custom:<slug>' for an unfamiliar requirement
    name: Optional[str] = None
    interpretation_text: Optional[str] = None   # normalised plain-language reading
    unit: Optional[str] = None
    currency: Optional[str] = None
    kind: Literal['explicit', 'derived', 'suggested', 'missing', 'conflicting', 'unresolved_reference', 'user_confirmed'] = 'explicit'
    extraction_method: Literal['deterministic', 'llm', 'deterministic+llm', 'ocr', 'user'] = 'deterministic'
    confidence: Literal['high', 'medium', 'low'] = 'medium'
    interpretation_status: Literal['not_needed', 'required', 'suggested', 'confirmed'] = 'not_needed'
    source_sha256: Optional[str] = None
    evidence: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def _conflict_needs_options(self):
        if self.conflict == 'conflicting' and len(self.interpretations) < 2:
            raise ValueError('a conflicting requirement must list at least two interpretations')
        return self

    @property
    def blocks_replay(self) -> bool:
        return self.used_by_replay and self.conflict != 'none' and not any(i.chosen_by for i in self.interpretations)


class ComplianceCheck(Contract):
    """v1.4: one deterministic compliance check. Missing information is 'unknown', never 'passed'."""
    id: str
    requirement_id: Optional[str] = None
    title: str
    status: Literal['passed', 'failed', 'unknown', 'not_applicable', 'blocked']
    expected: Optional[str] = None
    actual: Optional[str] = None
    comparison: Optional[str] = None
    explanation: str
    affects: Literal['eligibility', 'returns', 'both', 'information'] = 'eligibility'
    references: list[SourceReference] = Field(default_factory=list)
    actual_source: Optional[str] = None      # e.g. 'workbook Inputs!C6 (confirmed mapping)', 'bidder profile'
    expected_value: Optional[float] = None   # typed numbers behind the texts above (e.g. required amount in INR)
    per_unit_value: Optional[float] = None   # e.g. the per-MW amount the tender states
    actual_value: Optional[float] = None
    unit: Optional[str] = None


class AuctionRuleConfig(Contract):
    """v1.4: deterministic auction rules derived from verified requirements + confirmed interpretations."""
    tender_capacity_mw: Optional[float] = None
    effective_capacity_factor: Optional[float] = None       # S_E = min(factor * S_T, tender capacity); None = tender capacity
    min_bid_mw: Optional[float] = None
    max_bid_mw: Optional[float] = None
    capacity_step_mw: Optional[float] = None
    tariff_ceiling: Optional[float] = None
    tariff_decimals: int = 2
    tariff_precision_mode: Literal['truncate', 'round'] = 'truncate'
    price_band_pct: Optional[float] = None                  # winners must be <= L1 * (1 + pct)
    price_band_rounding: Optional[Literal['truncate', 'round', 'none']] = None
    min_award_mw: Optional[float] = None
    partial_award_step_mw: Optional[float] = None
    partial_mandatory_acceptance_pct: Optional[float] = None
    eliminate_highest_before_auction: bool = False
    elimination_min_remaining_bidders: Optional[int] = None
    elimination_skip_if_tied: bool = False                  # no elimination when several bidders share the highest tariff
    elimination_requires_capacity_cover: bool = False       # eliminate only if factor * remaining bid capacity still exceeds tender capacity
    min_award_inclusive: Optional[bool] = None              # True: an award of exactly min_award_mw is allowed
    partial_awards_allowed: bool = True
    tie_break: list[str] = Field(default_factory=list)      # e.g. ['earlier_last_bid_time', 'lower_first_round_tariff', 'lots']
    sources: dict[str, list[str]] = Field(default_factory=dict)   # rule field -> requirement ids
    unresolved: list[str] = Field(default_factory=list)     # rule fields blocked by an unconfirmed interpretation
    missing: list[str] = Field(default_factory=list)


# ============================================================ auction data
class AuctionRecord(Contract):
    auction_id: str
    bidder_id: Optional[str] = None          # stable id after (confirmed) identity resolution
    bidder_name: Normalized[str]
    tariff: Normalized[float]                # normalised to INR/kWh
    opening_tariff: Optional[Normalized[float]] = None
    bid_capacity_mw: Normalized[float]
    allocated_capacity_mw: Normalized[float]
    outcome: Optional[Literal['won_full', 'won_partial', 'lost', 'unknown']] = None
    auction_date: Normalized[date]
    reference: SourceReference
    issues: list[UUID] = Field(default_factory=list)


# ============================================================ corrections
class CorrectionPatch(Contract):
    id: UUID
    project_id: UUID
    issue_id: Optional[UUID] = None
    reference: SourceReference               # the cell being patched
    kind: Literal['value', 'formula']
    original: Union[float, str, bool, None]
    proposed: Union[float, str, bool]
    reason: str
    status: Literal['proposed', 'approved', 'rejected', 'reverted']
    applied: bool = False                    # true only while approved and active in the overlay
    created_by: UUID
    decided_by: Optional[UUID] = None
    created_at: datetime
    decided_at: Optional[datetime] = None
    reverted_at: Optional[datetime] = None
    impact: Optional[dict[str, Any]] = None  # e.g. {'equity_irr': {'original': .., 'corrected': ..}}

    @model_validator(mode='after')
    def _applied_only_if_approved(self):
        if self.applied and self.status != 'approved':
            raise ValueError('a patch can be applied only when approved')
        return self


# ============================================================ simulation
class ReplayDisclosure(Contract):
    statement_template: Literal['Received an allocation in {k} of {n} comparable historical auctions under the stated replay assumptions.'] = \
        'Received an allocation in {k} of {n} comparable historical auctions under the stated replay assumptions.'
    source_synthetic: bool
    n_comparable: int
    comparability_criteria: list[str]
    historical_rule_differences: list[str]
    cni_examples_present: bool
    competitor_assumption: str = 'Historical final tariffs held fixed; no e-RA response to our bid is modelled.'
    tie_assumption: str
    partial_allocation_assumption: str
    timing_limitations: str
    interpretations_used: dict[str, str]


class TariffPoint(Contract):
    tariff: float
    allocations_k: int
    comparable_n: int
    expected_mw: float
    equity_irr: Optional[float] = None
    min_dscr: Optional[float] = None
    meets_financial_targets: Optional[bool] = None


class Recommendation(Contract):
    outcome: Literal['BID_RANGE', 'NO_BID', 'INSUFFICIENT_EVIDENCE', 'BLOCKED']
    walk_away_tariff: Optional[float] = None
    range_low: Optional[float] = None
    range_high: Optional[float] = None
    binding_constraints: list[str] = Field(default_factory=list)
    explanation: str
    what_would_need_to_change: list[dict[str, Any]] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)          # v1.4: structured evidence behind the outcome

    @model_validator(mode='after')
    def _shape(self):
        if self.outcome == 'BID_RANGE' and (self.range_low is None or self.range_high is None):
            raise ValueError('BID_RANGE requires range_low and range_high')
        if self.outcome != 'BID_RANGE' and (self.range_low is not None or self.range_high is not None):
            raise ValueError('only BID_RANGE may carry a range')
        return self


class SimulationRequest(Contract):
    schema_version: Literal['1.0'] = '1.0'
    run_id: UUID
    project_id: UUID
    model_view: Literal['original', 'corrected']
    approved_patch_ids: list[UUID] = Field(default_factory=list)
    input_overrides: dict[str, Union[float, str]] = Field(default_factory=dict)   # assumption id -> value
    tariff_grid: list[float] = Field(min_length=1, max_length=200)
    bid_capacity_mw: float = Field(gt=0)
    target_equity_irr: float
    min_dscr_covenant: Optional[float] = None
    competitiveness_threshold: float = Field(ge=0, le=1)   # minimum k/n, chosen by the user
    tender_interpretations: dict[str, str] = Field(default_factory=dict)  # requirement id -> option id
    comparable_filter: dict[str, Any] = Field(default_factory=dict)


class SimulationResult(Contract):
    schema_version: Literal['1.0'] = '1.0'
    run_id: UUID
    project_id: UUID
    status: RunStatus
    engine: str
    input_snapshot: SimulationRequest
    points: list[TariffPoint] = Field(default_factory=list)
    recommendation: Optional[Recommendation] = None
    disclosure: Optional[ReplayDisclosure] = None
    limitations: list[str] = Field(default_factory=list)
    verification: Verification
    blocking_issues: list[ValidationIssue] = Field(default_factory=list)
    duration_ms: int

    @model_validator(mode='after')
    def _disclosure_required(self):
        if self.status in (RunStatus.succeeded, RunStatus.partial) and self.points and self.disclosure is None:
            raise ValueError('replay results must carry a disclosure')
        if self.status == RunStatus.blocked and not self.blocking_issues:
            raise ValueError('a blocked run must list its blocking issues')
        return self


# ============================================================ agent
class ToolCall(Contract):
    tool: str
    arguments: dict[str, Any]                # as validated (after schema + reference checks)
    status: Literal['ok', 'rejected', 'error']
    result_summary: dict[str, Any] = Field(default_factory=dict)
    references: list[SourceReference] = Field(default_factory=list)
    error: Optional[str] = None
    duration_ms: int


class AgentExecution(Contract):
    """v1.1 (contracts 1.3.0): provider-neutral usage. Unknown usage or cost stays None - never estimated from guesses."""
    schema_version: Literal['1.0', '1.1'] = '1.1'
    run_id: UUID
    project_id: UUID
    user_request: str = Field(max_length=4000)
    tool_calls: list[ToolCall] = Field(default_factory=list, max_length=12)
    answer: Optional[str] = None             # concise, grounded; no chain-of-thought stored
    references: list[SourceReference] = Field(default_factory=list)
    ungrounded_numbers: list[str] = Field(default_factory=list)
    status: RunStatus
    provider: Optional[str] = None
    model: str
    input_tokens: Optional[int] = 0
    output_tokens: Optional[int] = 0
    cached_input_tokens: Optional[int] = None
    request_count: int = 0                   # model calls made
    tool_call_count: int = 0                 # tool calls requested (including rejected ones)
    usage_complete: bool = True              # False when any model call did not report usage
    estimated_cost_usd: Optional[float] = 0.0
    pricing_source: Optional[str] = None
    errors: list[str] = Field(default_factory=list)
    duration_ms: int


# ============================================================ API error envelope
class ApiError(Contract):
    code: ErrorCode
    message: str                             # user-facing, plain language; never a stack trace
    details: dict[str, Any] = Field(default_factory=dict)
    request_id: str


SourceReference.model_rebuild()
