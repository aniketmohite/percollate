import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api } from '../../api/client'
import { ErrorBanner } from '../../components/ui'
import type { Project, Readiness, Run } from '../../types/api'
import { Pill, statusKind, useJob } from '../workbench/common'
import { Answer, STATUS_LABEL } from '../workbench/AssistantTab'

const SUGGESTIONS = [
  'Summarise the tender: capacity, bid limits, EMD, PBG and how the auction selects winners, with pages.',
  'Which tender statements conflict or need my decision before the auction can be simulated?',
  'Is a 200 MW bid compliant with the tender, and what EMD and PBG would it need?',
  'What data-quality problems does the auction history have, and which affect the comparables?',
  'If we bid 2.54 INR/kWh for 200 MW, in how many comparable auctions would we have received an allocation?',
  'Run the bid simulation and explain the recommendation and what would need to change.',
  'Compare bidding 100, 200 and 300 MW.',
]

/** Project-level assistant: tender, market, bidding and (when analysed) the financial model. It can read and calculate,
 *  never confirm interpretations or accept data transformations. */
export function ProjectAssistant({ project }: { project: Project }) {
  const pid = project.id
  const [ready, setReady] = useState<Readiness | null>(null)
  const [q, setQ] = useState('')
  const [history, setHistory] = useState<Run[]>([])
  const job = useJob()
  const loadHistory = useCallback(() => api.runs(pid).then((rs) => setHistory(rs.filter((r) => r.type === 'agent' && r.input_snapshot?.scope === 'project'))).catch(() => {}), [pid])
  useEffect(() => { api.readiness().then(setReady).catch(() => setReady(null)); loadHistory() }, [loadHistory])
  async function ask(e?: FormEvent) {
    e?.preventDefault()
    const question = q.trim(); if (question.length < 3) return
    await job.start('agent', () => api.askProject(pid, question), loadHistory)
  }
  const ai = ready?.ai_assistant
  const current = job.run?.type === 'agent' ? job.run : null
  return (
    <div className="stack">
      {ready && !ai?.available && <div className="banner warn">AI assistant unavailable: {ai?.detail ?? 'not configured'}. Every tender, market and simulation feature works without it.</div>}
      <form className="card" onSubmit={ask}>
        <h3>Ask about the tender, market and bid</h3>
        <p className="small muted">The assistant reads verified tender requirements (with pages), the auction data and its quality checks, and runs the same
          simulations as this workspace. It cannot confirm tender interpretations or accept data changes: you do that in the Tender and Market sections.
          Text from uploaded files that looks like instructions to an AI is withheld from the model.</p>
        {ai?.available && <p className="small muted">Questions and the evidence tools return are sent to {ai.provider_label ?? ai.provider} (<span className="mono">{ai.model}</span>).</p>}
        <textarea rows={3} value={q} onChange={(e) => setQ(e.target.value)} maxLength={4000} aria-label="Question" placeholder="e.g. What EMD does a 200 MW bid need?" />
        <details className="small"><summary>Example questions</summary>
          <div className="row wrap">{SUGGESTIONS.map((s) => <button type="button" key={s} className="chip btn ghost small" onClick={() => setQ(s)}>{s}</button>)}</div></details>
        <div className="row"><span className="spacer" />
          {job.busy && job.run && <button type="button" className="btn ghost" onClick={() => api.cancelRun(pid, job.run!.id).catch(() => {})}>Cancel</button>}
          <button className="btn primary" disabled={!!job.busy || q.trim().length < 3}>{job.busy ? 'Working (calling tools)…' : 'Ask'}</button></div>
        <ErrorBanner error={job.error} />
      </form>
      {current && <Answer run={current} onShowProposals={() => {}} />}
      {(current?.results?.safety?.withheld_strings ?? 0) > 0 && <div className="banner warn small">{current?.results?.safety?.withheld_strings} piece(s) of uploaded-file text looked like instructions to an AI and were withheld from the model.</div>}
      {history.filter((h) => h.id !== current?.id).length > 0 && (
        <section className="card"><h3>Earlier questions</h3>
          {history.filter((h) => h.id !== current?.id).slice(0, 10).map((h) => (
            <details key={h.id} className="history-item"><summary><Pill kind={statusKind(h.status)}>{STATUS_LABEL[h.status]?.text ?? h.status}</Pill> {h.input_snapshot?.question}</summary>
              <Answer run={h} onShowProposals={() => {}} /></details>
          ))}
        </section>
      )}
    </div>
  )
}
