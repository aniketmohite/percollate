import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import type { ConceptMapping } from '../../types/api'
import { CONCEPT_KIND, conceptValue } from '../../lib/format'
import { CellLink, fmt, Pill, PROVENANCE, STATUS_TEXT, statusKind, useWB } from './common'

const VERIFICATION_TEXT: Record<string, string> = {
  verified_against_cache: 'Recalculated values match the values saved in the file.',
  recalculated_no_cache: 'Recalculated; the file has no saved values to compare against.',
  recalculated_cache_mismatch: 'Recalculated values differ from the saved values: review needed.',
  acknowledged_unverified: 'Differences acknowledged: still unverified.',
  not_computable: 'Could not be calculated.',
}

export function OverviewTab() {
  const { pid, sid, summary, semantic, issues, goTo, reload } = useWB()
  const [fresh, setFresh] = useState<Record<string, { fresh: unknown; verification: string | null }>>({})
  const concepts = Object.values(semantic?.concepts ?? {})
  const outputs = concepts.filter((c) => c.role === 'output' && c.selected)
  const inputs = concepts.filter((c) => c.role === 'input' && c.selected)
  const pending = concepts.filter((c) => c.status === 'needs_confirmation')

  useEffect(() => {
    const cells = outputs.map((c) => c.selected!.cell)
    if (!summary?.baseline || !cells.length) return
    api.baselineValues(pid, sid, cells).then((r) => setFresh(Object.fromEntries(r.values.map((v) => [v.cell, v])))).catch(() => setFresh({}))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid, sid, summary?.baseline?.verification, semantic?.run_id, outputs.length])

  if (!summary) return null
  if (summary.status === 'not_analyzed') {
    return <section className="card"><p>This workbook has not been analysed yet. <strong>Analyse workbook</strong> reads its structure (formulas, dependencies, health checks) without changing the file.</p></section>
  }
  const t = summary.summary?.totals
  const b = summary.baseline
  const defects = issues.filter((i) => i.issue_class === 'confirmed_defect').length

  return (
    <div className="stack">
      <section className="card">
        {t && (
          <div className="stats">
            <div><strong>{t.sheets}</strong><span>worksheets ({t.hidden_sheets} hidden)</span></div>
            <div><strong>{t.formula_cells.toLocaleString()}</strong><span>formulas</span></div>
            <div><strong>{t.formulas_with_saved_value.toLocaleString()}</strong><span>with saved values</span></div>
            <div><strong>{defects}</strong><span>structural defects</span></div>
            <div><strong>{issues.length - defects}</strong><span>items to review</span></div>
            <div><strong>{summary.summary?.coverage.status}</strong><span>dependency coverage</span></div>
          </div>
        )}
        {summary.summary?.coverage.reasons.map((r) => <p key={r} className="small muted">Coverage note: {r}</p>)}
        {b ? (
          <div className={`banner ${b.display_verification === 'verified_against_cache' ? 'ok' : 'warn'}`}>
            {VERIFICATION_TEXT[b.display_verification] ?? b.display_verification}
            {b.counts?.fresh_errors ? ` ${b.counts.fresh_errors} cells evaluate to errors.` : ''}
            {b.verification === 'recalculated_cache_mismatch' && !b.acknowledged && (
              <button className="btn link" onClick={async () => { await api.acknowledge(pid, sid); reload() }}>Acknowledge {b.mismatch_count} differences</button>
            )}
          </div>
        ) : <p className="small muted">No baseline recalculation yet. Values shown are those saved in the file.</p>}
        {b?.engine && <details className="small muted"><summary>Calculation engine</summary><span className="mono">{b.engine}</span></details>}
      </section>

      {!semantic || semantic.status === 'not_analyzed' ? (
        <section className="card notice">
          <h3>Model concepts not identified yet</h3>
          <p className="muted">Run <strong>Identify model concepts</strong> to find the tariff, capacity, IRR and other concepts, with evidence and confidence. Ambiguous ones will be listed for your confirmation.</p>
        </section>
      ) : (
        <>
          <section className="card">
            <h3>What this model is</h3>
            <p>{semantic.overview?.text}</p>
            {semantic.overview_ai?.text && <p><Pill kind="neutral">AI interpretation</Pill> {semantic.overview_ai.text}</p>}
            <p className="small muted">Source: {semantic.overview?.source === 'deterministic' ? 'structural analysis (no AI)' : 'AI interpretation of structural analysis'}
              {semantic.ai_review && !semantic.ai_review.applied && ` · AI review not applied: ${semantic.ai_review.error?.message ?? semantic.ai_review.reason}`}</p>
            <details><summary>Worksheet roles ({semantic.sheet_roles?.length ?? 0})</summary>
            <table className="grid-table">
              <thead><tr><th>Worksheet</th><th>Role</th><th>Evidence</th></tr></thead>
              <tbody>{semantic.sheet_roles?.map((r) => (
                <tr key={r.sheet}><td>{r.sheet} {r.state !== 'visible' && <Pill kind="warn">{r.state}</Pill>}</td><td>{r.role}</td><td className="small muted">{r.evidence.join('; ')}</td></tr>
              ))}</tbody>
            </table>
            </details>
          </section>

          {pending.length > 0 && (
            <section className="card banner-card warn">
              <h3>{pending.length} concept{pending.length > 1 ? 's need' : ' needs'} your confirmation</h3>
              <p className="small">These are not used by any calculation until you choose the right cell.</p>
              <ul>{pending.map((c) => <li key={c.concept}><strong>{c.name}</strong>: {c.alternatives.length} candidate cells ({c.reasons.map((r) => r.replace(/_/g, ' ')).join(', ')})</li>)}</ul>
              <button className="btn primary" onClick={() => goTo('assumptions', { filter: 'attention' })}>Review mappings</button>
            </section>
          )}

          <div className="grid2">
            <section className="card">
              <h3>Key results</h3>
              <ConceptTable rows={outputs} fresh={fresh} />
            </section>
            <section className="card">
              <h3>Key assumptions</h3>
              <ConceptTable rows={inputs} />
            </section>
          </div>
        </>
      )}
    </div>
  )
}

function ConceptTable({ rows, fresh }: { rows: ConceptMapping[]; fresh?: Record<string, { fresh: unknown; verification: string | null }> }) {
  if (!rows.length) return <p className="muted small">None identified.</p>
  return (
    <table className="grid-table concept-table">
      <thead><tr><th>Concept</th><th>Cell</th><th>Value</th><th>Status</th></tr></thead>
      <tbody>{rows.map((c) => {
        const s = c.selected!; const f = fresh?.[s.cell]
        const value = f ? f.fresh : s.value
        const prov = f ? PROVENANCE[f.verification ?? ''] ?? f.verification : PROVENANCE[s.value_provenance] ?? s.value_provenance
        return (
          <tr key={c.concept}>
            <td>{c.name}{s.label && s.label !== c.name && <div className="small muted">“{s.label}”</div>}</td>
            <td><CellLink cell={s.cell} /></td>
            <td className="value-cell"><strong className="num" title={`Exact value: ${String(value)}${s.unit_text ? ' (' + s.unit_text + ')' : ''}`} data-value={String(value)}>
                {conceptValue(CONCEPT_KIND[c.concept], value, s.unit_text, f ? null : s.normalized)}</strong>
              <div className="small muted">{prov}</div>
              {s.normalized?.status === 'applied' && !f && <details className="small muted"><summary>As written in the workbook</summary>
                {fmt(value)}{s.unit_text ? ` ${s.unit_text}` : ''}{s.normalized?.status === 'applied' && <> (read as {fmt(s.normalized.value)}: {s.normalized.transformation})</>}</details>}</td>
            <td><Pill kind={statusKind(c.status)}>{STATUS_TEXT[c.status] ?? c.status}</Pill></td>
          </tr>
        )
      })}</tbody>
    </table>
  )
}
