import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api } from '../../api/client'
import { ErrorBanner } from '../../components/ui'
import type { AgentExecution, Readiness, Run } from '../../types/api'
import { Markdown } from '../../components/Markdown'
import { Pill, statusKind, useJob, useWB } from './common'

const SUGGESTIONS = [
  'Explain how this model works: main inputs, calculation flow and key outputs.',
  'Why is the equity IRR what it is? Which inputs drive it?',
  'What is the equity IRR if the tariff is 2.50?',
  'What tariff gives a 14% equity IRR?',
  'Which assumptions matter most for equity IRR? Use a ±10% sensitivity.',
  'Is this model healthy? Summarise defects and items needing review.',
  'Propose a correction for any assumption that is not used by the model.',
  'Compare the original model with the approved corrections.',
]

/** AI assistant: one controlled agent with typed tools. Shows the tool trace, provenance and usage - never private reasoning. */
export function AssistantTab() {
  const { pid, sid, reload, goTo } = useWB()
  const [ready, setReady] = useState<Readiness | null>(null)
  const [q, setQ] = useState('')
  const [history, setHistory] = useState<Run[]>([])
  const job = useJob()
  const loadHistory = useCallback(() => api.runs(pid).then((rs) => setHistory(rs.filter((r) => r.type === 'agent' && r.input_snapshot?.source?.source_id === sid))).catch(() => {}), [pid, sid])
  useEffect(() => { api.readiness().then(setReady).catch(() => setReady(null)); loadHistory() }, [loadHistory])

  async function ask(e?: FormEvent, text?: string) {
    e?.preventDefault()
    const question = (text ?? q).trim(); if (question.length < 3) return
    await job.start('agent', () => api.ask(pid, sid, question), async () => { await loadHistory(); await reload() })
  }
  const ai = ready?.ai_assistant
  const available = !!ai?.available
  const current = job.run?.type === 'agent' ? job.run : null

  return (
    <div className="stack">
      {ready && !available && (
        <div className="banner warn" data-testid="ai-unavailable">
          AI assistant unavailable: {ai?.detail ?? 'not configured'}. The administrator configures the provider, model and key on the server.
          All deterministic features (analysis, mappings, health review, scenarios, goal seek, corrections) work without it. No AI answers are simulated.
        </div>
      )}
      <form className="card" onSubmit={ask}>
        <h3>Ask about this model</h3>
        <p className="small muted">The assistant uses the same tools as this workbench: it reads cells, runs real recalculations and can only <em>propose</em> corrections; you approve them in Model health.
          {available && ai?.model && <> Model: {ai.provider_label ?? ai.provider} · <span className="mono">{ai.model}</span>.</>}</p>
        {available && <p className="small muted" data-testid="assistant-privacy">Your question and the workbook evidence needed to answer it (labels,
          values, formulas and calculation results returned by tools - not the whole file, never your password) are sent to the configured AI provider
          ({ai?.provider_label ?? ai?.provider}) and processed under its terms.</p>}
        <textarea rows={3} value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. What tariff gives a 14% equity IRR?" maxLength={4000} aria-label="Question" />
        <div className="row wrap">
          {SUGGESTIONS.map((s) => <button type="button" key={s} className="chip btn ghost small" onClick={() => setQ(s)}>{s}</button>)}
        </div>
        <div className="row"><span className="spacer" />
          {job.busy && job.run && <button type="button" className="btn ghost" onClick={() => api.cancelRun(pid, job.run!.id).catch(() => {})}>Cancel</button>}
          <button className="btn primary" disabled={!!job.busy || q.trim().length < 3}>{job.busy ? statusLabel(job.run) : 'Ask'}</button></div>
        <ErrorBanner error={job.error} />
      </form>
      {current && <Answer run={current} onShowProposals={() => goTo('health')} />}
      {history.filter((h) => h.id !== current?.id).length > 0 && (
        <section className="card">
          <h3>Earlier questions</h3>
          {history.filter((h) => h.id !== current?.id).slice(0, 10).map((h) => (
            <details key={h.id} className="history-item">
              <summary><Pill kind={statusKind(h.status)}>{STATUS_LABEL[h.status]?.text ?? h.status}</Pill> {h.input_snapshot?.question}</summary>
              <Answer run={h} onShowProposals={() => goTo('health')} />
            </details>
          ))}
        </section>
      )}
    </div>
  )
}

function statusLabel(r: Run | null) { return !r || r.status === 'pending' ? 'Queued…' : 'Working (calling tools)…' }

export const STATUS_LABEL: Record<string, { text: string; kind: string; note?: string }> = {
  succeeded: { text: 'Answer', kind: 'ok' },
  partial: { text: 'Partial answer', kind: 'warn', note: 'The assistant stopped before finishing (a step, time or cost limit) or some figures could not be verified. Read it with care.' },
  blocked: { text: 'Needs clarification', kind: 'warn' },
  failed: { text: 'No answer', kind: 'bad' },
  cancelled: { text: 'Cancelled', kind: 'neutral' },
}

export function Answer({ run, onShowProposals }: { run: Run; onShowProposals: () => void }) {
  const ex = run.results?.execution as AgentExecution | undefined
  const proposals = (run.results?.proposals ?? []) as string[]
  if (!ex) {
    return <section className="card"><Pill kind={statusKind(run.status)}>{STATUS_LABEL[run.status]?.text ?? run.status}</Pill> {run.error ? <span className="bad-text">{run.error.message}</span> : <span className="muted">No answer.</span>}</section>
  }
  const st = STATUS_LABEL[ex.status] ?? { text: ex.status, kind: statusKind(ex.status) }
  return (
    <section className="card answer" data-testid="agent-answer">
      <div className="row wrap"><Pill kind={st.kind}>{st.text}</Pill>{st.note && <span className="small muted">{st.note}</span>}</div>
      {ex.answer ? <div className={`answer-text ${ex.status === 'blocked' ? 'clarify' : ''}`}><Markdown text={ex.answer} /></div> : <p className="muted">No answer was produced.</p>}
      {ex.ungrounded_numbers.length > 0 && (
        <div className="banner warn small">These numbers in the answer could not be traced to any calculation or document result and should not be relied on: {ex.ungrounded_numbers.join(', ')}</div>
      )}
      {ex.errors.length > 0 && <div className="banner error small">{ex.errors.join(' · ')}</div>}
      {proposals.length > 0 && (
        <div className="banner warn small">The assistant proposed {proposals.length} change(s). Nothing was applied. <button className="btn link" onClick={onShowProposals}>Review in Model health</button></div>
      )}
      <details className="trace">
        <summary>How this answer was produced ({ex.tool_calls.length} {ex.tool_calls.length === 1 ? 'calculation or lookup' : 'calculations and lookups'})</summary>
        <p className="small muted">{ex.provider ? ex.provider + ' · ' : ''}{ex.model} · {ex.request_count ?? '?'} model call(s) ·{' '}
          {ex.input_tokens == null ? 'usage not reported' : ex.input_tokens.toLocaleString() + ' input / ' + (ex.output_tokens ?? 0).toLocaleString() + ' output tokens'}{ex.cached_input_tokens ? ' (' + ex.cached_input_tokens.toLocaleString() + ' cached)' : ''} ·{' '}
          {ex.estimated_cost_usd == null ? 'cost unknown' : '≈ $' + ex.estimated_cost_usd.toFixed(4)} · {(ex.duration_ms / 1000).toFixed(1)} s</p>
        <table className="grid-table small">
          <thead><tr><th>#</th><th>Tool</th><th>Arguments</th><th>Status</th><th>Result</th><th className="num">ms</th></tr></thead>
          <tbody>{ex.tool_calls.map((t, i) => (
            <tr key={i}><td>{i + 1}</td><td className="mono">{t.tool}</td><td className="mono">{JSON.stringify(t.arguments)}</td>
              <td><Pill kind={statusKind(t.status)}>{t.status}</Pill></td>
              <td>{t.error ? <span className="bad-text">{t.error}</span> : <ResultPreview r={t.result_summary} />}</td><td className="num">{t.duration_ms}</td></tr>
          ))}</tbody>
        </table>
        {ex.references.length > 0 && <p className="small muted">Calculation runs: {ex.references.map((r) => r.excerpt).join(' · ')}</p>}
      </details>
    </section>
  )
}

function ResultPreview({ r }: { r: unknown }) {
  const t = typeof r === 'string' ? r : JSON.stringify(r)
  return <details><summary className="mono small">{t.slice(0, 90)}{t.length > 90 ? '…' : ''}</summary><pre className="evidence untrusted">{typeof r === 'string' ? r : JSON.stringify(r, null, 2)}</pre></details>
}

