import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Link, Navigate, NavLink, useParams } from 'react-router-dom'
import { ApiError } from '../api/client'
import { Layout } from '../components/ui'
import { PageViewer } from '../features/bid/TenderTab'
import { openBlocking, reviewDecisions } from './decisions'
import { DecisionPage } from './DecisionPage'
import { FilesPage } from './FilesPage'
import { ReviewPage } from './ReviewPage'
import { JourneyProvider, loadJourney, useJourney, type JourneyData } from './state'

export type JourneyStep = 'files' | 'review' | 'decision'
export const JOURNEY_STEPS: JourneyStep[] = ['files', 'review', 'decision']

/** One bid project: Files → Review → Decision. `/projects/:id` opens the step the project needs next. */
export function ProjectJourney() {
  const { id = '', step } = useParams()
  const [initial, setInitial] = useState<JourneyData | null>(null)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => { setInitial(null); setError(null); loadJourney(id).then(setInitial).catch(setError) }, [id])
  if (error) return (
    <Layout journey><main className="j-page"><p className="j-error" role="alert">{errorText(error)}</p>
      <p><Link to="/projects">← All projects</Link></p></main></Layout>)
  if (!initial) return <Layout journey><main className="j-page"><p className="j-muted" role="status"><span className="j-spin" /> Loading the project…</p></main></Layout>
  return (
    <JourneyProvider key={id} pid={id} initial={initial}>
      {step && (JOURNEY_STEPS as string[]).includes(step) ? <Screens step={step as JourneyStep} /> : <Home />}
    </JourneyProvider>
  )
}

function Home() {
  const { data, steps, allReady } = useJourney()
  const pid = data.project.id
  if (!allReady || Object.values(steps).some((s) => s.state !== 'done')) return <Navigate to={`/projects/${pid}/files`} replace />
  if (openBlocking(reviewDecisions(data)) > 0 || !data.latest?.results?.recommendation) return <Navigate to={`/projects/${pid}/review`} replace />
  return <Navigate to={`/projects/${pid}/decision`} replace />
}

function Screens({ step }: { step: JourneyStep }) {
  const { data } = useJourney()
  useEffect(() => { window.scrollTo({ top: 0 }) }, [step])
  return (
    <Layout journey context={data.project.name} flow={<FlowBar current={step} />}>
      <main className="j-page">
        {step === 'files' && <FilesPage />}
        {step === 'review' && <ReviewPage />}
        {step === 'decision' && <DecisionPage />}
      </main>
    </Layout>
  )
}

function FlowBar({ current }: { current: JourneyStep }) {
  const { data, allReady } = useJourney()
  const pid = data.project.id
  const open = openBlocking(reviewDecisions(data))
  const rec = data.latest?.results?.recommendation
  const done: Record<JourneyStep, boolean> = { files: allReady, review: allReady && open === 0, decision: !!rec && !!data.latest?.up_to_date }
  const labels: Record<JourneyStep, string> = { files: 'Files', review: 'Review', decision: 'Decision' }
  return (
    <div className="j-flowbar">
      <nav className="j-flow" aria-label="Bid journey">
        {JOURNEY_STEPS.map((s, i) => {
          const attention = s === 'review' && allReady && open > 0
          return (
            <NavLink key={s} to={`/projects/${pid}/${s}`} aria-current={s === current ? 'step' : undefined}
                     className={`${done[s] && s !== current ? 'done' : ''} ${attention ? 'attention' : ''}`}>
              <span className="j-step" aria-hidden="true">{done[s] && s !== current ? '✓' : i + 1}</span>
              <span className="j-flow-label">{labels[s]}</span>
              {attention && <span className="j-flow-note">{open} need{open === 1 ? 's' : ''} your decision</span>}
            </NavLink>
          )
        })}
      </nav>
    </div>
  )
}

export function errorText(e: unknown): string {
  return e instanceof ApiError ? e.body.message : e instanceof Error ? e.message : 'Something went wrong.'
}

export function ErrorText({ error }: { error: unknown }) {
  if (!error) return null
  return <p className="j-error" role="alert">{errorText(error)}</p>
}

/** Tender page/clause references that open the page with the quotation highlighted. */
export interface SourceRef { page?: number; clause?: string | null; excerpt?: string | null }
export function useSourceDrawer() {
  const { data } = useJourney()
  const [ref, setRef] = useState<{ page: number; quote?: string } | null>(null)
  const open = useCallback((r: SourceRef) => { if (r.page) setRef({ page: r.page, quote: r.excerpt ?? undefined }) }, [])
  const drawer: ReactNode = ref ? <PageViewer pid={data.project.id} page={ref.page} quote={ref.quote} onClose={() => setRef(null)} onGo={(p) => setRef({ page: p })} /> : null
  return { open, drawer }
}

export function SourceLinks({ refs, open, max = 2 }: { refs: SourceRef[]; open: (r: SourceRef) => void; max?: number }) {
  const seen = new Set<string>()
  const list = refs.filter((r) => r.page).filter((r) => { const k = `${r.page}|${r.clause ?? ''}`; if (seen.has(k)) return false; seen.add(k); return true }).slice(0, max)
  if (!list.length) return null
  return (
    <span className="j-sources">
      {list.map((r, i) => (
        <button key={i} type="button" className="j-source" onClick={() => open(r)} title="Open the tender page with this passage highlighted">
          Page {r.page}{r.clause ? ` · clause ${r.clause}` : ''}</button>))}
    </span>
  )
}
