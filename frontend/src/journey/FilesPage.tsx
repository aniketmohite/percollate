import { useState, type DragEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { formatBytes } from '../components/ui'
import type { SourceCategory, SourceEntry } from '../types/api'
import { openBlocking, reviewDecisions } from './decisions'
import { ErrorText } from './ProjectJourney'
import { deleteErrorText, startOver } from './projectActions'
import { useJourney, type Step, type StepId } from './state'

interface Slot { category: SourceCategory; step: StepId; n: number; title: string; purpose: string; accept: string; kind: string }
const SLOTS: Slot[] = [
  { category: 'tender_document', step: 'tender', n: 1, title: 'Tender PDF', purpose: 'Rules, eligibility, timelines and guarantees', accept: '.pdf', kind: 'PDF' },
  { category: 'financial_workbook', step: 'model', n: 2, title: 'Financial model', purpose: 'Inputs, formulas, outputs and assumptions', accept: '.xlsx,.xlsm', kind: 'Excel workbook (.xlsx)' },
  { category: 'auction_data', step: 'market', n: 3, title: 'Auction history', purpose: 'Previous bids, awards and tariffs', accept: '.xlsx,.csv', kind: 'Excel (.xlsx) or CSV' },
]

/** Screen 2: the three files. Each analysis starts on its own as soon as its file is present; originals are never changed. */
export function FilesPage() {
  const { data, steps, allReady, simulating } = useJourney()
  const missing = SLOTS.filter((s) => steps[s.step].state === 'no_file').length
  const failed = SLOTS.filter((s) => ['failed', 'blocked'].includes(steps[s.step].state)).length
  const working = SLOTS.filter((s) => ['running', 'queued'].includes(steps[s.step].state)).length
  const open = allReady ? openBlocking(reviewDecisions(data)) : 0
  const pid = data.project.id
  const status = missing === 3 ? 'No files yet' : failed ? 'Needs attention' : missing ? `Waiting for ${missing} more file${missing > 1 ? 's' : ''}`
    : working ? 'Analysing' : 'All three files ready'
  const outdated = data.latest?.results?.recommendation && data.latest.up_to_date === false
  return (
    <>
      <section className="j-intro">
        <div className="j-eyebrow">Files</div>
        <h1>Upload the three files your bid team already uses.</h1>
        <p>Percollate reads them together, checks what it understands, and calculates a bid range from your own model.</p>
      </section>
      <section className="j-upload-stack" aria-label="Bid files">
        {SLOTS.map((s) => <FileRow key={s.category} slot={s} />)}
      </section>
      <Amendments />
      <div className="j-automatic" data-testid="processing">
        <div>
          <strong>Analysis happens automatically.</strong>
          <span className="j-muted j-small">There are no separate analysis buttons. The original files remain unchanged; a replacement is kept as a new version.</span>
          <ul className="j-steps" aria-label="Progress">
            {SLOTS.map((s) => <ProgressLine key={s.step} step={steps[s.step]} />)}
            <li><span className="mark" aria-hidden="true">{simulating ? <span className="j-spin" /> : data.latest?.results?.recommendation && !outdated ? '✓' : '○'}</span>
              {simulating ? 'Preparing recommendation…' : data.latest?.results?.recommendation
                ? (outdated ? 'Recommendation: your files changed since it was calculated' : 'Recommendation prepared')
                : allReady ? 'Preparing recommendation: after your review' : 'Preparing recommendation'}</li>
          </ul>
        </div>
        <span className={`j-file-state ${failed ? 'failed' : allReady ? 'done' : 'running'}`} role="status">{working && !failed ? <span className="j-spin" /> : null}{status}</span>
      </div>
      <ProjectSettings />
      <div className="j-actions j-footer">
        <Link className="j-button" to="/projects">Back</Link>
        <span className="j-footer-next">
          {!allReady && <span className="j-muted j-small">{missing ? 'Upload all three files to continue.' : 'You can review the findings as each file finishes.'}</span>}
          <Link className={`j-button ${allReady ? 'primary' : ''}`} to={`/projects/${pid}/review`} aria-disabled={!allReady}>
            Review what Percollate understood{allReady && open ? ` (${open} to decide)` : ''}</Link>
        </span>
      </div>
    </>
  )
}

function ProgressLine({ step }: { step: Step }) {
  const { failure } = useJourney()
  const label = { tender: 'Reading tender', model: 'Understanding financial model', market: 'Checking auction history' }[step.id]
  const mark = step.state === 'done' ? '✓' : step.state === 'running' || step.state === 'queued' ? <span className="j-spin" /> : step.state === 'no_file' ? '○' : '!'
  const text = step.state === 'running' || step.state === 'queued' ? `${step.activity || label}…` : step.state === 'done' ? `${label}: done`
    : step.state === 'no_file' ? `${label}: waiting for the file` : `${label}: could not finish. ${failure(step) ?? ''}`
  return <li className={step.state === 'failed' || step.state === 'blocked' ? 'j-bad' : ''}><span className="mark" aria-hidden="true">{mark}</span>{text}</li>
}

function FileRow({ slot }: { slot: Slot }) {
  const { data, steps, refresh, retry, failure } = useJourney()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [drag, setDrag] = useState(false)
  const entry: SourceEntry | undefined = data.project.sources.find((s) => s.active && s.category === slot.category)
  const versions = data.project.sources.filter((s) => s.category === slot.category).length
  const step = steps[slot.step]
  async function upload(file: File | undefined) {
    if (!file) return
    setBusy(true); setError(null)
    try { await api.uploadSource(data.project.id, slot.category, file); await refresh() } catch (e) { setError(e) } finally { setBusy(false) }
  }
  const onDrop = (e: DragEvent) => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files?.[0]) }
  const meta = entry ? fileMeta(slot.step, data) : ''
  const stateText = busy ? 'Uploading…' : step.state === 'done' ? 'Ready' : step.state === 'running' || step.state === 'queued' ? `${step.activity}…`
    : step.state === 'failed' ? 'Could not be read' : step.state === 'blocked' ? 'Cannot be used for calculations' : ''
  const stateKind = busy || step.state === 'running' || step.state === 'queued' ? 'running' : step.state === 'done' ? 'done' : 'failed'
  const warnings = (entry?.document.issues ?? []).filter((i) => i.severity === 'high' || i.severity === 'critical')
  const picker = (label: string, primary = false) => (
    <label className={`j-button small j-file-pick ${primary ? 'primary' : ''}`}>
      {label}<input type="file" accept={slot.accept} disabled={busy} aria-label={`${label}: ${slot.title}`}
                    onChange={(e) => { upload(e.target.files?.[0]); e.target.value = '' }} />
    </label>
  )
  return (
    <div className={`j-upload-item ${step.state === 'done' ? 'done' : ''}`} data-testid={`file-${slot.step}`}>
      <span className="j-upload-number" aria-hidden="true">{step.state === 'done' ? '✓' : slot.n}</span>
      <div><h3>{slot.title}</h3><div className="j-muted j-small">{slot.purpose}</div><div className="j-muted j-small">{slot.kind}</div></div>
      <div className={`j-file-box ${entry ? '' : 'empty'} ${drag ? 'dragging' : ''}`}
           onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)} onDrop={onDrop}>
        {entry ? (
          <>
            <div className="j-file-row">
              <div>
                <a className="j-file-name" href={api.downloadUrl(data.project.id, entry.document.id)} title="Download the original file">{entry.document.original_filename}</a>
                <div className="j-muted j-small">{[meta, formatBytes(entry.document.size_bytes), versions > 1 ? `version ${entry.version}` : ''].filter(Boolean).join(' · ')}</div>
              </div>
              {stateText && <span className={`j-file-state ${stateKind}`}>{stateKind === 'running' && <span className="j-spin" />}{stateText}</span>}
            </div>
            {(step.state === 'failed' || step.state === 'blocked') && <p className="j-error">{failure(step) ?? 'This file could not be processed.'}</p>}
            {warnings.map((w) => <p key={w.id} className="j-note">{w.description}</p>)}
            <div className="j-file-row">
              <span className="j-muted j-small">{step.state === 'done' ? 'Replacing the file re-analyses it and marks earlier results as outdated.' : ''}</span>
              <span className="j-actions" style={{ marginTop: 0 }}>
                {step.state === 'failed' && <button className="j-button small" onClick={() => retry(slot.step)}>Try again</button>}
                {picker('Replace')}
              </span>
            </div>
          </>
        ) : (
          <div className="j-file-row">
            <span className="j-muted j-small">{busy ? 'Uploading…' : 'Choose a file or drop it here.'}</span>
            {picker(busy ? 'Uploading…' : `Choose ${slot.step === 'tender' ? 'PDF' : 'file'}`, true)}
          </div>
        )}
        <ErrorText error={error} />
      </div>
    </div>
  )
}

function fileMeta(step: StepId, d: ReturnType<typeof useJourney>['data']): string {
  if (step === 'tender' && d.tender?.summary?.page_count) return `${d.tender.summary.page_count} pages`
  if (step === 'model' && d.workbook?.summary?.totals) return `${d.workbook.summary.totals.sheets} sheets`
  if (step === 'market' && d.market?.counts) return `${d.market.counts.auctions} tenders · ${d.market.counts.bids} bids`
  return ''
}

/** Optional corrigenda: added to the tender, never replacing it. Kept out of the default path. */
function Amendments() {
  const { data, refresh } = useJourney()
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const list = data.sources.amendments
  async function add(file: File | undefined) {
    if (!file) return
    setBusy(true); setError(null)
    try { await api.uploadSource(data.project.id, 'tender_amendment', file); await refresh() } catch (e) { setError(e) } finally { setBusy(false) }
  }
  return (
    <details className="j-optional" open={list.length > 0}>
      <summary>Tender amendments or corrigenda (optional){list.length ? `: ${list.length} added` : ''}</summary>
      <div style={{ padding: '10px 0 0 64px' }}>
        <p className="j-muted j-small">Each amendment is read together with the tender; it never replaces it.</p>
        {list.length > 0 && <ul className="j-sub-list j-small">{list.map((a) => <li key={a.document.id}>{a.document.original_filename}</li>)}</ul>}
        <label className="j-button small j-file-pick" style={{ marginTop: 8 }}>{busy ? 'Uploading…' : 'Add amendment PDF'}
          <input type="file" accept=".pdf" disabled={busy} aria-label="Add a tender amendment PDF" onChange={(e) => { add(e.target.files?.[0]); e.target.value = '' }} /></label>
        <ErrorText error={error} />
      </div>
    </details>
  )
}

/** Rename, start over (empty the project) or delete it. Both destructive actions ask for confirmation first. */
function ProjectSettings() {
  const { data, refresh } = useJourney()
  const nav = useNavigate()
  const project = data.project
  const [name, setName] = useState(project.name)
  const [confirm, setConfirm] = useState<null | 'reset' | 'delete'>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [saved, setSaved] = useState(false)
  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setError(null); setSaved(false)
    try { await fn() } catch (e) { setError(deleteErrorText(e) ?? e); setBusy(false) }
  }
  const rename = () => run(async () => { await api.renameProject(project.id, name.trim()); await refresh(); setSaved(true); setBusy(false) })
  const reset = () => run(async () => { const p = await startOver(project); nav(`/projects/${p.id}/files`, { replace: true }) })
  const remove = () => run(async () => { await api.deleteProject(project.id); nav('/projects', { replace: true }) })
  return (
    <details className="j-optional j-settings" data-testid="project-settings">
      <summary>Project settings: rename, start over or delete</summary>
      <div className="j-settings-body">
        <form className="j-settings-row" onSubmit={(e) => { e.preventDefault(); rename() }}>
          <div><label htmlFor="rename-project"><strong>Project name</strong></label></div>
          <div className="j-settings-inline">
            <input id="rename-project" type="text" value={name} maxLength={200} onChange={(e) => { setName(e.target.value); setSaved(false) }} />
            <button className="j-button small" type="submit" disabled={busy || !name.trim() || name.trim() === project.name}>Save name</button>
            {saved && <span className="j-good j-small" role="status">Saved</span>}
          </div>
        </form>
        <div className="j-settings-row">
          <div><strong>Start over</strong><span className="j-muted j-small">Removes the uploaded files, your answers and the recommendation, and leaves an empty project with the same name.</span></div>
          {confirm === 'reset' ? (
            <div className="j-confirm" role="alertdialog" aria-label="Confirm start over">
              <p>Remove everything in “{project.name}” and start again with no files? This cannot be undone.</p>
              <button className="j-button small danger" type="button" disabled={busy} onClick={reset}>{busy ? 'Starting over…' : 'Yes, start over'}</button>
              <button className="j-button small" type="button" disabled={busy} onClick={() => setConfirm(null)}>Cancel</button>
            </div>
          ) : <div><button className="j-button small" type="button" onClick={() => { setConfirm('reset'); setError(null) }}>Start over…</button></div>}
        </div>
        <div className="j-settings-row">
          <div><strong>Delete project</strong><span className="j-muted j-small">Permanently deletes the project and every file uploaded to it.</span></div>
          {confirm === 'delete' ? (
            <div className="j-confirm" role="alertdialog" aria-label="Confirm delete">
              <p>Delete “{project.name}” and all its files permanently? This cannot be undone.</p>
              <button className="j-button small danger" type="button" disabled={busy} onClick={remove}>{busy ? 'Deleting…' : 'Yes, delete permanently'}</button>
              <button className="j-button small" type="button" disabled={busy} onClick={() => setConfirm(null)}>Cancel</button>
            </div>
          ) : <div><button className="j-button small danger-outline" type="button" onClick={() => { setConfirm('delete'); setError(null) }}>Delete project…</button></div>}
        </div>
        {typeof error === 'string' ? <p className="j-error" role="alert">{error}</p> : <ErrorText error={error} />}
      </div>
    </details>
  )
}
