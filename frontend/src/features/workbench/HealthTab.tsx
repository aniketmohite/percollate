import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../../api/client'
import { ErrorBanner } from '../../components/ui'
import type { CorrectionGroup, WorkbookIssue } from '../../types/api'
import { CellLink, CellSelect, fmt, mappedOptions, Pill, statusKind, useJob, useWB, Val } from './common'

type PatchDraft = { cell: string; kind: 'value' | 'formula'; proposed: string; expected_original: string | number | null; note?: string }

function refsOf(i: WorkbookIssue) { return i.references.filter((r) => r.sheet && r.cell).map((r) => `${r.sheet}!${r.cell}`) }
function kindOf(i: WorkbookIssue) {
  if (i.category.startsWith('methodology.')) return 'Methodology (needs business review)'
  if (i.category === 'model_health.outdated_note') return 'Notes and labels'
  return i.issue_class === 'confirmed_defect' ? 'Structural defects (provable)' : 'Suspected issues (needs judgement)'
}
/** Readable names for finding categories (ids from backend app/workbook/health.py and app/semantic/methodology.py). */
const CATEGORY: Record<string, string> = {
  'model_health.formula_errors': 'Formula error', 'model_health.disconnected_assumption': 'Input not used by any result',
  'model_health.formula_pattern': 'Break in a formula series', 'model_health.pattern_break': 'Break in a formula series',
  'model_health.calculation_range': 'Calculation range', 'model_health.units_percent': 'Percentage units',
  'model_health.competing_assumption': 'Competing assumption', 'model_health.circular_reference': 'Circular reference',
  'model_health.external_reference': 'Link to another file', 'model_health.outdated_note': 'Outdated note or label',
  'methodology.assumption_not_used': 'Assumption not used', 'methodology.conflicting_definition': 'Conflicting definitions',
  'methodology.equity_debt_service': 'Equity cash flow and debt service', 'methodology.irr_source': 'Source of the IRR',
  'methodology.opex_missing': 'Operating costs missing', 'methodology.period_mismatch': 'Period mismatch',
  'methodology.project_cf_financing': 'Financing in the project cash flow',
}
const categoryName = (c: string) => CATEGORY[c] ?? c.replace(/^[a-z_]+\./, '').replace(/_/g, ' ')
const ORDER = ['Structural defects (provable)', 'Suspected issues (needs judgement)', 'Methodology (needs business review)', 'Notes and labels']
const SEV = ['critical', 'high', 'medium', 'low', 'info']

/** Health review: confirmed vs suspected findings with evidence; grouped, atomic correction proposals that only a human approves. */
export function HealthTab() {
  const { issues, issuesTotal, summary } = useWB()
  const capped = issues.filter((i) => typeof i.evidence?.not_listed === 'number')
  const [params] = useSearchParams()
  const focus = params.get('issue')
  const [picked, setPicked] = useState<string[]>(focus ? [focus] : [])
  const groups = useMemo(() => {
    const m: Record<string, WorkbookIssue[]> = {}
    for (const i of issues) (m[kindOf(i)] ??= []).push(i)
    for (const k in m) m[k].sort((a, b) => SEV.indexOf(a.severity) - SEV.indexOf(b.severity))
    return m
  }, [issues])
  useEffect(() => { if (focus) document.getElementById(`issue-${focus}`)?.scrollIntoView({ block: 'center' }) }, [focus])
  const toggle = (id: string) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]))

  return (
    <div className="stack">
      <CorrectionGroups groups={summary?.correction_groups ?? []} />
      <GroupBuilder issueIds={picked} onDone={() => setPicked([])} />
      {(capped.length > 0 || issuesTotal > issues.length) && (
        <div className="banner warn" data-testid="findings-truncated">
          Not every finding is listed.
          {issuesTotal > issues.length && <> Showing the first {issues.length} of {issuesTotal} findings.</>}
          {capped.length > 0 && <> {capped.reduce((n, i) => n + Number(i.evidence.not_listed), 0).toLocaleString()} further repetitions of {capped.length} kind{capped.length > 1 ? 's' : ''} of finding were not recorded (at most {capped[0].evidence.listed} are kept per kind).</>}
          {' '}Fix the listed ones and re-analyse to see what remains.
        </div>
      )}
      {issues.length === 0 && <section className="card"><p className="muted">No findings.</p></section>}
      {ORDER.filter((k) => groups[k]?.length).map((k) => (
        <section className="card" key={k}>
          <h3>{k} <span className="muted small">({groups[k].length})</span></h3>
          {k.startsWith('Methodology') && <p className="small muted">Heuristic review of modelling choices. These are not errors until a reviewer decides; the model may be intentionally built this way.</p>}
          <ul className="issues">{groups[k].map((i) => (
            <li key={i.id} id={`issue-${i.id}`} className={`issue ${i.severity} ${focus === i.id ? 'focus' : ''}`} data-testid="finding">
              <div className="row wrap">
                <input type="checkbox" checked={picked.includes(i.id)} onChange={() => toggle(i.id)} aria-label="Include in correction group" />
                <Pill>{i.severity}</Pill>
                <Pill kind={i.issue_class === 'confirmed_defect' ? 'bad' : 'warn'}>{i.issue_class === 'confirmed_defect' ? 'confirmed defect' : 'suspected'}</Pill>
                <span className="small" title={i.category}>{categoryName(i.category)}</span>
                {refsOf(i).slice(0, 4).map((r) => <CellLink key={r} cell={r} />)}
              </div>
              <div>{i.description}</div>
              {i.impact && <div className="small"><strong>Impact:</strong> {i.impact}</div>}
              {i.suggested_resolution && <div className="small"><strong>Suggested:</strong> {i.suggested_resolution}</div>}
              {i.evidence?.expected_formula && <div className="small">Series pattern here would be <code>{i.evidence.expected_formula}</code></div>}
              <details className="small"><summary>Evidence</summary><pre className="evidence untrusted">{JSON.stringify(i.evidence, null, 2)}</pre></details>
            </li>
          ))}</ul>
        </section>
      ))}
    </div>
  )
}

function GroupBuilder({ issueIds, onDone }: { issueIds: string[]; onDone: () => void }) {
  const { pid, sid, issues, reload } = useWB()
  const [title, setTitle] = useState('')
  const [explanation, setExplanation] = useState('')
  const [patches, setPatches] = useState<PatchDraft[]>([])
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function current(cell: string): Promise<{ v: string | number | null; isFormula: boolean } | null> {
    const i = cell.lastIndexOf('!'); if (i < 1) return null
    const sheet = cell.slice(0, i).replace(/^'|'$/g, ''); const addr = cell.slice(i + 1).replace(/\$/g, '').toUpperCase()
    const r = await api.cells(pid, sid, sheet, `${addr}:${addr}`)
    const rec = r.cells[0]; if (!rec) return { v: null, isFormula: false }
    return rec.f ? { v: rec.f, isFormula: true } : { v: rec.v as number | string, isFormula: false }
  }

  // Pre-fill one patch per selected finding that carries a concrete structural fix (series pattern).
  useEffect(() => {
    let live = true
    const sel = issues.filter((i) => issueIds.includes(i.id))
    Promise.all(sel.filter((i) => i.evidence?.expected_formula && refsOf(i).length === 1).map(async (i) => {
      const cell = refsOf(i)[0]; const cur = await current(cell).catch(() => null)
      return { cell, kind: 'formula' as const, proposed: String(i.evidence.expected_formula), expected_original: cur?.v ?? null, note: i.description }
    })).then((ps) => { if (live) setPatches((old) => [...old.filter((p) => !p.note), ...ps]) })
    if (sel.length && !title) setTitle(sel.length === 1 ? `Fix: ${sel[0].description.slice(0, 120)}` : `Fix ${sel.length} related findings`)
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [issueIds.join(',')])

  async function setCell(idx: number, cell: string) {
    const cur = await current(cell).catch(() => null)
    setPatches((ps) => ps.map((p, i) => (i === idx ? { ...p, cell, expected_original: cur?.v ?? null, kind: cur?.isFormula ? 'formula' : p.kind } : p)))
  }

  async function submit() {
    setBusy(true); setError(null)
    try {
      await api.proposeGroup(pid, sid, {
        title, explanation, issue_ids: issueIds,
        patches: patches.map((p) => ({ cell: p.cell, kind: p.kind, expected_original: p.expected_original as number | string,
          proposed: p.kind === 'value' && p.proposed.trim() !== '' && !isNaN(Number(p.proposed)) ? Number(p.proposed) : p.proposed })),
      })
      setPatches([]); setTitle(''); setExplanation(''); onDone(); await reload()
    } catch (e) { setError(e) } finally { setBusy(false) }
  }

  const open = issueIds.length > 0 || patches.length > 0
  return (
    <section className="card">
      <div className="row"><h3>Propose a correction group</h3><span className="spacer" />
        {!open && <button className="btn secondary" onClick={() => setPatches([{ cell: '', kind: 'formula', proposed: '', expected_original: null }])}>New group</button>}</div>
      {!open ? <p className="small muted">Tick findings below to pre-fill fixes, or start an empty group. A group is validated and applied all-or-nothing, and only after you approve it.</p> : (
        <div className="stack">
          <input placeholder="Title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
          <textarea placeholder="Why these changes belong together" value={explanation} maxLength={4000} onChange={(e) => setExplanation(e.target.value)} rows={2} />
          <table className="grid-table">
            <thead><tr><th>Cell</th><th>Kind</th><th>Current (precondition)</th><th>Proposed</th><th /></tr></thead>
            <tbody>{patches.map((p, i) => (
              <tr key={i}>
                <td><input className="mono" value={p.cell} placeholder="Sheet!A1" onChange={(e) => setPatches((ps) => ps.map((x, j) => (j === i ? { ...x, cell: e.target.value } : x)))} onBlur={(e) => setCell(i, e.target.value.trim())} /></td>
                <td><select value={p.kind} onChange={(e) => setPatches((ps) => ps.map((x, j) => (j === i ? { ...x, kind: e.target.value as 'value' | 'formula' } : x)))}><option value="formula">formula</option><option value="value">value</option></select></td>
                <td className="mono small">{p.expected_original === null ? <span className="muted">enter a cell</span> : fmt(p.expected_original)}</td>
                <td><input className="mono" value={p.proposed} placeholder={p.kind === 'formula' ? '=…' : 'number'} onChange={(e) => setPatches((ps) => ps.map((x, j) => (j === i ? { ...x, proposed: e.target.value } : x)))} /></td>
                <td><button className="btn ghost" onClick={() => setPatches((ps) => ps.filter((_, j) => j !== i))}>Remove</button></td>
              </tr>
            ))}</tbody>
          </table>
          <div className="row">
            <button className="btn ghost" onClick={() => setPatches((ps) => [...ps, { cell: '', kind: 'formula', proposed: '', expected_original: null }])}>Add patch</button>
            <span className="spacer" />
            <button className="btn ghost" onClick={() => { setPatches([]); setTitle(''); setExplanation(''); onDone() }}>Discard</button>
            <button className="btn primary" disabled={busy || title.length < 3 || explanation.length < 3 || !patches.length || patches.some((p) => !p.cell || p.proposed === '' || p.expected_original === null)} onClick={submit}>
              {busy ? 'Validating…' : 'Propose group (not applied)'}
            </button>
          </div>
          <ErrorBanner error={error} />
          {(error as any)?.body?.details?.errors && <ul className="small">{(error as any).body.details.errors.map((x: any) => <li key={x.index}>{x.cell}: {x.error}</li>)}</ul>}
        </div>
      )}
    </section>
  )
}

function CorrectionGroups({ groups }: { groups: CorrectionGroup[] }) {
  if (!groups.length) return null
  const order = ['proposed', 'approved', 'rejected', 'revoked']
  return (
    <section className="card">
      <h3>Correction groups</h3>
      <p className="small muted">The original workbook is never modified. Approved groups are applied to calculation copies in the “corrected” view.</p>
      {[...groups].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status)).map((g) => <GroupCard key={g.group_id} g={g} />)}
    </section>
  )
}

function GroupCard({ g }: { g: CorrectionGroup }) {
  const { pid, sid, reload, mappings, summary, nameOf } = useWB()
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const outs = mappedOptions(mappings, 'outputs', nameOf)
  const [outCell, setOutCell] = useState(outs[0]?.cell ?? '')
  const job = useJob()
  async function decide(d: 'approve' | 'reject' | 'revoke') {
    setBusy(true); setError(null)
    try { await api.decideGroup(pid, sid, g.group_id, d); await reload() } catch (e) { setError(e) } finally { setBusy(false) }
  }
  const impact = job.run?.results?.impact as Record<string, { original: unknown; corrected: unknown; delta: number | null }> | undefined
  const canCalc = !!summary?.calculation.engine_available && !!summary?.baseline
  return (
    <div className={`group ${g.status}`} data-testid="correction-group">
      <div className="row wrap">
        <strong>{g.title}</strong>
        <Pill kind={statusKind(g.status)}>{g.status}</Pill>
        <Pill kind={g.proposed_via.kind === 'agent' ? 'warn' : 'neutral'}>proposed by {g.proposed_via.kind === 'agent' ? 'AI assistant' : 'user'}</Pill>
        <span className="small muted">{g.patches.length} patch(es) · {new Date(g.created_at).toLocaleString()}</span>
      </div>
      <p className="small">{g.explanation}</p>
      <table className="grid-table"><thead><tr><th>Cell</th><th>Original</th><th>Proposed</th><th>Applied</th></tr></thead>
        <tbody>{g.patches.map((it) => (
          <tr key={it.patch.id}><td><CellLink cell={`${it.patch.reference.sheet}!${it.patch.reference.cell}`} /></td>
            <td className="mono small">{fmt(it.patch.original)}</td><td className="mono small">{fmt(it.patch.proposed)}</td><td>{it.patch.applied ? 'yes' : 'no'}</td></tr>
        ))}</tbody></table>
      <div className="row wrap">
        {g.status === 'proposed' && <>
          <button className="btn primary" disabled={busy} onClick={() => decide('approve')}>Approve whole group</button>
          <button className="btn ghost" disabled={busy} onClick={() => decide('reject')}>Reject</button>
        </>}
        {g.status === 'approved' && <button className="btn ghost" disabled={busy} onClick={() => decide('revoke')}>Revoke approval</button>}
        {(g.status === 'proposed' || g.status === 'approved') && canCalc && <>
          <span className="spacer" />
          <CellSelect value={outCell} onChange={setOutCell} options={outs} placeholder="Output cell" id={`pv-${g.group_id}`} />
          <button className="btn secondary" disabled={!!job.busy || !outCell} onClick={() => job.start('preview', () => api.previewGroup(pid, sid, g.group_id, [outCell]))}>
            {job.busy ? 'Calculating…' : 'Preview impact'}
          </button>
        </>}
      </div>
      <ErrorBanner error={error ?? job.error} />
      {impact && (
        <table className="grid-table result"><thead><tr><th>Output</th><th>Original</th><th>With this group</th><th>Δ</th></tr></thead>
          <tbody>{Object.entries(impact).map(([k, v]) => (
            <tr key={k}><td><CellLink cell={k} named /></td><td className="num"><Val cell={k} v={v.original} /></td>
              <td className="num"><strong><Val cell={k} v={v.corrected} /></strong></td>
              <td className="num">{v.delta === null ? '–' : <Val cell={k} v={v.delta} delta />}</td></tr>
          ))}</tbody>
          <caption className="small muted">Fresh recalculations on isolated copies{g.status === 'proposed' ? ' - preview only, nothing approved' : ''}.</caption>
        </table>
      )}
    </div>
  )
}
