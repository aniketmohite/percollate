import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../../api/client'
import { ErrorBanner, formatBytes } from '../../components/ui'
import type { Project, SourceCategory, SourceEntry } from '../../types/api'
import { useWorkspace } from './ProjectWorkspace'

const SLOTS: { category: SourceCategory; title: string; hint: string; accept: string; next?: { to: string; label: string } }[] = [
  { category: 'financial_workbook', title: 'Financial model', hint: 'Excel workbook (.xlsx). Macros and external links are never run.', accept: '.xlsx,.xlsm', next: { to: 'model', label: 'Open financial model' } },
  { category: 'tender_document', title: 'Tender document', hint: 'RfS / tender PDF.', accept: '.pdf', next: { to: 'tender', label: 'Open tender analysis' } },
  { category: 'tender_amendment', title: 'Tender amendments', hint: 'Corrigenda / addenda (PDF), optional. Each upload is added; none replaces the tender.', accept: '.pdf' },
  { category: 'auction_data', title: 'Auction history', hint: 'Historical auction results as .xlsx or UTF-8 .csv.', accept: '.xlsx,.csv', next: { to: 'market', label: 'Open market analysis' } },
]

function SourceSlot({ project, slot, onUploaded }: { project: Project; slot: (typeof SLOTS)[number]; onUploaded: () => void }) {
  const [state, setState] = useState<'idle' | 'uploading'>('idle')
  const [error, setError] = useState<unknown>(null)
  const versions = project.sources.filter((s) => s.category === slot.category).sort((a, b) => b.version - a.version)
  const active: SourceEntry | undefined = versions.find((v) => v.active)
  const additive = slot.category === 'tender_amendment'
  const activeCount = versions.filter((v) => v.active).length

  async function onFile(file: File | undefined) {
    if (!file) return
    setState('uploading'); setError(null)
    try { await api.uploadSource(project.id, slot.category, file); onUploaded() } catch (e) { setError(e) } finally { setState('idle') }
  }

  return (
    <section className="card slot">
      <h3>{slot.title}</h3>
      <p className="muted small">{slot.hint}</p>
      {active ? (
        <div className="source">
          <a href={api.downloadUrl(project.id, active.document.id)} className="title">{active.document.original_filename}</a>
          <div className="small muted">v{active.version} · {formatBytes(active.document.size_bytes)} · uploaded {new Date(active.document.uploaded_at).toLocaleString()}
            {additive && activeCount > 1 ? ` · ${activeCount} amendments included` : ''}</div>
          {active.calculation_eligible === false && <div className="small"><span className="pill warn">calculations disabled for this file</span></div>}
          {active.document.issues.map((i) => (
            <div key={i.id} className={`issue ${i.severity}`}><strong>{i.issue_class === 'confirmed_defect' ? 'Issue' : 'Note'}:</strong> {i.description}</div>
          ))}
          <details className="small"><summary>File details</summary>
            <dl className="kv"><dt>Format</dt><dd>{active.document.detected_format.toUpperCase()}</dd>
              <dt>SHA-256</dt><dd className="mono">{active.document.sha256}</dd></dl>
            {!additive && versions.length > 1 && <><p className="muted">{versions.length - 1} earlier version(s) kept unchanged:</p>
              <ul>{versions.filter((v) => !v.active).map((v) => <li key={v.document.id}>v{v.version}: {v.document.original_filename} ({v.document.sha256.slice(0, 12)}…)</li>)}</ul></>}
          </details>
        </div>
      ) : <p className="empty-inline">No file uploaded.</p>}
      <ErrorBanner error={error} />
      <div className="row slot-actions">
        <label className="btn secondary file-btn">
          {state === 'uploading' ? 'Uploading…' : additive ? 'Add amendment' : active ? 'Replace with new version' : 'Upload file'}
          <input type="file" accept={slot.accept} disabled={state === 'uploading'} onChange={(e) => { onFile(e.target.files?.[0]); e.target.value = '' }} hidden />
        </label>
        {active && slot.next && <Link className="btn ghost" to={`/projects/${project.id}/details/${slot.next.to}`}>{slot.next.label} →</Link>}
      </div>
    </section>
  )
}

export function DocumentsPage() {
  const { status, refresh } = useWorkspace()
  const project = status.project
  const nav = useNavigate()
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(project.name)
  const [error, setError] = useState<unknown>(null)
  async function rename() { try { await api.renameProject(project.id, name); setEditing(false); await refresh() } catch (e) { setError(e) } }
  async function remove() {
    if (!window.confirm('Delete this project and all its uploaded files? This cannot be undone.')) return
    try { await api.deleteProject(project.id); nav('/projects') } catch (e) { setError(e) }
  }
  return (
    <div className="stack">
      <section className="card">
        <div className="row"><h2 className="section-title">Documents</h2><span className="spacer" />
          {editing ? <><input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} style={{ maxWidth: 320 }} />
            <button className="btn primary" onClick={rename} disabled={!name.trim()}>Save</button><button className="btn ghost" onClick={() => setEditing(false)}>Cancel</button></>
            : <button className="btn ghost" onClick={() => setEditing(true)}>Rename project</button>}
          <button className="btn danger" onClick={remove}>Delete project</button></div>
        <p className="muted small">Upload the financial model, the tender and the auction history. Originals are stored unchanged; a replacement is kept as a new version and makes earlier analyses of that document outdated.</p>
        <ErrorBanner error={error} />
      </section>
      <div className="grid-slots">{SLOTS.map((s) => <SourceSlot key={s.category} project={project} slot={s} onUploaded={refresh} />)}</div>
    </div>
  )
}
