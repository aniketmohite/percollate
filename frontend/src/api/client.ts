import type { ApiErrorBody, CellRecord, CorrectionGroup, Mappings, Project, Readiness, Run, RunSummary, SemanticResult, SheetInfo, SourceCategory, SourceEntry, User, WorkbookIssue, WorkbookSummary } from '../types/api'

export type InputSpec = Record<string, { value: number | string; representation?: 'as_stored' | 'percent_points' }>
export type View = 'original' | 'corrected'

/** Error carrying the backend's structured ApiError (code + plain-language message + request id). */
export class ApiError extends Error {
  constructor(public status: number, public body: ApiErrorBody) {
    super(body.message)
  }
}

const CSRF = { 'X-Percollate-CSRF': '1' }

async function request<T>(method: string, path: string, body?: unknown, form?: FormData): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      method,
      credentials: 'same-origin',
      headers: form ? CSRF : body !== undefined ? { ...CSRF, 'Content-Type': 'application/json' } : CSRF,
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
    })
  } catch {
    throw new ApiError(0, { code: 'NETWORK', message: 'Cannot reach the server. Is the backend running?', details: {}, request_id: '' })
  }
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const err = data?.error as ApiErrorBody | undefined
    throw new ApiError(res.status, err ?? { code: 'INTERNAL', message: `Unexpected response (${res.status}).`, details: {}, request_id: '' })
  }
  return data as T
}

export const api = {
  readiness: () => request<Readiness>('GET', '/readiness'),
  me: () => request<User>('GET', '/auth/me'),
  register: (email: string, password: string) => request<User>('POST', '/auth/register', { email, password }),
  login: (email: string, password: string) => request<User>('POST', '/auth/login', { email, password }),
  logout: () => request<void>('POST', '/auth/logout'),
  listProjects: () => request<Project[]>('GET', '/projects'),
  createProject: (name: string) => request<Project>('POST', '/projects', { name }),
  getProject: (id: string) => request<Project>('GET', `/projects/${id}`),
  renameProject: (id: string, name: string) => request<Project>('PATCH', `/projects/${id}`, { name }),
  deleteProject: (id: string) => request<void>('DELETE', `/projects/${id}`),
  uploadSource: (id: string, category: SourceCategory, file: File) => {
    const f = new FormData()
    f.append('category', category)
    f.append('file', file)
    return request<SourceEntry>('POST', `/projects/${id}/sources`, undefined, f)
  },
  downloadUrl: (projectId: string, sourceId: string) => `/api/projects/${projectId}/sources/${sourceId}/download`,
  // workbook intelligence (Phase 3)
  getRun: (pid: string, rid: string) => request<Run>('GET', `/projects/${pid}/runs/${rid}`),
  workbook: (pid: string, sid: string) => request<WorkbookSummary>('GET', `/projects/${pid}/workbooks/${sid}`),
  analyse: (pid: string, sid: string) => request<Run>('POST', `/projects/${pid}/workbooks/${sid}/analysis`),
  baseline: (pid: string, sid: string) => request<Run>('POST', `/projects/${pid}/workbooks/${sid}/baseline`),
  acknowledge: (pid: string, sid: string) => request<{ display_verification: string }>('POST', `/projects/${pid}/workbooks/${sid}/baseline/acknowledge`),
  issues: (pid: string, sid: string) => request<{ total: number; items: WorkbookIssue[] }>('GET', `/projects/${pid}/workbooks/${sid}/issues?limit=500`),
  confirmMapping: (pid: string, sid: string, kind: 'input' | 'output', cell: string) =>
    request<unknown>('POST', `/projects/${pid}/workbooks/${sid}/mappings`, { kind, cell }),
  scenario: (pid: string, sid: string, inputCell: string, value: number, outputCell: string) =>
    request<Run>('POST', `/projects/${pid}/workbooks/${sid}/scenarios`, { inputs: { [inputCell]: { value } }, outputs: [outputCell] }),
  // workbench (Phase 4)
  sheets: (pid: string, sid: string) => request<SheetInfo[]>('GET', `${wb(pid, sid)}/sheets`),
  cells: (pid: string, sid: string, sheet: string, range: string) =>
    request<{ sheet: string; range: string; cells: CellRecord[] }>('GET', `${wb(pid, sid)}/cells?${qs({ sheet, range })}`),
  dependencies: (pid: string, sid: string, cell: string, direction: 'precedents' | 'dependents' | 'leaf_inputs', depth = 1) =>
    request<{ cell: string; items: any[]; truncated: boolean }>('GET', `${wb(pid, sid)}/dependencies?${qs({ cell, direction, depth: String(depth) })}`),
  baselineValues: (pid: string, sid: string, cells: string[]) =>
    request<{ values: { cell: string; fresh: unknown; saved: unknown; formula: string | null; verification: string | null }[] }>('GET', `${wb(pid, sid)}/baseline/values?${qs({ cells: cells.join(',') })}`),
  mapping: (pid: string, sid: string, kind: 'input' | 'output', cell: string, extra: { label?: string; concept?: string; remove?: boolean } = {}) =>
    request<Mappings>('POST', `${wb(pid, sid)}/mappings`, { kind, cell, ...extra }),
  startSemantic: (pid: string, sid: string, force = false, use_ai = true) => request<Run & { cached?: boolean }>('POST', `${wb(pid, sid)}/semantic`, { force, use_ai }),
  semantic: (pid: string, sid: string) => request<SemanticResult>('GET', `${wb(pid, sid)}/semantic`),
  decideConcept: (pid: string, sid: string, concept: string, action: 'confirm' | 'reject' | 'not_present' | 'reset', cell?: string) =>
    request<{ concept: unknown; mappings: Mappings }>('POST', `${wb(pid, sid)}/semantic/concepts/${encodeURIComponent(concept)}`, { action, ...(cell ? { cell } : {}) }),
  scenarioRun: (pid: string, sid: string, inputs: InputSpec, outputs: string[], view: View = 'original') =>
    request<Run>('POST', `${wb(pid, sid)}/scenarios`, { inputs, outputs, view }),
  batch: (pid: string, sid: string, scenarios: { id: string; inputs: InputSpec }[], outputs: string[], view: View = 'original') =>
    request<Run>('POST', `${wb(pid, sid)}/scenarios/batch`, { scenarios, outputs, view }),
  goalSeek: (pid: string, sid: string, body: { input: string; output: string; target: number; lower: number; upper: number; view?: View; max_iterations?: number }) =>
    request<Run>('POST', `${wb(pid, sid)}/goal-seek`, body),
  compare: (pid: string, sid: string, outputs: string[]) => request<Run>('POST', `${wb(pid, sid)}/compare`, { outputs }),
  proposeGroup: (pid: string, sid: string, body: { title: string; explanation: string; issue_ids: string[]; patches: { cell: string; kind: 'value' | 'formula'; proposed: number | string; expected_original: number | string }[] }) =>
    request<CorrectionGroup>('POST', `${wb(pid, sid)}/correction-groups`, body),
  decideGroup: (pid: string, sid: string, gid: string, decision: 'approve' | 'reject' | 'revoke') =>
    request<CorrectionGroup>('POST', `${wb(pid, sid)}/correction-groups/${gid}/decision`, { decision }),
  previewGroup: (pid: string, sid: string, gid: string, outputs: string[]) => request<Run>('POST', `${wb(pid, sid)}/correction-groups/${gid}/preview`, { outputs }),
  decideCorrection: (pid: string, sid: string, cid: string, decision: 'approve' | 'reject' | 'revert') =>
    request<unknown>('POST', `${wb(pid, sid)}/corrections/${cid}/decision`, { decision }),
  ask: (pid: string, sid: string, question: string) => request<Run>('POST', `${wb(pid, sid)}/agent`, { question }),
  runs: (pid: string) => request<Run[]>('GET', `/projects/${pid}/runs`),
  /** Status of every run without inputs or results (the bid journey follows its automatic analyses with this). */
  runsSummary: (pid: string) => request<RunSummary[]>('GET', `/projects/${pid}/runs?summary=true`),
  // tender, market, bid (Phase 5)
  tender: (pid: string) => request<any>('GET', `/projects/${pid}/tender`),
  tenderAnalyse: (pid: string, use_ai: boolean) => request<Run>('POST', `/projects/${pid}/tender/analysis`, { use_ai }),
  tenderPage: (pid: string, page: number) => request<any>('GET', `/projects/${pid}/tender/pages/${page}`),
  tenderSearch: (pid: string, q: string) => request<any>('GET', `/projects/${pid}/tender/search?${qs({ q })}`),
  tenderDecide: (pid: string, body: { id: string; option_id?: string; status?: 'confirmed' | 'rejected'; note?: string }) =>
    request<any>('POST', `/projects/${pid}/tender/decisions`, body),
  tenderUndo: (pid: string, id: string) => request<any>('DELETE', `/projects/${pid}/tender/decisions/${encodeURIComponent(id)}`),
  compliance: (pid: string, capacity?: number, tariff?: number) =>
    request<any>('GET', `/projects/${pid}/tender/compliance?${qs({ ...(capacity ? { capacity_mw: String(capacity) } : {}), ...(tariff ? { tariff: String(tariff) } : {}) })}`),
  market: (pid: string) => request<any>('GET', `/projects/${pid}/market`),
  marketAnalyse: (pid: string) => request<Run>('POST', `/projects/${pid}/market/analysis`),
  marketDecide: (pid: string, proposal_id: string, decision: 'accept' | 'reject' | 'undecided') =>
    request<Run>('POST', `/projects/${pid}/market/decisions`, { proposal_id, decision }),
  marketFilter: (pid: string, body: any) => request<any>('PUT', `/projects/${pid}/market/comparables`, body),
  marketAuction: (pid: string, aid: string) => request<any>('GET', `/projects/${pid}/market/auctions/${encodeURIComponent(aid)}`),
  bidSettings: (pid: string) => request<any>('GET', `/projects/${pid}/bid/settings`),
  bidSaveSettings: (pid: string, body: any) => request<any>('PUT', `/projects/${pid}/bid/settings`, body),
  bidProfile: (pid: string, body: any) => request<any>('PUT', `/projects/${pid}/bid/profile`, body),
  bidReadiness: (pid: string) => request<any>('GET', `/projects/${pid}/bid/readiness`),
  bidSimulate: (pid: string) => request<Run>('POST', `/projects/${pid}/bid/simulations`, {}),
  bidLatest: (pid: string) => request<any>('GET', `/projects/${pid}/bid/simulations/latest`),
  auctionCheck: (pid: string, body: any) => request<any>('POST', `/projects/${pid}/bid/auction-check`, body),
  askProject: (pid: string, question: string) => request<Run>('POST', `/projects/${pid}/agent`, { question }),
  cancelRun: (pid: string, rid: string) => request<Run>('POST', `/projects/${pid}/runs/${rid}/cancel`),
}

function wb(pid: string, sid: string) { return `/projects/${pid}/workbooks/${sid}` }
function qs(o: Record<string, string>) { return new URLSearchParams(o).toString() }

/** Poll a background run until it leaves pending/running. */
export async function waitForRun(pid: string, rid: string, onTick?: (r: Run) => void): Promise<Run> {
  for (let i = 0; ; i++) {
    const r = await api.getRun(pid, rid)
    onTick?.(r)
    if (r.status !== 'pending' && r.status !== 'running') return r
    await new Promise((res) => setTimeout(res, i < 20 ? 500 : 1500))
  }
}
