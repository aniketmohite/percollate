import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { Layout } from '../components/ui'
import { ErrorText } from '../journey/ProjectJourney'
import { deleteErrorText } from '../journey/projectActions'
import type { Project } from '../types/api'

const REQUIRED = ['tender_document', 'financial_workbook', 'auction_data']

/** The user's bid projects; a new project starts on its own screen (name only). */
export function ProjectsPage() {
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [confirm, setConfirm] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { api.listProjects().then(setProjects).catch(setError) }, [])
  async function remove(id: string) {
    setBusy(true); setError(null)
    try { await api.deleteProject(id); setProjects((ps) => ps?.filter((p) => p.id !== id) ?? null); setConfirm(null) }
    catch (e) { setError(deleteErrorText(e) ?? e) } finally { setBusy(false) }
  }
  return (
    <Layout journey>
      <main className="j-page">
        <section className="j-intro">
          <h1>Bid projects</h1>
          <p>Each project holds one tender, your financial model and the auction history used to decide whether to bid, and at what tariff.</p>
        </section>
        <div className="j-actions" style={{ marginTop: 0, marginBottom: 24 }}><Link className="j-button primary" to="/projects/new">New bid project</Link></div>
        {typeof error === 'string' ? <p className="j-error" role="alert">{error}</p> : <ErrorText error={error} />}
        {projects === null && !error && <p className="j-muted" role="status"><span className="j-spin" /> Loading…</p>}
        {projects?.length === 0 && <p className="j-muted">No bid projects yet. Create one, then upload the tender, your financial model and the auction history.</p>}
        {projects && projects.length > 0 && (
          <ul className="j-projects" aria-label="Projects">
            {projects.map((p) => {
              const n = REQUIRED.filter((c) => p.sources.some((s) => s.active && s.category === c)).length
              return (
                <li key={p.id}>
                  <Link to={`/projects/${p.id}`}>{p.name}</Link>
                  <span className="j-muted j-small">{n === 3 ? 'All three files uploaded' : `${n} of 3 files uploaded`} · created {new Date(p.created_at).toLocaleDateString()}</span>
                  {confirm === p.id ? (
                    <span className="j-confirm inline" role="alertdialog" aria-label={`Confirm deleting ${p.name}`}>
                      <span className="j-small">Delete “{p.name}” and all its files permanently?</span>
                      <button className="j-button small danger" type="button" disabled={busy} onClick={() => remove(p.id)}>{busy ? 'Deleting…' : 'Yes, delete'}</button>
                      <button className="j-button small" type="button" disabled={busy} onClick={() => setConfirm(null)}>Cancel</button>
                    </span>
                  ) : <button className="j-linkbtn j-delete" type="button" aria-label={`Delete ${p.name}`} onClick={() => { setConfirm(p.id); setError(null) }}>Delete</button>}
                </li>)
            })}
          </ul>)}
      </main>
    </Layout>
  )
}

/** Screen 1: only the project name. Tender details, capacity limits and commercial terms are read from the files that follow. */
export function NewProjectPage() {
  const nav = useNavigate()
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [hasProjects, setHasProjects] = useState(false)
  useEffect(() => { api.listProjects().then((p) => setHasProjects(p.length > 0)).catch(() => {}) }, [])
  async function create(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(null)
    try { const p = await api.createProject(name.trim()); nav(`/projects/${p.id}/files`) } catch (err) { setError(err); setBusy(false) }
  }
  return (
    <Layout journey context="New bid project">
      <main className="j-page">
        <section className="j-intro">
          <div className="j-eyebrow">New project</div>
          <h1>Create a workspace for this bid.</h1>
          <p>Give the bid a name. Tender details, capacity limits and commercial terms are read from the files you upload next.</p>
        </section>
        <form className="j-form" onSubmit={create}>
          <div className="j-field">
            <label htmlFor="project-name">Project name</label>
            <input id="project-name" type="text" value={name} maxLength={200} autoFocus required aria-describedby="project-help"
                   placeholder="e.g. SECI 700 MW Solar · C&I-1" onChange={(e) => setName(e.target.value)} />
            <span id="project-help" className="j-muted j-small">Use the tender or opportunity name your team will recognise.</span>
          </div>
          <ErrorText error={error} />
          <div className="j-actions">
            <button className="j-button primary" type="submit" disabled={busy || !name.trim()}>{busy ? 'Creating…' : 'Create project and add files'}</button>
            {hasProjects && <Link className="j-button" to="/projects">Cancel</Link>}
          </div>
        </form>
        <p className="j-context-note j-small">Only the project name is entered here. Nothing that is already in the tender or the financial model needs to be typed in.</p>
      </main>
    </Layout>
  )
}
