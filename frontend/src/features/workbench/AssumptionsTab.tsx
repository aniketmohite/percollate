import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../../api/client'
import { ErrorBanner } from '../../components/ui'
import type { Candidate, ConceptMapping } from '../../types/api'
import { CellLink, fmt, Pill, PROVENANCE, STATUS_TEXT, statusKind, useWB } from './common'

const ROLE_TITLE = { input: 'Assumptions (inputs)', output: 'Results (outputs)', series: 'Time series' } as const

/** Concept mappings with evidence, confidence and explicit user controls. Only confirmed / identified mappings drive calculations. */
export function AssumptionsTab() {
  const { semantic, reload } = useWB()
  const [params, setParams] = useSearchParams()
  const filter = params.get('filter') ?? 'all'
  const [touched, setTouched] = useState<string[]>([])            // decided in this view: stay visible under the current filter
  if (!semantic || semantic.status === 'not_analyzed') {
    return <section className="card notice"><p>Run <strong>Identify model concepts</strong> first.</p></section>
  }
  const all = Object.values(semantic.concepts ?? {})
  const shown = all.filter((c) => filter === 'all' || touched.includes(c.concept) || (filter === 'attention' ? c.status === 'needs_confirmation' : filter === 'found' ? c.status !== 'not_found' : true))
  const counts = all.reduce<Record<string, number>>((a, c) => ({ ...a, [c.status]: (a[c.status] ?? 0) + 1 }), {})
  return (
    <div className="stack">
      {semantic.status === 'stale' && <div className="banner error">These mappings belong to a replaced workbook version.</div>}
      <section className="card">
        <div className="row wrap">
          {(['all', 'attention', 'found'] as const).map((f) => (
            <button key={f} className={`btn ${filter === f ? 'primary' : 'ghost'}`} onClick={() => { setTouched([]); setParams({ tab: 'assumptions', filter: f }) }}>
              {f === 'all' ? `All (${all.length})` : f === 'attention' ? `Needs confirmation (${counts.needs_confirmation ?? 0})` : 'Found only'}
            </button>
          ))}
          <span className="spacer" />
          <span className="small muted">{Object.entries(counts).map(([k, v]) => `${v} ${STATUS_TEXT[k] ?? k}`).join(' · ')}</span>
        </div>
        <p className="small muted">“Identified” = strong, unambiguous structural evidence. “Needs confirmation” = several plausible cells or weak evidence: nothing uses it until you choose.
          AI review {semantic.ai_review?.applied ? `was applied (${semantic.ai_review.model ?? 'model'}); it can only add doubt, never auto-confirm.` : 'was not applied.'}</p>
      </section>
      {(['input', 'output', 'series'] as const).map((role) => {
        const rows = shown.filter((c) => c.role === role)
        return rows.length ? (
          <section className="card" key={role}>
            <h3>{ROLE_TITLE[role]}</h3>
            <div className="concepts">{rows.map((c) => <ConceptRow key={c.concept} c={c} onChange={async () => { setTouched((t) => [...t, c.concept]); await reload() }} />)}</div>
          </section>
        ) : null
      })}
      {(semantic.custom_concepts?.length ?? 0) > 0 && (
        <section className="card">
          <h3>Other labelled inputs (not in the concept catalog)</h3>
          <table className="grid-table"><tbody>{semantic.custom_concepts!.slice(0, 40).map((x) => (
            <tr key={x.cell}><td>{x.label}</td><td><CellLink cell={x.cell} /></td><td className="num">{fmt(x.value)} <span className="small muted">{x.unit_text}</span></td><td className="small muted">{x.dependents} dependents</td></tr>
          ))}</tbody></table>
        </section>
      )}
    </div>
  )
}

function ConceptRow({ c, onChange }: { c: ConceptMapping; onChange: () => Promise<void> }) {
  const { pid, sid } = useWB()
  const [open, setOpen] = useState(c.status === 'needs_confirmation')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [custom, setCustom] = useState('')
  const sel = c.selected ?? null
  async function act(action: 'confirm' | 'reject' | 'not_present' | 'reset', cell?: string) {
    setBusy(true); setError(null)
    try { await api.decideConcept(pid, sid, c.concept, action, cell); await onChange() } catch (e) { setError(e) } finally { setBusy(false) }
  }
  return (
    <div className={`concept ${c.status}`} data-testid={`concept-${c.concept}`}>
      <div className="concept-head" onClick={() => setOpen(!open)}>
        <strong>{c.name}</strong>
        <Pill kind={statusKind(c.status)}>{STATUS_TEXT[c.status] ?? c.status}</Pill>
        {sel ? <span><CellLink cell={sel.cell} /> = {fmt(sel.value)} {sel.unit_text && <span className="small muted">{sel.unit_text}</span>}</span>
          : c.recommended ? <span className="small muted">best candidate <span className="mono">{c.recommended.cell}</span></span> : <span className="small muted">no candidate</span>}
        <span className="spacer" />
        <span className="small muted">{open ? '▾' : '▸'} evidence</span>
      </div>
      {open && (
        <div className="concept-body">
          <ul className="small">{c.reasons.map((r, i) => <li key={i}>{r.replace(/_/g, ' ')}</li>)}{c.relationships?.map((r, i) => <li key={`r${i}`} className="muted">{r}</li>)}</ul>
          {c.ai_opinion && <p className="small"><Pill kind="neutral">AI interpretation</Pill> {c.ai_opinion.choice ? <>suggests <span className="mono">{c.ai_opinion.choice}</span>: </> : null}{c.ai_opinion.reason}</p>}
          {c.alternatives.length > 0 && (
            <table className="grid-table candidates">
              <thead><tr><th>Candidate</th><th>Label / context</th><th>Value</th><th>Score</th><th>Evidence</th><th /></tr></thead>
              <tbody>{c.alternatives.map((a) => <CandidateRow key={a.cell} a={a} chosen={sel?.cell === a.cell} busy={busy} onUse={() => act('confirm', a.cell)} />)}</tbody>
            </table>
          )}
          {(c.rejected_candidates?.length ?? 0) > 0 && (
            <details className="small"><summary>{c.rejected_candidates!.length} rejected candidate(s)</summary><ul>{c.rejected_candidates!.map((r, i) => <li key={i}>{r}</li>)}</ul></details>
          )}
          <div className="row wrap">
            <input className="mono" placeholder="Other cell, e.g. Sheet1!B4" value={custom} onChange={(e) => setCustom(e.target.value.trim())} />
            <button className="btn secondary" disabled={busy || !custom} onClick={() => act('confirm', custom)}>Use this cell</button>
            {sel && c.status !== 'confirmed' && <button className="btn primary" disabled={busy} onClick={() => act('confirm', sel.cell)}>Confirm {sel.cell}</button>}
            {c.status !== 'rejected' && c.status !== 'not_found' && <button className="btn ghost" disabled={busy} onClick={() => act('reject')}>Reject mapping</button>}
            {c.status !== 'not_present' && <button className="btn ghost" disabled={busy} onClick={() => act('not_present')}>Not in this model</button>}
            {['confirmed', 'rejected', 'not_present'].includes(c.status) && <button className="btn ghost" disabled={busy} onClick={() => act('reset')}>Reset decision</button>}
          </div>
          <ErrorBanner error={error} />
        </div>
      )}
    </div>
  )
}

function CandidateRow({ a, chosen, busy, onUse }: { a: Candidate; chosen: boolean; busy: boolean; onUse: () => void }) {
  return (
    <tr className={chosen ? 'chosen' : ''}>
      <td><CellLink cell={a.cell} />{a.flags.length > 0 && <div>{a.flags.map((f) => <Pill key={f} kind="warn">{f.replace(/_/g, ' ')}</Pill>)}</div>}</td>
      <td>{a.label ?? '–'}{a.headers.length > 0 && <div className="small muted">{a.headers.join(' / ')}</div>}{a.formula && <div className="mono small">{a.formula}</div>}</td>
      <td className="num">{fmt(a.value)} {a.unit_text && <span className="small muted">{a.unit_text}</span>}
        {a.normalized?.status === 'applied' && <div className="small muted">= {fmt(a.normalized.value)} after /100</div>}
        {a.normalized?.status === 'proposed' && <div className="small warn-text">unit convention unclear</div>}
        <div className="small muted">{PROVENANCE[a.value_provenance] ?? a.value_provenance}</div></td>
      <td className="num">{a.score.toFixed(2)}</td>
      <td className="small">{a.evidence.join('; ')}</td>
      <td>{chosen ? <Pill kind="ok">selected</Pill> : <button className="btn secondary" disabled={busy} onClick={onUse}>Use</button>}</td>
    </tr>
  )
}
