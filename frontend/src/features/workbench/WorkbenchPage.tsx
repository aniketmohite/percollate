import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../../api/client'
import { ErrorBanner, Spinner } from '../../components/ui'
import { CONCEPT_KIND } from '../../lib/format'
import type { SemanticResult, WorkbookIssue, WorkbookSummary } from '../../types/api'
import { AssistantDrawer, useWorkspace } from '../project/ProjectWorkspace'
import { AssistantTab } from './AssistantTab'
import { AssumptionsTab } from './AssumptionsTab'
import { Pill, useJob, WBContext, type WB } from './common'
import { HealthTab } from './HealthTab'
import { InspectorTab } from './InspectorTab'
import { OverviewTab } from './OverviewTab'
import { ToolsTab } from './ToolsTab'

const TABS = [
  { id: 'overview', label: 'Summary' },
  { id: 'assumptions', label: 'Assumptions & mappings' },
  { id: 'health', label: 'Model health' },
  { id: 'tools', label: 'Scenarios & goal seek' },
  { id: 'inspector', label: 'Spreadsheet inspector' },
] as const

const VERIFY: Record<string, { text: string; kind: string }> = {
  verified_against_cache: { text: 'recalculation matches the file', kind: 'ok' },
  recalculated_no_cache: { text: 'recalculated (file had no saved values)', kind: 'ok' },
  recalculated_cache_mismatch: { text: 'recalculation differs from the file', kind: 'warn' },
  acknowledged_unverified: { text: 'differences acknowledged', kind: 'warn' },
}

/** Financial model section of the project workspace (the former model workbench). Everything shown comes from the backend. */
export function ModelSection() {
  const { status, assistantOpen, refresh } = useWorkspace()
  const id = status.project.id
  const [params, setParams] = useSearchParams()
  const sid = params.get('sid') ?? status.workbookId ?? ''
  const tab = params.get('tab') ?? 'overview'
  const [summary, setSummary] = useState<WorkbookSummary | null>(null)
  const [semantic, setSemantic] = useState<SemanticResult | null>(null)
  const [issues, setIssues] = useState<WorkbookIssue[]>([])
  const [issuesTotal, setIssuesTotal] = useState(0)
  const [loadError, setLoadError] = useState<unknown>(null)
  const job = useJob()

  const reload = useCallback(async () => {
    if (!sid) return
    try {
      const w = await api.workbook(id, sid); setSummary(w)
      if (w.status === 'analyzed' || w.status === 'stale') {
        const [iss, sem] = await Promise.all([api.issues(id, sid), api.semantic(id, sid)])
        setIssues(iss.items); setIssuesTotal(iss.total); setSemantic(sem)
      } else { setIssues([]); setIssuesTotal(0); setSemantic(null) }
      setLoadError(null)
    } catch (e) { setLoadError(e) }
  }, [id, sid])
  useEffect(() => { reload() }, [reload])

  const goTo = useCallback((t: string, extra: Record<string, string> = {}) => {
    const q = new URLSearchParams({ tab: t, ...extra }); if (params.get('sid')) q.set('sid', params.get('sid')!); if (params.get('assistant')) q.set('assistant', '1')
    setParams(q); window.scrollTo({ top: 0 })
  }, [params, setParams])

  const ctx: WB = useMemo(() => {
    const mappings = summary?.mappings ?? { inputs: {}, outputs: {} }
    const names: Record<string, string> = {}; const kinds: Record<string, { kind: string; unit: string | null }> = {}
    for (const e of [...Object.values(mappings.inputs ?? {}), ...Object.values(mappings.outputs ?? {})]) if (e.label) names[e.cell] = e.label
    // Display kinds come only from identified concepts. A cell whose stored value needed normalisation (e.g. 9.25 meaning 9.25%)
    // is left unformatted, so a scenario value typed in the cell's own convention is never shown with a different meaning.
    for (const c of Object.values(semantic?.concepts ?? {})) if (c.selected && (c.status === 'confirmed' || c.status === 'auto_resolved')) {
      names[c.selected.cell] = c.name
      if (CONCEPT_KIND[c.concept] && c.selected.normalized?.status !== 'applied') kinds[c.selected.cell] = { kind: CONCEPT_KIND[c.concept], unit: c.selected.unit_text ?? null }
    }
    return { pid: id, sid, summary, semantic, issues, issuesTotal, reload: async () => { await reload(); await refresh() }, goTo, mappings, nameOf: (cell: string) => names[cell] ?? '', kindOf: (cell: string) => kinds[cell] }
  }, [id, sid, summary, semantic, issues, issuesTotal, reload, refresh, goTo])

  if (!sid) return (
    <section className="card next-step"><h2 className="section-title">Financial model</h2>
      <p className="muted">No financial model has been uploaded.</p><Link className="btn primary" to={`/projects/${id}/files`}>Upload the financial model</Link></section>
  )
  const entry = status.project.sources.find((s) => s.document.id.replace(/-/g, '') === sid.replace(/-/g, ''))
  const analysed = summary && summary.status !== 'not_analyzed'
  const canCalc = !!summary && summary.calculation.eligible && summary.calculation.engine_available && summary.status === 'analyzed'
  const semStale = semantic?.status === 'stale'
  const v = summary?.baseline ? VERIFY[summary.baseline.display_verification] : null
  const after = async () => { await reload(); await refresh() }

  return (
    <WBContext.Provider value={ctx}>
      <section className="card section-head">
        <div className="row wrap">
          <div>
            <h2 className="section-title">Financial model</h2>
            <div className="small muted">{entry?.document.original_filename ?? 'Workbook'}{entry && !entry.active ? ' (replaced version)' : ''}
              {summary && <> · <Pill kind={summary.status === 'analyzed' ? 'ok' : summary.status === 'stale' ? 'bad' : 'neutral'}>{summary.status === 'analyzed' ? 'analysed' : summary.status.replace('_', ' ')}</Pill></>}
              {v && <> <Pill kind={v.kind}>{v.text}</Pill></>}
              {semantic?.status === 'analyzed' && <> <Pill kind="ok">concepts identified</Pill></>}</div>
          </div>
          <span className="spacer" />
          {summary && <div className="row">
            <button className="btn secondary" disabled={!!job.busy || !summary.calculation.active_version}
                    onClick={() => job.start('analysis', () => api.analyse(id, sid), after)}>
              {job.busy === 'analysis' ? 'Analysing…' : analysed ? 'Re-analyse workbook' : 'Analyse workbook'}
            </button>
            <button className="btn secondary" disabled={!!job.busy || !canCalc} title={canCalc ? 'Recalculate a copy of the workbook' : 'Needs analysis, an eligible workbook and the calculation engine'}
                    onClick={() => job.start('baseline', () => api.baseline(id, sid), after)}>
              {job.busy === 'baseline' ? 'Recalculating…' : 'Recalculate baseline'}
            </button>
            <button className="btn primary" disabled={!!job.busy || summary.status !== 'analyzed'}
                    onClick={() => job.start('semantic', () => api.startSemantic(id, sid, semantic?.status === 'analyzed' || semStale), after)}>
              {job.busy === 'semantic' ? 'Identifying…' : semantic?.status === 'analyzed' ? 'Re-identify model concepts' : 'Identify model concepts'}
            </button>
          </div>}
        </div>
        {job.busy && <p className="small muted" role="status"><span className="spinner" /> {job.busy === 'analysis' ? 'Reading the workbook structure, formulas and dependencies…' : job.busy === 'baseline' ? 'Recalculating a copy of the workbook…' : 'Identifying the model’s inputs and results…'}</p>}
        <ErrorBanner error={job.error} />
        <ErrorBanner error={loadError} />
        {summary?.status === 'stale' && <div className="banner error">This workbook version has been replaced. Results here belong to the old version; calculations are disabled.</div>}
      </section>
      {!summary && !loadError && <Spinner />}
      {summary && <>
        <nav className="tabs" role="tablist">
          {TABS.map((t) => (
            <button key={t.id} role="tab" aria-selected={tab === t.id} className={`tab ${tab === t.id ? 'active' : ''}`}
                    onClick={() => goTo(t.id)} disabled={!analysed && t.id !== 'overview'}>{t.label}</button>
          ))}
        </nav>
        <div className="tab-body" role="tabpanel">
          {(tab === 'overview' || tab === 'assistant') && <OverviewTab />}
          {analysed && tab === 'inspector' && <InspectorTab />}
          {analysed && tab === 'assumptions' && <AssumptionsTab />}
          {analysed && tab === 'health' && <HealthTab />}
          {analysed && tab === 'tools' && <ToolsTab canCalc={canCalc} />}
        </div>
      </>}
      {assistantOpen && <AssistantDrawer>{analysed ? <AssistantTab /> : <p className="muted small">Analyse the workbook first; the assistant answers from the analysed model.</p>}</AssistantDrawer>}
    </WBContext.Provider>
  )
}
