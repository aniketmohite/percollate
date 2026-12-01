import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { Link, Navigate, NavLink, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../../api/client'
import { ErrorBanner, Layout, Spinner } from '../../components/ui'
import { OUTCOME_TEXT } from '../../lib/format'
import type { Project, SemanticResult, WorkbookSummary } from '../../types/api'
import { BidTab } from '../bid/BidTab'
import { MarketTab } from '../bid/MarketTab'
import { ProjectAssistant } from '../bid/ProjectAssistant'
import { TenderTab } from '../bid/TenderTab'
import { ModelSection } from '../workbench/WorkbenchPage'
import { DocumentsPage } from './DocumentsPage'

/** Secondary evidence views behind the bid journey (complete tables, inspector, health checks, records, simulation policy). */
export type Section = 'tender' | 'model' | 'market' | 'simulation' | 'documents'
const SECTIONS: { id: Section; label: string }[] = [
  { id: 'tender', label: 'Tender' }, { id: 'model', label: 'Financial model' }, { id: 'market', label: 'Market' },
  { id: 'simulation', label: 'Simulation' }, { id: 'documents', label: 'Files and versions' },
]

/** Everything the workspace knows about the project's progress, from existing endpoints only (nothing derived is invented). */
export interface ProjectStatus {
  project: Project
  tender: any | null
  market: any | null
  readiness: any | null
  latest: any | null
  settings: any | null
  workbook: WorkbookSummary | null
  semantic: SemanticResult | null
  workbookId: string | null
}

interface WS { status: ProjectStatus; refresh: () => Promise<void>; assistantOpen: boolean; setAssistantOpen: (v: boolean) => void }
const WSContext = createContext<WS | null>(null)
export function useWorkspace(): WS {
  const v = useContext(WSContext)
  if (!v) throw new Error('useWorkspace outside the project workspace')
  return v
}

const settled = <T,>(p: Promise<T>) => p.then((v) => v, () => null)

async function loadStatus(pid: string): Promise<ProjectStatus> {
  const project = await api.getProject(pid)
  const wb = project.sources.find((s) => s.active && s.category === 'financial_workbook')
  const [tender, market, readiness, latest, settings, workbook, semantic] = await Promise.all([
    settled(api.tender(pid)), settled(api.market(pid)), settled(api.bidReadiness(pid)), settled(api.bidLatest(pid)), settled(api.bidSettings(pid)),
    wb ? settled(api.workbook(pid, wb.document.id)) : Promise.resolve(null), wb ? settled(api.semantic(pid, wb.document.id)) : Promise.resolve(null),
  ])
  return { project, tender, market, readiness, latest, settings, workbook, semantic, workbookId: wb?.document.id ?? null }
}

/** Per-section readiness summary used in the navigation rail and on the overview. */
export function sectionState(s: ProjectStatus, id: Section): { text: string; kind: 'ok' | 'warn' | 'bad' | 'neutral'; count?: number } {
  const active = (c: string) => s.project.sources.some((x) => x.active && x.category === c)
  switch (id) {
    case 'documents': {
      const n = ['financial_workbook', 'tender_document', 'auction_data'].filter(active).length
      return n === 3 ? { text: '3 of 3', kind: 'ok' } : { text: `${n} of 3`, kind: n ? 'warn' : 'neutral' }
    }
    case 'tender': {
      const t = s.tender
      if (!t || t.status === 'no_document') return { text: 'no document', kind: 'neutral' }
      if (t.status === 'stale') return { text: 'outdated', kind: 'bad' }
      if (t.status !== 'analyzed') return { text: 'not analysed', kind: 'neutral' }
      const open = (t.interpretations ?? []).filter((i: any) => !i.decision).length
      return open ? { text: `${open} to decide`, kind: 'warn', count: open } : { text: 'reviewed', kind: 'ok' }
    }
    case 'model': {
      if (!s.workbookId) return { text: 'no workbook', kind: 'neutral' }
      const w = s.workbook
      if (!w || w.status === 'not_analyzed') return { text: 'not analysed', kind: 'neutral' }
      if (w.status === 'stale') return { text: 'outdated', kind: 'bad' }
      const open = Object.values(s.semantic?.concepts ?? {}).filter((c) => c.status === 'needs_confirmation').length
      if (!s.semantic || s.semantic.status === 'not_analyzed') return { text: 'concepts not identified', kind: 'warn' }
      return open ? { text: `${open} to confirm`, kind: 'warn', count: open } : { text: 'ready', kind: 'ok' }
    }
    case 'market': {
      const m = s.market
      if (!m || m.status === 'no_dataset') return { text: 'no dataset', kind: 'neutral' }
      if (m.status !== 'analyzed') return { text: m.status === 'stale' ? 'outdated' : 'not analysed', kind: m.status === 'stale' ? 'bad' : 'neutral' }
      const open = (m.proposals ?? []).filter((p: any) => p.material && !p.decision).length
      return open ? { text: `${open} to decide`, kind: 'warn', count: open } : { text: 'reviewed', kind: 'ok' }
    }
    case 'simulation': {
      const rec = s.latest?.results?.recommendation
      if (rec) {
        const k = rec.outcome === 'BID_RANGE' ? 'ok' : rec.outcome === 'NO_BID' ? 'bad' : 'warn'
        return { text: (OUTCOME_TEXT[rec.outcome] ?? rec.outcome) + (s.latest.up_to_date ? '' : ' (outdated)'), kind: s.latest.up_to_date ? k : 'warn' }
      }
      return s.readiness?.ready ? { text: 'ready to simulate', kind: 'neutral' } : { text: 'not ready', kind: 'neutral' }
    }
    default: return { text: '', kind: 'neutral' }
  }
}

export function StateDot({ kind }: { kind: string }) {
  const sym = kind === 'ok' ? '✓' : kind === 'bad' ? '!' : kind === 'warn' ? '●' : '○'
  return <span className={`dot ${kind}`} aria-hidden="true">{sym}</span>
}

/** Legacy URLs keep working: /projects/:id/workbooks/:sid?tab=… and /projects/:id/bid?tab=… */
export function LegacyWorkbookRedirect() {
  const { id = '', sid = '' } = useParams(); const loc = useLocation()
  const q = new URLSearchParams(loc.search)
  const tab = q.get('tab'); q.set('sid', sid)
  if (tab === 'assistant') { q.delete('tab'); q.set('assistant', '1') }
  return <Navigate to={`/projects/${id}/details/model?${q.toString()}`} replace />
}
export function LegacyBidRedirect() {
  const { id = '' } = useParams(); const [q] = useSearchParams()
  const tab = q.get('tab') ?? 'tender'
  const map: Record<string, string> = { tender: 'details/tender', market: 'details/market', bid: 'decision', assistant: 'details/simulation?assistant=1' }
  return <Navigate to={`/projects/${id}/${map[tab] ?? 'details/tender'}`} replace />
}

export function ProjectWorkspace() {
  const { id = '', section = 'tender' } = useParams()
  const [params, setParams] = useSearchParams()
  const nav = useNavigate()
  const [status, setStatus] = useState<ProjectStatus | null>(null)
  const [error, setError] = useState<unknown>(null)
  const assistantOpen = params.get('assistant') === '1'
  const setAssistantOpen = useCallback((v: boolean) => {
    const q = new URLSearchParams(params); if (v) q.set('assistant', '1'); else q.delete('assistant'); setParams(q, { replace: true })
  }, [params, setParams])
  const refresh = useCallback(async () => {
    try { setStatus(await loadStatus(id)); setError(null) } catch (e) { setError(e) }
  }, [id])
  useEffect(() => { refresh() }, [refresh, section])
  const sec = (SECTIONS.find((s) => s.id === section)?.id ?? 'tender') as Section

  if (error && !status) return <Layout><ErrorBanner error={error} /><p><Link to="/projects">← All projects</Link></p></Layout>
  if (!status) return <Layout><Spinner /></Layout>
  const p = status.project
  const tenderId = status.tender?.identifier
  const tenderCap = (status.tender?.requirements ?? []).find((r: any) => r.id === 'tender_capacity_mw')?.value?.value
  return (
    <WSContext.Provider value={{ status, refresh, assistantOpen, setAssistantOpen }}>
      <Layout wide>
        <div className={`ws ${assistantOpen ? 'with-assistant' : ''}`}>
          <nav className="ws-nav" aria-label="Project sections">
            <Link to={`/projects/${id}/review`} className="small ws-back">← Back to the bid review</Link>
            <div className="small muted">Source evidence and details</div>
            <ul>{SECTIONS.map((s) => {
              const st = sectionState(status, s.id)
              return (
                <li key={s.id}>
                  <NavLink to={`/projects/${id}/details/${s.id}`} end aria-label={s.label}
                           className={({ isActive }) => `ws-link ${isActive ? 'active' : ''}`}>
                    <span className="ws-link-label">{s.label}</span>
                    {st.text && <span className={`ws-state ${st.kind}`}><StateDot kind={st.kind} /> {st.text}</span>}
                  </NavLink>
                </li>)
            })}</ul>
          </nav>
          <div className="ws-main">
            <header className="ws-head">
              <div>
                <h1 className="ws-title">{p.name}</h1>
                <div className="small muted">{tenderId ? <>Tender <span className="mono">{tenderId}</span>{tenderCap ? ` · ${tenderCap} MW tendered` : ''}</> : 'Tender not analysed yet'}</div>
              </div>
              <button className={`btn ${assistantOpen ? 'primary' : 'secondary'}`} onClick={() => setAssistantOpen(!assistantOpen)} aria-pressed={assistantOpen}>
                {assistantOpen ? 'Close assistant' : 'Ask the assistant'}</button>
            </header>
            <ErrorBanner error={error} />
            {sec === 'documents' && <DocumentsPage />}
            {sec === 'tender' && <TenderTab project={p} />}
            {sec === 'model' && <ModelSection />}
            {sec === 'market' && <MarketTab project={p} />}
            {sec === 'simulation' && <BidTab project={p} goTo={(t) => nav(`/projects/${id}/details/${t === 'bid' ? 'simulation' : t}`)} />}
          </div>
          {assistantOpen && sec !== 'model' && <AssistantDrawer><ProjectAssistant project={p} /></AssistantDrawer>}
        </div>
      </Layout>
    </WSContext.Provider>
  )
}

/** Contextual assistant panel (the existing assistant components, unchanged in behaviour). */
export function AssistantDrawer({ children }: { children: ReactNode }) {
  const { setAssistantOpen } = useWorkspace()
  return (
    <aside className="ws-assistant" aria-label="AI assistant">
      <div className="row"><strong>AI assistant</strong><span className="spacer" /><button className="btn ghost small" onClick={() => setAssistantOpen(false)}>Close</button></div>
      {children}
    </aside>
  )
}
