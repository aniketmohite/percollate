import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api/client'
import { ErrorBanner, Spinner } from '../../components/ui'
import type { Project } from '../../types/api'
import { num, sentence, words } from '../../lib/format'
import { useWorkspace } from '../project/ProjectWorkspace'
import { fmt, Pill, useJob } from '../workbench/common'
import { DotStrip } from './charts'

const SEV: Record<string, string> = { high: 'high', medium: 'medium', low: 'low', info: 'info' }

export function MarketTab({ project }: { project: Project }) {
  const pid = project.id
  const [m, setM] = useState<any>(null)
  const [err, setErr] = useState<unknown>(null)
  const [stack, setStack] = useState<any>(null)
  const [showRecords, setShowRecords] = useState(false)
  const job = useJob()
  const load = useCallback(() => api.market(pid).then((x) => { setM(x); setErr(null) }).catch(setErr), [pid])
  const { refresh } = useWorkspace()
  const reloadAll = async () => { await load(); await refresh() }   // keeps the navigation rail's decision counts current
  useEffect(() => { load() }, [load])
  const decide = (id: string, d: 'accept' | 'reject' | 'undecided') => job.start('decide', () => api.marketDecide(pid, id, d), reloadAll)
  async function setCats(cats: string[] | null) {
    try { setM(await api.marketFilter(pid, { ...(m?.filter ?? {}), categories: cats })) } catch (e) { setErr(e) }
  }
  if (!m && !err) return <Spinner />
  const sel = m?.comparables
  const stats = m?.statistics
  const proposals: any[] = (m?.proposals ?? []).filter((p: any) => p.type !== 'name_normalisation')
    .sort((a: any, b: any) => Number(!!b.material) - Number(!!a.material))   // stable while deciding: items never move under the cursor
  const names: any[] = (m?.proposals ?? []).filter((p: any) => p.type === 'name_normalisation')
  const open = proposals.filter((p) => p.material && !p.decision).length
  return (
    <div className="stack">
      <ErrorBanner error={err} />
      <section className="card">
        <div className="page-head" style={{ marginBottom: 0 }}>
          <div><h2 className="section-title">Market</h2>
            {m?.status === 'no_dataset' && <p className="muted">No auction history uploaded yet: add it under Documents.</p>}
            {m?.counts && <p className="small">{m.counts.auctions} auction rows · {m.counts.bids} bid rows</p>}</div>
          <button className="btn primary" disabled={!!job.busy || m?.status === 'no_dataset'} onClick={() => job.start('market', () => api.marketAnalyse(pid), reloadAll)}>
            {job.busy === 'market' ? 'Analysing…' : m?.status === 'analyzed' ? 'Re-analyse data' : 'Analyse data'}</button>
        </div>
        <ErrorBanner error={job.error} />
        {m?.synthetic_declared && <div className="banner warn small" data-testid="synthetic">The auction file declares itself synthetic (mock data). Every market result describes this dataset, not the real market.</div>}
        {m?.status === 'analyzed' && <dl className="kv key-facts" data-testid="market-facts">
          <dt>Comparable auctions</dt><dd>{sel ? `${sel.n} of ${m.summary?.auctions ?? '?'} in the dataset` : 'unavailable'}{sel?.blocking_decisions?.length ? ' (provisional: decisions pending)' : ''}</dd>
          <dt>Clearing tariffs of comparables</dt><dd>{stats?.n ? `${stats.clearing.min.toFixed(2)}–${stats.clearing.max.toFixed(2)} INR/kWh (mean ${stats.clearing.mean.toFixed(4)})` : 'unavailable'}</dd>
          <dt>Decisions waiting for you</dt><dd>{open ? `${open} proposed data transformation${open > 1 ? 's' : ''}` : 'none'}</dd>
          <dt>Data quality findings</dt><dd>{m.quality?.length ?? 0}</dd>
          {sel?.like_for_like === false && <><dt>Comparability</dt><dd>The comparable auctions are not the same product as the tender; they are the closest available.</dd></>}
        </dl>}
        {m?.tables?.length > 0 && <details className="small"><summary>How the file was read ({m.tables.length} sheet{m.tables.length > 1 ? 's' : ''})</summary>
        {m.tables.map((t: any) => (
          <details key={t.sheet} className="small"><summary>Sheet <strong>{t.sheet}</strong>: {t.level}-level table, header in row {t.header_row}, {t.rows} rows, {Object.keys(t.mapping).length} fields mapped</summary>
            <table className="grid-table"><thead><tr><th>Field</th><th>Column</th><th>Unit in header</th><th>Confidence</th></tr></thead>
              <tbody>{Object.entries(t.mapping).map(([f, x]: any) => <tr key={f}><td className="mono">{f}</td><td>{x.header}</td><td>{x.unit ?? '–'}</td>
                <td><Pill kind={x.confidence === 'high' ? 'ok' : 'warn'}>{x.confidence.replace('_', ' ')}</Pill>{x.alternatives?.length > 0 && <span className="muted"> also: {x.alternatives.join(', ')}</span>}</td></tr>)}</tbody></table>
            {t.unmapped_columns.length > 0 && <p className="muted">Not used: {t.unmapped_columns.join(', ')}</p>}
          </details>))}</details>}
      </section>

      {m?.summary && (
        <section className="card" data-testid="market-summary"><h3>Dataset overview</h3>
          <div className="stats">
            <div><strong>{m.summary.auctions}</strong><span>auctions</span></div><div><strong>{m.summary.bids}</strong><span>bids</span></div>
            <div><strong>{m.summary.winning_final_tariffs.n ? `${m.summary.winning_final_tariffs.min.toFixed(2)}–${m.summary.winning_final_tariffs.max.toFixed(2)}` : '–'}</strong><span>winning final tariffs (INR/kWh)</span></div>
            <div><strong>{m.summary.losing_final_tariffs.n ? `${m.summary.losing_final_tariffs.min.toFixed(2)}–${m.summary.losing_final_tariffs.max.toFixed(2)}` : '–'}</strong><span>losing final tariffs (INR/kWh)</span></div>
            <div><strong>{num(m.summary.awarded_mw_total, 0)} / {num(m.summary.quoted_mw_total, 0)}</strong><span>MW awarded / quoted</span></div>
          </div>
          <details className="small"><summary>Breakdown by category, year, agency and bidder</summary>
          <div className="grid2 small">
            <div><h4>Technology / category</h4><table className="grid-table"><tbody>{Object.entries(m.summary.categories).map(([k, v]: any) => <tr key={k}><td>{k}</td><td className="num">{v}</td></tr>)}</tbody></table></div>
            <div><h4>Auctions by year</h4><table className="grid-table"><tbody>{Object.entries(m.summary.auctions_by_year).map(([k, v]: any) => <tr key={k}><td>{k}</td><td className="num">{v}</td></tr>)}</tbody></table>
              <h4>Agencies</h4><table className="grid-table"><tbody>{Object.entries(m.summary.agencies).map(([k, v]: any) => <tr key={k}><td>{k}</td><td className="num">{v}</td></tr>)}</tbody></table></div>
            <div><h4>Bidder participation (auctions entered)</h4><table className="grid-table"><tbody>{m.summary.bidder_participation.map((b: any) => <tr key={b.bidder}><td>{b.bidder}</td><td className="num">{b.auctions}</td></tr>)}</tbody></table></div>
          </div></details>
          <p className="small muted">{m.summary.note}</p>
        </section>
      )}

      {proposals.length > 0 && (
        <section className="card" data-testid="proposals">
          <h3>Proposed data transformations</h3>
          <p className="small muted">Material changes take effect only when you accept them. Originals stay unchanged in the uploaded file; every value keeps its sheet and row.</p>
          {proposals.map((p) => (
            <div key={p.id} className={`group ${p.decision === 'accept' ? 'approved' : p.decision === 'reject' ? 'rejected' : 'proposed'}`} data-testid={`proposal-${p.id}`}>
              <div className="row"><strong>{sentence(p.type)}</strong>{p.material && <Pill kind="warn">material</Pill>}<span className="spacer" />
                <Pill kind={p.decision === 'accept' ? 'ok' : p.decision === 'reject' ? 'bad' : 'warn'}>{p.decision === 'accept' ? 'accepted' : p.decision === 'reject' ? 'rejected' : 'awaiting your decision'}</Pill></div>
              <p className="small">{p.description}</p>
              {p.evidence?.sample && <p className="small muted">Examples: {p.evidence.sample.map((x: any) => `${x.sheet} row ${x.row} ${x.field} = ${x.original}`).join('; ')}</p>}
              <div className="row">
                <button className="btn secondary small" disabled={!!job.busy} onClick={() => decide(p.id, 'accept')}>Accept</button>
                <button className="btn ghost small" disabled={!!job.busy} onClick={() => decide(p.id, 'reject')}>Reject</button>
                {p.decision && <button className="btn link" disabled={!!job.busy} onClick={() => decide(p.id, 'undecided')}>Undo</button>}
              </div>
            </div>))}
          {names.length > 0 && <details className="small"><summary>{names.length} bidder name(s) with spelling variants (display only, not merged)</summary>
            <ul>{names.map((n) => <li key={n.id}>{n.variants.join(' / ')}</li>)}</ul></details>}
        </section>
      )}

      {m?.quality?.length > 0 && (
        <section className="card" data-testid="quality"><h3>Data quality</h3>
          <ul className="issues">{m.quality.map((q: any) => (
            <li key={q.id} className={`issue ${SEV[q.severity] ?? 'low'}`}><strong>{sentence(q.check)}</strong>{q.count != null && ` (${q.count})`}: {q.message}
              {q.rows?.length > 0 && <details className="small"><summary>rows</summary>{q.rows.slice(0, 15).map((r: any, i: number) => <div key={i} className="mono">{r.sheet} row {r.row_index}{r.auction_id ? ` · ${r.auction_id}` : ''}{r.original ? ` · "${r.original}" → ${r.parsed}` : ''}</div>)}</details>}</li>))}</ul>
        </section>
      )}

      {sel && (
        <section className="card" data-testid="comparables">
          <div className="row"><h3>Comparable auctions</h3><span className="spacer" /><Pill kind={sel.n >= 10 ? 'ok' : 'warn'}>n = {sel.n}</Pill></div>
          {sel.notes.map((n: string, i: number) => <div key={i} className="banner warn small">{n}</div>)}
          {sel.blocking_decisions.length > 0 && <div className="banner warn small">Waiting for your decision on: {sel.blocking_decisions.map((d: string) => words(d.replace(/:.*/, '')) + (d.includes(':') ? ` (${d.split(':').slice(1).join(':')})` : '')).join(', ')} (affects comparable auctions).</div>}
          <p className="small muted">Criteria: {sel.criteria.join('; ')}.</p>
          <div className="row wrap small">Categories:
            {sel.categories_available.map((c: string) => {
              const on = m.filter?.categories ? m.filter.categories.includes(c) : sel.rows.some((r: any) => r.category === c && r.included)
              return <label key={c} className="chip"><input type="checkbox" checked={on} onChange={() => {
                const cur = m.filter?.categories ?? sel.categories_available.filter((x: string) => sel.rows.some((r: any) => r.category === x && r.included))
                setCats(on ? cur.filter((x: string) => x !== c) : [...cur, c])
              }} />{c}</label>
            })}
            {m.filter?.categories && <button className="btn link" onClick={() => setCats(null)}>Reset to tender technology</button>}
          </div>
          {stats?.n > 0 && <>
            <div className="stats">
              <div><strong>{stats.clearing.min.toFixed(2)}–{stats.clearing.max.toFixed(2)}</strong><span>clearing tariff range (INR/kWh)</span></div>
              <div><strong title={String(stats.clearing.mean)}>{stats.clearing.mean.toFixed(4)}</strong><span>mean clearing tariff (INR/kWh)</span></div>
              <div><strong title={String(stats.clearing.sd)}>{stats.clearing.sd != null ? stats.clearing.sd.toFixed(3) : 'unavailable'}</strong><span>standard deviation (INR/kWh)</span></div>
              <div><strong>{stats.n}</strong><span>auctions</span></div>
            </div>
            <DotStrip title="Clearing (highest winning) tariff per comparable auction" xLabel="INR/kWh" fmt={(v) => v.toFixed(2)}
                      items={stats.per_auction.filter((a: any) => a.clearing != null).map((a: any) => ({ v: a.clearing, label: `${a.auction_id} (${a.date ?? 'no date'})` }))} />
            {Object.keys(stats.clearing_by_year ?? {}).length > 0 && <table className="grid-table small" data-testid="tariff-trend"><caption className="muted">Clearing tariff by auction year (mean of comparable auctions; few points per year, so no trend is extrapolated)</caption>
              <thead><tr><th>Year</th><th className="num">Auctions</th><th className="num">Mean clearing (INR/kWh)</th></tr></thead>
              <tbody>{Object.entries(stats.clearing_by_year).map(([y, v]: any) => <tr key={y}><td>{y}</td><td className="num">{v.n}</td><td className="num" title={String(v.mean)}>{Number(v.mean).toFixed(4)}</td></tr>)}</tbody></table>}
            <p className="small muted">{stats.wording}</p>
            <details className="small"><summary>Comparable auctions one by one ({stats.per_auction.length})</summary>
            <table className="grid-table"><thead><tr><th>Auction</th><th>Date</th><th className="num">Offered MW</th><th className="num">Bidders</th><th className="num">Subscription</th><th className="num">L1</th><th className="num">Clearing</th><th></th></tr></thead>
              <tbody>{stats.per_auction.map((a: any) => <tr key={a.auction_id}><td className="mono">{a.auction_id}</td><td>{a.date ?? '–'}</td><td className="num">{fmt(a.capacity_offered_mw)}</td>
                <td className="num">{a.bidders}</td><td className="num">{a.subscription != null ? Number(a.subscription).toFixed(2) + '×' : '–'}</td><td className="num">{a.l1 != null ? Number(a.l1).toFixed(2) : '–'}</td><td className="num">{a.clearing != null ? Number(a.clearing).toFixed(2) : '–'}</td>
                <td><button className="btn link" onClick={() => api.marketAuction(pid, a.auction_id).then(setStack).catch(setErr)}>Bids</button></td></tr>)}</tbody></table></details>
          </>}
          <details className="small"><summary>Excluded auctions ({sel.rows.filter((r: any) => !r.included).length})</summary>
            <ul>{sel.rows.filter((r: any) => !r.included).map((r: any) => <li key={r.auction_id}><span className="mono">{r.auction_id}</span>: {[...r.reasons, ...r.pending_decisions.map((p: string) => 'waiting for decision ' + p)].join('; ')}</li>)}</ul></details>
        </section>
      )}
      {m?.status === 'analyzed' && (showRecords ? <Records pid={pid} onHide={() => setShowRecords(false)} /> : (
        <section className="card row"><span className="muted small">Individual auction and bid records (original and normalised values) are available for inspection.</span><span className="spacer" />
          <button className="btn secondary" onClick={() => setShowRecords(true)}>Show records</button></section>))}

      {stack && (
        <section className="card"><div className="row"><h3>Bids in {stack.auction?.auction_id?.original ?? ''}</h3><span className="spacer" /><button className="btn ghost" onClick={() => setStack(null)}>Close</button></div>
          <table className="grid-table"><thead><tr><th>Bidder</th><th className="num">Quoted MW</th><th className="num">First round</th><th className="num">Final</th><th className="num">Awarded MW</th><th>Source row</th></tr></thead>
            <tbody>{stack.bids.map((b: any, i: number) => <tr key={i}><td>{b.bidder?.display ?? b.bidder?.original}</td><td className="num">{fmt(b.quoted_capacity_mw?.value)}</td>
              <td className="num">{fmt(b.first_round_tariff?.value)}{b.first_round_tariff?.transformation && <Pill kind="neutral" title={b.first_round_tariff.transformation}>converted</Pill>}</td>
              <td className="num">{fmt(b.final_tariff?.value)}</td><td className="num">{fmt(b.capacity_awarded_mw?.value)}</td><td className="mono small">{b._ref.sheet} r{b._ref.row_index}</td></tr>)}</tbody></table></section>
      )}
    </div>
  )
}


function Records({ pid, onHide }: { pid: string; onHide: () => void }) {
  const [level, setLevel] = useState<'bid' | 'auction'>('bid')
  const [offset, setOffset] = useState(0)
  const [auction, setAuction] = useState('')
  const [flagged, setFlagged] = useState(false)
  const [data, setData] = useState<any>(null)
  const [err, setErr] = useState<unknown>(null)
  const limit = 25
  useEffect(() => {
    const q = new URLSearchParams({ level, offset: String(offset), limit: String(limit), ...(auction ? { auction_id: auction } : {}), ...(flagged ? { flagged_only: 'true' } : {}) })
    fetch(`/api/projects/${pid}/market/records?${q}`, { credentials: 'same-origin', headers: { 'X-Percollate-CSRF': '1' } })
      .then((r) => r.json()).then((d) => { setData(d); setErr(null) }).catch(setErr)
  }, [pid, level, offset, auction, flagged])
  const cols: string[] = data?.records?.length ? Array.from(new Set(data.records.flatMap((r: any) => Object.keys(r.fields)))) as string[] : []
  return (
    <section className="card" data-testid="records">
      <div className="row"><h3>Records (original → normalised)</h3><span className="spacer" />
        <select value={level} onChange={(e) => { setLevel(e.target.value as any); setOffset(0) }} aria-label="Level"><option value="bid">bids</option><option value="auction">auctions</option></select>
        <input placeholder="auction id" value={auction} onChange={(e) => { setAuction(e.target.value.trim()); setOffset(0) }} style={{ maxWidth: 180 }} />
        <label className="chip"><input type="checkbox" checked={flagged} onChange={(e) => { setFlagged(e.target.checked); setOffset(0) }} /> changed or flagged only</label>
        <button className="btn ghost" onClick={onHide}>Hide records</button></div>
      <ErrorBanner error={err} />
      {data && <>
        <div style={{ overflowX: 'auto' }}><table className="grid-table small"><thead><tr><th>Source</th>{cols.map((c) => <th key={c}>{c}</th>)}<th>Flags</th></tr></thead>
          <tbody>{data.records.map((r: any, i: number) => <tr key={i}><td className="mono">{r.source.sheet} r{r.source.row_index}</td>
            {cols.map((c) => { const f = r.fields[c]; if (!f) return <td key={c}>–</td>
              const changed = f.transformation || (f.value !== f.original && f.value != null && typeof f.original === 'string' && c.includes('date'))
              return <td key={c} title={f.transformation ?? ''} className={f.pending || f.implausible ? 'warn-text' : ''}>{String(f.original ?? '–')}{changed ? <> → <strong>{String(f.value)}</strong></> : null}</td> })}
            <td>{r.flags.map((x: string) => <Pill key={x} kind="warn">{words(x)}</Pill>)}</td></tr>)}</tbody></table></div>
        <div className="row small"><span className="muted">{data.total ? `${offset + 1}–${Math.min(offset + limit, data.total)} of ${data.total}` : 'no records'}</span><span className="spacer" />
          <button className="btn ghost" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}>‹ Previous</button>
          <button className="btn ghost" disabled={offset + limit >= data.total} onClick={() => setOffset(offset + limit)}>Next ›</button></div>
      </>}
    </section>
  )
}
