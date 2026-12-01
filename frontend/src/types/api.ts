// Types mirror backend responses (backend/app/api/*, contracts v1.2). Keep in sync when contracts change.

export type ErrorCode = string

export interface ApiErrorBody {
  code: ErrorCode
  message: string
  details: Record<string, unknown>
  request_id: string
}

export interface User {
  id: string
  email: string
  created_at: string
}

export type SourceCategory = 'financial_workbook' | 'tender_document' | 'tender_amendment' | 'auction_data'

export interface ValidationIssue {
  id: string
  severity: 'info' | 'low' | 'medium' | 'high' | 'critical'
  category: string
  code: string | null
  issue_class: 'confirmed_defect' | 'suspected_issue'
  description: string
  evidence: Record<string, unknown>
  blocks: string[]
}

export interface SourceDocument {
  id: string
  project_id: string
  kind: 'workbook' | 'tender_pdf' | 'auction_data'
  original_filename: string
  detected_format: 'xlsx' | 'xlsm' | 'csv' | 'pdf' | 'unknown'
  sha256: string
  size_bytes: number
  storage_ref: string
  status: string
  capability: 'L0_rejected' | 'L1_structural' | 'L2_semantic' | 'L3_usable' | 'unassessed'
  issues: ValidationIssue[]
  uploaded_at: string
}

export interface SourceEntry {
  category: SourceCategory
  document: SourceDocument
  version: number
  active: boolean
  calculation_eligible: boolean | null
  superseded_at: string | null
  superseded_by: string | null
}

export interface Project {
  id: string
  name: string
  status: string
  created_at: string
  updated_at: string
  sources: SourceEntry[]
  knowledge_base: Record<string, unknown>
}

export interface Readiness {
  status: 'ready' | 'degraded' | 'unavailable'
  database: { available: boolean; detail?: string }
  calculation_engine: { available: boolean; status?: string; detail?: string; version?: string }
  ai_assistant?: { available: boolean; provider: string | null; provider_label?: string | null; model: string | null; detail: string; scope?: string }
  capabilities: { accounts_projects_uploads: boolean; calculations: boolean; ai_assistant?: boolean }
}

export interface Run {
  id: string
  project_id: string
  type: string
  status: 'pending' | 'running' | 'succeeded' | 'partial' | 'blocked' | 'failed' | 'cancelled'
  input_snapshot: Record<string, any>
  results: Record<string, any> | null
  error: { code: string; message: string } | null
  execution_metadata: Record<string, any>
}

export interface RunSummary {
  id: string
  type: string
  status: Run['status']
  source_id: string | null
  error: { code: string; message: string } | null
  created_at: string
  updated_at: string
}

export interface IssueRef { sheet: string | null; cell: string | null; excerpt: string | null }

export interface WorkbookIssue {
  id: string
  severity: 'info' | 'low' | 'medium' | 'high' | 'critical'
  category: string
  issue_class: 'confirmed_defect' | 'suspected_issue'
  description: string
  references: IssueRef[]
  evidence: Record<string, any>
  impact: string | null
  suggested_resolution: string | null
  blocks: string[]
}

export interface WorkbookSummary {
  status: 'not_analyzed' | 'analyzing' | 'analyzed' | 'stale'
  source_id: string
  summary?: {
    totals: { sheets: number; hidden_sheets: number; populated_cells: number; formula_cells: number; formulas_with_saved_value: number }
    coverage: { status: string; reasons: string[] }
    sheets: { name: string; state: string; formulas: number; populated: number }[]
    timings_ms: Record<string, number>
  }
  issue_count?: number
  blocked_operations?: string[]
  baseline?: { verification: string; display_verification: string; counts: Record<string, number>; mismatch_count: number; acknowledged: boolean; engine?: string }
  calculation: { eligible: boolean; engine_available: boolean; active_version: boolean }
  mappings?: Mappings
  correction_groups?: CorrectionGroup[]
  corrections?: { patch: CorrectionPatch }[]
  scenario_history?: Record<string, any>[]
  semantic?: { status: string; run_id?: string }
}

export interface SheetInfo { name: string; index: number; state: string; populated: number; formulas: number; used_range: string | null }

export interface CellRecord { cell: string; v?: unknown; f?: string; c?: unknown; nf?: string; nk?: string; cm?: string }

export interface MappingEntry { cell: string; label: string | null; concept: string | null; status: string; stored_value?: unknown; dependents?: number; source?: string }
export interface Mappings { inputs: Record<string, MappingEntry>; outputs: Record<string, MappingEntry> }

export interface Candidate {
  cell: string
  sheet: string
  label: string | null
  headers: string[]
  unit_text: string | null
  units: Record<string, string>
  value: unknown
  value_provenance: string
  number_format: string | null
  normalized: { value: number | null; transformation: string | null; status: string; representation?: string }
  classification: string
  formula: string | null
  dependents: number
  score: number
  evidence: string[]
  flags: string[]
  comment: string | null
}

export interface ConceptMapping {
  concept: string
  name: string
  role: 'input' | 'output' | 'series'
  status: 'auto_resolved' | 'needs_confirmation' | 'not_found' | 'confirmed' | 'rejected' | 'not_present'
  selected: Candidate | null
  recommended: Candidate | null
  alternatives: Candidate[]
  reasons: string[]
  rejected_candidates?: string[]
  relationships?: string[]
  ai_opinion?: { choice: string | null; reason: string; [k: string]: unknown }
}

export interface SemanticResult {
  status: 'not_analyzed' | 'analyzed' | 'stale'
  run_id?: string
  analyzed_at?: string
  concepts?: Record<string, ConceptMapping>
  custom_concepts?: Record<string, any>[]
  sheet_roles?: { sheet: string; role: string; state: string; evidence: string[]; source: string }[]
  overview?: { text: string; source: string; periods?: number }
  overview_ai?: { text: string; source: string; model?: string }
  note_findings?: WorkbookIssue[]
  methodology_findings?: WorkbookIssue[]
  methodology_not_assessed?: string[]
  ai_review?: { applied: boolean; reason?: string; error?: { code: string; message: string }; model?: string }
  baseline_used?: boolean
  mappings?: Mappings
}

export interface CorrectionPatch {
  id: string
  reference: { sheet: string; cell: string; excerpt: string | null }
  kind: 'value' | 'formula'
  original: unknown
  proposed: unknown
  reason: string
  status: string
  applied: boolean
}

export interface CorrectionGroup {
  group_id: string
  title: string
  explanation: string
  issue_ids: string[]
  status: 'proposed' | 'approved' | 'rejected' | 'revoked'
  proposed_via: { kind: 'user' | 'agent'; user_id?: string; agent_run_id?: string }
  created_at: string
  patches: { patch: CorrectionPatch; precondition: unknown }[]
}

export interface ToolCallRecord { tool: string; arguments: Record<string, unknown>; status: 'ok' | 'rejected' | 'error'; result_summary: any; error: string | null; duration_ms: number }

export interface AgentExecution {
  run_id: string
  user_request: string
  tool_calls: ToolCallRecord[]
  answer: string | null
  references: { excerpt: string | null }[]
  ungrounded_numbers: string[]
  status: Run['status']
  model: string
  provider?: string | null
  input_tokens: number | null
  output_tokens: number | null
  cached_input_tokens?: number | null
  request_count?: number
  tool_call_count?: number
  usage_complete?: boolean
  estimated_cost_usd: number | null
  pricing_source?: string | null
  errors: string[]
  duration_ms: number
}

