import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, ApiError } from '../api/client'
import type { Project, Run, RunSummary, SemanticResult, SourceCategory, SourceEntry, WorkbookIssue, WorkbookSummary } from '../types/api'

/**
 * State of one bid project for the Files → Review → Decision journey. Everything comes from existing endpoints; the only thing
 * this module adds is orchestration: when a file is present and its analysis has not run, the next analysis is started
 * automatically (tender reading; workbook structure → baseline recalculation → model concepts; auction history).
 */
export interface JourneyData {
  project: Project
  sources: { tender?: SourceEntry; model?: SourceEntry; auctions?: SourceEntry; amendments: SourceEntry[] }
  tender: any | null
  market: any | null
  workbook: WorkbookSummary | null
  semantic: SemanticResult | null
  issues: WorkbookIssue[]
  readiness: any | null
  latest: any | null
  settings: any | null
  runs: RunSummary[]
}

export type StepId = 'tender' | 'model' | 'market'
export type StepState = 'no_file' | 'queued' | 'running' | 'done' | 'failed' | 'blocked'
export interface Step {
  id: StepId
  state: StepState
  /** Plain-language activity while running ("Reading tender"). */
  activity: string
  /** Failure or block explanation in plain language. */
  message?: string
  /** Key of the analysis that should run next (type:source); absent when nothing needs to start. */
  key?: string
  start?: () => Promise<unknown>
  failedRunId?: string
}

const settle = <T,>(p: Promise<T>) => p.then((v) => v, () => null)
const FLIGHT = new Set(['pending', 'running'])
const FAILED = new Set(['failed', 'blocked', 'cancelled'])
const PIPELINE_TYPES = new Set(['tender_analysis', 'market_analysis', 'workbook_analysis', 'baseline', 'semantic_analysis', 'bid_simulation'])

export async function loadJourney(pid: string): Promise<JourneyData> {
  const project = await api.getProject(pid)
  const act = (c: SourceCategory) => project.sources.find((s) => s.active && s.category === c)
  const model = act('financial_workbook')
  const sid = model?.document.id
  const [tender, market, readiness, latest, settings, runs, workbook] = await Promise.all([
    settle(api.tender(pid)), settle(api.market(pid)), settle(api.bidReadiness(pid)), settle(api.bidLatest(pid)), settle(api.bidSettings(pid)),
    settle(api.runsSummary(pid)), sid ? settle(api.workbook(pid, sid)) : Promise.resolve(null),
  ])
  let semantic: SemanticResult | null = null; let issues: WorkbookIssue[] = []
  if (sid && workbook && (workbook.status === 'analyzed' || workbook.status === 'stale')) {
    const [sem, iss] = await Promise.all([settle(api.semantic(pid, sid)), settle(api.issues(pid, sid))])
    semantic = sem; issues = iss?.items ?? []
  }
  return {
    project, tender, market, workbook, semantic, issues, readiness, latest, settings, runs: runs ?? [],
    sources: { tender: act('tender_document'), model, auctions: act('auction_data'),
               amendments: project.sources.filter((s) => s.active && s.category === 'tender_amendment') },
  }
}

const latestRun = (runs: RunSummary[], type: string, sid?: string) => runs.find((r) => r.type === type && (sid === undefined || r.source_id === sid))

/** Each source's processing step, derived from the backend's own state and the runs that are in flight or failed. */
export function deriveSteps(d: JourneyData): Record<StepId, Step> {
  const pid = d.project.id
  const runStep = (id: StepId, activity: string, type: string, sid: string, start: () => Promise<unknown>): Step => {
    const r = latestRun(d.runs, type, sid)
    if (r && FLIGHT.has(r.status)) return { id, state: 'running', activity }
    if (r && FAILED.has(r.status)) return { id, state: 'failed', activity, message: plainError(r.error), failedRunId: r.id, key: `${type}:${sid}`, start }
    return { id, state: 'queued', activity, key: `${type}:${sid}`, start }
  }

  // Tender: one analysis of the tender and its amendments (deterministic reading; quotations verified against the pages).
  let tender: Step
  const ts = d.sources.tender
  if (!ts) tender = { id: 'tender', state: 'no_file', activity: 'Reading tender' }
  else {
    const r = latestRun(d.runs, 'tender_analysis', ts.document.id)
    if (r && FLIGHT.has(r.status)) tender = { id: 'tender', state: 'running', activity: d.tender?.status === 'stale' ? 'Re-reading tender with the amendment' : 'Reading tender' }
    else if (d.tender?.status === 'analyzed') tender = { id: 'tender', state: 'done', activity: 'Reading tender' }
    else tender = runStep('tender', 'Reading tender', 'tender_analysis', ts.document.id, () => api.tenderAnalyse(pid, false))
  }

  // Financial model: structure and formulas → recalculation of a copy → identification of tariff, capacity, IRR and other inputs.
  let model: Step
  const ms = d.sources.model; const w = d.workbook
  if (!ms) model = { id: 'model', state: 'no_file', activity: 'Understanding financial model' }
  else if (!w) model = { id: 'model', state: 'running', activity: 'Understanding financial model' }
  else {
    const sid = ms.document.id
    const canCalc = w.calculation.eligible && w.calculation.engine_available
    if (w.status !== 'analyzed') model = runStep('model', 'Reading the workbook’s formulas', 'workbook_analysis', sid, () => api.analyse(pid, sid))
    else if (canCalc && !w.baseline) model = runStep('model', 'Recalculating the financial model', 'baseline', sid, () => api.baseline(pid, sid))
    else if (!d.semantic || d.semantic.status !== 'analyzed')
      model = runStep('model', 'Finding tariff, capacity and returns in the model', 'semantic_analysis', sid,
                      () => api.startSemantic(pid, sid, d.semantic?.status === 'stale', false))
    else if (!w.calculation.engine_available) model = { id: 'model', state: 'blocked', activity: '', message: 'Calculations are not available on this server, so the model cannot be recalculated.' }
    else if (!w.calculation.eligible) model = { id: 'model', state: 'blocked', activity: '',
      message: `This workbook cannot be recalculated safely${modelBlockReason(d)}. Upload a version without these features.` }
    else model = { id: 'model', state: 'done', activity: 'Understanding financial model' }
  }

  // Auction history: reading, unit checks and data-quality review.
  let market: Step
  const as = d.sources.auctions
  if (!as) market = { id: 'market', state: 'no_file', activity: 'Checking auction history' }
  else {
    const r = latestRun(d.runs, 'market_analysis', as.document.id)
    if (r && FLIGHT.has(r.status)) market = { id: 'market', state: 'running', activity: d.market?.status === 'analyzed' ? 'Applying your data decision' : 'Checking auction history' }
    else if (d.market?.status === 'analyzed') market = { id: 'market', state: 'done', activity: 'Checking auction history' }
    else market = runStep('market', 'Checking auction history', 'market_analysis', as.document.id, () => api.marketAnalyse(pid))
  }
  return { tender, model, market }
}

function modelBlockReason(d: JourneyData): string {
  const ops = d.issues.filter((i) => i.blocks?.includes('calculation')).map((i) => i.description)
  const src = (d.sources.model?.document.issues ?? []).filter((i) => i.blocks?.includes('calculation')).map((i) => i.description)
  const all = [...src, ...ops].slice(0, 2)
  return all.length ? `: ${all.join(' ')}` : ''
}

/** Backend run errors in the journey's language (codes never shown). */
export function plainError(e: { code?: string; message?: string } | null | undefined): string {
  if (!e) return 'This step did not finish.'
  if (e.code === 'RUN_TIMEOUT') return 'This took too long and was stopped.'
  if (e.code === 'ENGINE_UNAVAILABLE') return 'Calculations are not available on this server right now.'
  if (e.code === 'INTERNAL' || !e.message) return 'Something went wrong while processing this file.'
  return e.message
}

/** Server-side remedies (OCR set-up) are not actions a bid manager can take: offer the one they can. */
function plainFailure(m: string | undefined): string | undefined {
  if (!m) return m
  if (/no readable text/i.test(m)) return 'No readable text was found in this PDF. It may be a scanned image. Upload a text-based PDF of the tender.'
  return m.replace(/,?\s*or enable (local )?OCR\.?/i, '.')
}

interface Ctx {
  data: JourneyData
  steps: Record<StepId, Step>
  allReady: boolean
  refresh: () => Promise<void>
  retry: (id: StepId) => Promise<void>
  /** Explanations of failed steps that only the full run carries (blocked runs report their reason in the results). */
  failure: (step: Step) => string | undefined
  simulating: boolean
}
const JourneyContext = createContext<Ctx | null>(null)
export function useJourney(): Ctx {
  const v = useContext(JourneyContext)
  if (!v) throw new Error('useJourney outside a project journey')
  return v
}

/** Started analyses per project (module level: survives React's development double-mount and screen changes). */
const started = new Map<string, Set<string>>()

export function JourneyProvider({ pid, initial, children }: { pid: string; initial: JourneyData; children: ReactNode }) {
  const [data, setData] = useState(initial)
  const [failures, setFailures] = useState<Record<string, string>>({})
  const sig = useRef('')
  const refresh = useCallback(async () => { const d = await loadJourney(pid); sig.current = runSig(d.runs); setData(d) }, [pid])
  const steps = useMemo(() => deriveSteps(data), [data])
  const keys = started.get(pid) ?? new Set<string>(); started.set(pid, keys)

  // Start whatever analysis is due. A key stays reserved until the backend reports that analysis (running, done or failed).
  useEffect(() => {
    for (const s of Object.values(steps)) if (s.key && s.state !== 'queued') keys.delete(s.key)
    const due = Object.values(steps).filter((s) => s.state === 'queued' && s.key && s.start && !keys.has(s.key))
    if (!due.length) return
    due.forEach((s) => keys.add(s.key!))
    Promise.all(due.map((s) => s.start!().catch(() => null))).then(() => refresh().catch(() => {}))
  }, [steps, keys, refresh])

  // Follow running analyses: a light status poll; the full state is reloaded only when a run changes.
  const busy = Object.values(steps).some((s) => s.state === 'running' || (s.state === 'queued' && !!s.key && keys.has(s.key)))
    || data.runs.some((r) => PIPELINE_TYPES.has(r.type) && FLIGHT.has(r.status))
  useEffect(() => {
    if (!busy) return
    let stop = false
    const tick = async () => {
      if (stop) return
      try {
        const runs = await api.runsSummary(pid)
        if (runSig(runs) !== sig.current) await refresh()
      } catch { /* transient: next tick */ }
      if (!stop) timer = window.setTimeout(tick, 1500)
    }
    let timer = window.setTimeout(tick, 1500)
    return () => { stop = true; window.clearTimeout(timer) }
  }, [busy, pid, refresh])
  useEffect(() => { sig.current = runSig(data.runs) }, [data.runs])

  // Blocked runs carry their reason in the results; fetch it once per failed run.
  useEffect(() => {
    for (const s of Object.values(steps)) {
      const rid = s.failedRunId
      if (!rid || failures[rid] !== undefined) continue
      setFailures((f) => ({ ...f, [rid]: '' }))
      api.getRun(pid, rid).then((r: Run) => {
        const b = (r.results?.blocking_issues as { message: string }[] | undefined)?.map((x) => x.message).join(' ')
        setFailures((f) => ({ ...f, [rid]: b || (r.error ? plainError(r.error) : '') }))
      }).catch(() => {})
    }
  }, [steps, failures, pid])

  const retry = useCallback(async (id: StepId) => {
    const s = steps[id]
    if (!s.start) return
    try { await s.start() } catch (e) { if (!(e instanceof ApiError)) throw e }
    await refresh()
  }, [steps, refresh])

  const value: Ctx = {
    data, steps, refresh, retry, failure: (s) => plainFailure(s.failedRunId ? failures[s.failedRunId] || s.message : s.message),
    allReady: Object.values(steps).every((s) => s.state === 'done'),
    simulating: data.runs.some((r) => r.type === 'bid_simulation' && FLIGHT.has(r.status)),
  }
  return <JourneyContext.Provider value={value}>{children}</JourneyContext.Provider>
}

function runSig(runs: RunSummary[]): string { return runs.map((r) => `${r.id}:${r.status}`).join('|') }
