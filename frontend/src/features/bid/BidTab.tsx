import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError } from '../../api/client'
import { ErrorBanner, Spinner } from '../../components/ui'
import type { Project } from '../../types/api'
import { CONCEPT_KIND, conceptValue, OUTCOME_TEXT, pct, pp, tariff, words } from '../../lib/format'
import { useWorkspace } from '../project/ProjectWorkspace'
import { fmt, Pill, useJob } from '../workbench/common'
import { LineChart } from './charts'
import { interpretationText, KeyFigures, leverName, OutcomeBanner } from './Outcome'

const OUTCOME: Record<string, { kind: string; text: string }> = {
  BID_RANGE: { kind: 'ok', text: 'Bid range' }, NO_BID: { kind: 'bad', text: 'No bid' },
  INSUFFICIENT_EVIDENCE: { kind: 'warn', text: 'Insufficient evidence' }, BLOCKED: { kind: 'neutral', text: 'Blocked' },
}
const BLOCKER: Record<string, string> = {
  INTERPRETATION_REQUIRED: 'Tender decision needed', DATA_DECISION_REQUIRED: 'Auction data decision needed', TARGET_REQUIRED: 'Target return needed',
  CAPACITY_REQUIRED: 'Bid capacity needed', ELIGIBILITY_FAILED: 'Tender eligibility not met',
}
const COUNT_WORD: Record<string, string> = { passed: 'met', failed: 'failed', unknown: 'cannot be checked', not_applicable: 'not applicable', blocked: 'blocked' }
function complianceText(counts: Record<string, number>) {
  return Object.entries(counts).filter(([, v]) => v).map(([k, v]) => `${v} ${COUNT_WORD[k] ?? words(k)}`).join(', ') + '.'
}

export function BidTab({ project, goTo }: { project: Project; goTo: (tab: string) => void }) {
  const pid = project.id
  const [ready, setReady] = useState<any>(null)
  const [latest, setLatest] = useState<any>(null)
  const [form, setForm] = useState<any>({})
  const touched = useRef<Set<string>>(new Set())        // fields the user edited: a background reload must not overwrite them (Phase 6A)
  const [err, setErr] = useState<unknown>(null)
  const [blocked, setBlocked] = useState<any>(null)
  const [sel, setSel] = useState<number | null>(null)
  const job = useJob()
  const { status: ws, refresh } = useWorkspace()
  const conceptName = (id: string) => ws.semantic?.concepts?.[id]?.name ?? words(id)
  const leverValue = (id: string, v: unknown) => {
    const c = ws.semantic?.concepts?.[id]
    if (c?.selected?.normalized?.status === 'applied') return `${fmt(v)}${c.selected.unit_text ? ' ' + c.selected.unit_text : ''}`
    return conceptValue(CONCEPT_KIND[id], v, c?.selected?.unit_text)
  }
  const load = useCallback(async () => {
    try {
      const [r, l, s] = await Promise.all([api.bidReadiness(pid), api.bidLatest(pid), api.bidSettings(pid)])
      setReady(r); setLatest(l)
      const st = s.settings
      const server: any = { capacity_mw: st.capacity_mw ?? '', target_equity_irr: st.target_equity_irr != null ? String(+(st.target_equity_irr * 100).toFixed(6)) : '',
                min_dscr_covenant: st.min_dscr_covenant ?? '', competitiveness_threshold: String(+(st.competitiveness_threshold * 100).toFixed(6)),
                min_comparables: st.min_comparables, tie_policy: st.tie_policy, market_shift: st.market_shift, view: st.view,
                grid_from: st.grid?.from ?? '', grid_to: st.grid?.to ?? '', grid_step: st.grid?.step ?? '0.01', alternative_capacities: (st.alternative_capacities ?? []).join(', '),
                allocation_counts_as: st.allocation_counts_as ?? 'any', min_allocation_share: String(+((st.min_allocation_share ?? 0.5) * 100).toFixed(4)),
                optional_partial_policy: st.optional_partial_policy ?? 'accept', partial_feasibility_required: !!st.partial_feasibility_required,
                net_worth_inr: s.profile?.net_worth_inr ?? '' }
      setForm((prev: any) => { const keep: any = {}; touched.current.forEach((k) => { if (k in prev) keep[k] = prev[k] }); return { ...server, ...keep } })
      setErr(null)
    } catch (e) { setErr(e) }
  }, [pid])
  useEffect(() => { load() }, [load])

  async function save() {
    const n = (v: any) => (v === '' || v == null ? null : Number(v))
    const body: any = { capacity_mw: n(form.capacity_mw), target_equity_irr: form.target_equity_irr === '' ? null : Number(form.target_equity_irr) / 100,
                        min_dscr_covenant: n(form.min_dscr_covenant), competitiveness_threshold: Number(form.competitiveness_threshold) / 100,
                        min_comparables: Number(form.min_comparables), tie_policy: form.tie_policy, market_shift: Number(form.market_shift || 0), view: form.view,
                        alternative_capacities: String(form.alternative_capacities || '').split(',').map((x) => x.trim()).filter(Boolean).map(Number) }
    if (form.grid_from !== '' && form.grid_to !== '') body.grid = { from: Number(form.grid_from), to: Number(form.grid_to), step: Number(form.grid_step || 0.01) }
    body.allocation_counts_as = form.allocation_counts_as; body.min_allocation_share = Number(form.min_allocation_share) / 100
    body.optional_partial_policy = form.optional_partial_policy; body.partial_feasibility_required = !!form.partial_feasibility_required
    try {
      await api.bidSaveSettings(pid, body)
      if (form.net_worth_inr !== '') await api.bidProfile(pid, { net_worth_inr: Number(form.net_worth_inr) })
      touched.current.clear()                                   // saved: the server values are now the user's values
      await load(); await refresh()
    } catch (e) { setErr(e) }
  }
  async function simulate() {
    setBlocked(null)
    await job.start('sim', async () => {
      try { return await api.bidSimulate(pid) } catch (e) {
        if (e instanceof ApiError && e.body.details?.recommendation) setBlocked(e.body.details)
        throw e
      }
    }, async () => { await load(); await refresh() })
  }
  const set = (k: string) => (e: any) => { touched.current.add(k); const v = e.target.value; setForm((prev: any) => ({ ...prev, [k]: v })) }
  if (!ready && !err) return <Spinner />
  const res = latest?.results
  const rec = res?.recommendation
  const fr: any[] = (res?.frontier ?? []).filter((p: any) => !p.invalid)
  const ev = rec?.evidence ?? {}
  const point = sel !== null ? fr[sel] : null
  const advSummary = [
    `ties ${({ conditional: 'shown as a range', lose: 'assumed lost', win: 'assumed won' } as any)[form.tie_policy] ?? form.tie_policy}`,
    `competitive at ≥ ${form.competitiveness_threshold || '?'}% of comparables`, `at least ${form.min_comparables} comparables`,
    Number(form.market_shift || 0) ? `market shift ${form.market_shift} INR/kWh` : 'no market shift',
    form.view === 'corrected' ? 'model with approved corrections' : 'original model',
    form.min_dscr_covenant !== '' && form.min_dscr_covenant != null ? `min DSCR ${form.min_dscr_covenant}×` : 'no DSCR covenant',
  ].join(' · ')
  return (
    <div className="stack">
      <ErrorBanner error={err} />
      {rec && (
        <section className="stack" data-testid="recommendation">
          <OutcomeBanner latest={latest} />
          <section className="card">
            <KeyFigures res={res} />
            <p className="small muted">“Allocation in k of n” counts the comparable historical auctions in which this bid would have received capacity when replayed under this tender’s rules. It is a historical frequency, not a probability of winning.</p>
          </section>
          <section className="card">
            <h3>Why</h3>
            {rec.binding_constraints.length > 0 && <p>Targets the bid must meet: {rec.binding_constraints.join('; ')}.</p>}
            {res.continuous_breakeven && <p className="small" data-testid="breakeven">The required tariff <strong>{tariff(res.continuous_breakeven.tariff, 4)}</strong> is a continuous break-even for the equity-IRR target, found by recalculating the model.
              {rec.walk_away_tariff != null ? <> The walk-away tariff {tariff(rec.walk_away_tariff)} is the lowest <em>evaluated</em> tariff on the {ev.search_domain?.step ?? ''} grid that meets the targets.</> : <> No evaluated tariff on the grid meets the targets.</>}</p>}
            {ev.tender_compliance && <p className="small" data-testid="tender-constraints">Tender constraints at {ev.capacity_mw} MW: {complianceText(ev.tender_compliance.counts)}
              {ev.tender_compliance.unknown?.length > 0 && <> Cannot be checked from these files: {ev.tender_compliance.unknown.join('; ')}.</>}
              {Object.keys(ev.tender_interpretations ?? {}).length > 0 && <> {Object.keys(ev.tender_interpretations).length} tender decisions you recorded are applied (listed under assumptions).</>}</p>}
            {rec.what_would_need_to_change.length > 0 && <><h4>What would need to change</h4><ul className="small">{rec.what_would_need_to_change.map((c: any, i: number) => <li key={i}><strong>{leverName(c.lever)}</strong>: {c.description}</li>)}</ul></>}
            {ev.partial_award_risks?.length > 0 && <div className="banner warn small">Partial awards that would miss the targets: {ev.partial_award_risks.slice(0, 5).map((r: any) => `${r.mw} MW at ${tariff(r.tariff)} (${r.acceptance.join('/') || 'acceptance unknown'}; equity IRR ${pct(r.equity_irr)})`).join('; ')}.</div>}
            {res.partial_scaling?.note && <p className="small">Partial awards: {res.partial_scaling.note}</p>}
            {ev.sensitivity?.equity_irr_change_per_0_01_tariff != null && <p className="small">Sensitivity: +0.01 INR/kWh changes the equity IRR by about {pp(ev.sensitivity.equity_irr_change_per_0_01_tariff, 3)} ({ev.sensitivity.basis}).</p>}
            {ev.remaining_risks?.length > 0 && <><h4>Remaining risks</h4><ul className="small">{ev.remaining_risks.map((r: string, i: number) => <li key={i}>{r}</li>)}</ul></>}
          </section>
          <section className="card">
            <Disclosure d={res.disclosure} engine={res.engine} res={res} />
            {ev.policy && <details className="small"><summary>Decision policy used in this run</summary><PolicyList policy={ev.policy} /></details>}
          </section>
        </section>
      )}

      <section className="card" data-testid="readiness">
        {ready?.ready ? <p className="row wrap small"><Pill kind="ok">ready to simulate</Pill>
            <span className="muted">{ready.comparable_n != null ? `${ready.comparable_n} comparable auctions` : ''}{ready.grid?.length ? ` · tariffs ${ready.grid[0]}–${ready.grid[ready.grid.length - 1]} INR/kWh (${ready.grid.length} points)` : ''}{ready.settings?.target_source && ready.settings.target_source !== 'bid settings' ? ` · target from ${ready.settings.target_source}` : ''}</span></p>
          : <><div className="row"><h3>Before the bid simulation can run</h3><span className="spacer" /><Pill kind="warn">{ready?.blockers?.length} item(s) to resolve</Pill></div>
            <ul className="issues">{(ready?.blockers ?? []).map((b: any, i: number) => (
              <li key={i} className="issue medium"><strong>{BLOCKER[b.code] ?? words(b.code.toLowerCase())}</strong>: {b.message}
                {b.code === 'INTERPRETATION_REQUIRED' && <button className="btn link" onClick={() => goTo('tender')}>Go to Tender</button>}
                {b.code === 'DATA_DECISION_REQUIRED' && <button className="btn link" onClick={() => goTo('market')}>Go to Market</button>}</li>))}</ul></>}
      </section>

      <section className="card" data-testid="bid-settings">
        <h3>Bid settings</h3>
        <p className="small muted">Your decision policies and assumptions, not statistically validated probabilities. The exact policy is stored with every simulation and recommendation.</p>
        <div className="fields">
          <label className="field">Bid capacity (MW)<input value={form.capacity_mw ?? ''} onChange={set('capacity_mw')} inputMode="decimal" placeholder="from model" /></label>
          <label className="field">Target equity IRR (%)<input value={form.target_equity_irr ?? ''} onChange={set('target_equity_irr')} inputMode="decimal" placeholder="e.g. 14" /></label>
          <label className="field">Tariff grid from<input value={form.grid_from} onChange={set('grid_from')} placeholder="auto" inputMode="decimal" /></label>
          <label className="field">to<input value={form.grid_to} onChange={set('grid_to')} placeholder="auto" inputMode="decimal" /></label>
          <label className="field">Tariff step<input value={form.grid_step} onChange={set('grid_step')} inputMode="decimal" /></label>
          <label className="field">Compare capacities (MW, comma)<input value={form.alternative_capacities} onChange={set('alternative_capacities')} placeholder="e.g. 100, 300" /></label>
        </div>
        <details className="advanced" data-testid="advanced-policy">
          <summary>Advanced decision policy <span className="small muted">({advSummary})</span></summary>
          <div className="fields">
            <label className="field">Ties without time stamps<select value={form.tie_policy} onChange={set('tie_policy')}>
              <option value="conditional">show as a range</option><option value="lose">assume lost</option><option value="win">assume won</option></select></label>
            <label className="field">Counts as an allocation<select value={form.allocation_counts_as} onChange={set('allocation_counts_as')}>
              <option value="any">any awarded MW</option><option value="full">full award only</option><option value="min_share">at least a share of the bid</option></select></label>
            {form.allocation_counts_as === 'min_share' && <label className="field">Minimum share of the bid (%)<input value={form.min_allocation_share} onChange={set('min_allocation_share')} inputMode="decimal" /></label>}
            <label className="field">Refusable partial awards<select value={form.optional_partial_policy} onChange={set('optional_partial_policy')}>
              <option value="accept">assume accepted</option><option value="refuse_if_below_target">refuse if below target</option></select></label>
            <label className="field">Min DSCR covenant<input value={form.min_dscr_covenant ?? ''} onChange={set('min_dscr_covenant')} inputMode="decimal" placeholder="optional" /></label>
            <label className="field">Competitiveness threshold (% of auctions)<input value={form.competitiveness_threshold ?? ''} onChange={set('competitiveness_threshold')} inputMode="decimal" /></label>
            <label className="field">Minimum comparables<input value={form.min_comparables ?? ''} onChange={set('min_comparables')} inputMode="numeric" /></label>
            <label className="field">Market shift (INR/kWh, your assumption)<input value={form.market_shift ?? 0} onChange={set('market_shift')} inputMode="decimal" /></label>
            <label className="field">Model view<select value={form.view} onChange={set('view')}><option value="original">original</option><option value="corrected">with approved corrections</option></select></label>
            <label className="field">Bidder net worth (INR)<input value={form.net_worth_inr} onChange={set('net_worth_inr')} inputMode="decimal" placeholder="for eligibility" /></label>
            <label className="chip"><input type="checkbox" checked={!!form.partial_feasibility_required} onChange={(e) => { touched.current.add('partial_feasibility_required'); const v = e.target.checked; setForm((prev: any) => ({ ...prev, partial_feasibility_required: v })) }} /> mandatory partial awards must meet the targets</label>
          </div>
        </details>
        <div className="row"><span className="spacer" /><button className="btn secondary" onClick={save}>Save settings</button>
          {job.busy && job.run && <button className="btn ghost" onClick={() => api.cancelRun(pid, job.run!.id).catch(() => {})}>Cancel</button>}
          <button className="btn primary" disabled={!!job.busy} onClick={simulate}>{job.busy ? 'Simulating…' : rec ? 'Re-run bid simulation' : 'Run bid simulation'}</button></div>
        {job.busy && job.run && <p className="small muted" role="status" data-testid="sim-progress">{job.run.status === 'pending' ? 'Queued…' : (job.run as any).progress?.stage ?? 'Running…'}
          {(job.run as any).progress?.total ? ` (${(job.run as any).progress.total} recalculations)` : ''}</p>}
        <ErrorBanner error={job.error} />
        {blocked && <div className="banner warn small">Blocked: {blocked.blockers.map((b: any) => b.message).join(' ')}</div>}
      </section>

      {fr.length > 0 && (
        <section className="card" data-testid="frontier">
          <h3>Bid frontier: each evaluated tariff</h3>
          <p className="small muted">{res.frontier[0]?.n} comparable auctions replayed; {res.engine.scenarios} model recalculations (LibreOffice). Tariffs in INR/kWh.</p>
          <LineChart title="Competitiveness: comparable auctions with an allocation (k of n)" xLabel="Final tariff (INR/kWh)" yLabel="auctions"
                     xFmt={(v) => v.toFixed(2)} yFmt={(v) => v.toFixed(0)} yMin={0} yMax={fr[0].n} step band integerY
                     points={fr.map((p) => ({ x: p.tariff, y: p.k_low, lo: p.k_low, hi: p.k_high, tip: `${p.tariff.toFixed(2)}: ${p.statement}` }))}
                     refs={[...(rec?.walk_away_tariff != null ? [{ x: rec.walk_away_tariff, label: `walk-away ${rec.walk_away_tariff.toFixed(2)}` }] : []),
                            { y: fr[0].n * res.targets.competitiveness_threshold, label: `threshold ${Math.round(res.targets.competitiveness_threshold * 100)}%` }]} />
          <p className="small muted">The line is the conservative count (ties lost); the shaded band reaches the count if ties without time stamps were won. Counts, not probabilities.</p>
          <LineChart title={`Equity IRR at ${res.recommendation.evidence?.capacity_mw ?? ''} MW (LibreOffice recalculation)`} xLabel="Tariff (INR/kWh)" yLabel="equity IRR"
                     xFmt={(v) => v.toFixed(2)} yFmt={(v) => (v * 100).toFixed(1) + '%'}
                     points={fr.map((p) => ({ x: p.tariff, y: p.equity_irr, tip: `${p.tariff.toFixed(2)}: equity IRR ${pct(p.equity_irr)}${p.min_dscr != null ? `, min DSCR ${p.min_dscr.toFixed(2)}×` : ''}` }))}
                     refs={[{ y: res.targets.target_equity_irr, label: `target ${pct(res.targets.target_equity_irr, 1)}` },
                            ...(ev.competitive_ceiling ? [{ x: ev.competitive_ceiling.tariff, label: `competitive ceiling ${ev.competitive_ceiling.tariff.toFixed(2)}` }] : [])]} />
          <table className="grid-table" data-testid="frontier-table">
            <thead><tr><th className="num">Tariff</th><th>Allocation in</th><th className="num">Full award</th><th className="num">Avg awarded MW</th><th className="num">Equity IRR</th><th className="num">Min DSCR</th><th>Targets</th><th></th></tr></thead>
            <tbody>{fr.map((p, i) => (
              <tr key={p.tariff} className={sel === i ? 'chosen' : ''}>
                <td className="num">{p.tariff.toFixed(2)}</td><td>{p.k_low === p.k_high ? p.k_low : `${p.k_low}–${p.k_high}`} of {p.n}</td>
                <td className="num">{p.full_low === p.full_high ? p.full_low : `${p.full_low}–${p.full_high}`}</td>
                <td className="num">{p.expected_mw_low.toFixed(0)}{p.expected_mw_high !== p.expected_mw_low ? `–${p.expected_mw_high.toFixed(0)}` : ''}</td>
                <td className="num">{pct(p.equity_irr)}</td><td className="num" title={p.min_dscr != null ? String(p.min_dscr) : undefined}>{p.min_dscr != null ? `${p.min_dscr.toFixed(2)}×` : '–'}</td>
                <td>{p.meets_financial_targets == null ? '–' : p.meets_financial_targets ? <Pill kind="ok">met</Pill> : <Pill kind="bad">missed</Pill>}
                  {p.partial_awards?.length > 0 && <span className="small muted"> · {p.partial_awards.length} partial size(s)</span>}</td>
                <td><button className="btn link" onClick={() => setSel(sel === i ? null : i)}>{sel === i ? 'Hide' : 'Auctions'}</button></td></tr>))}</tbody>
          </table>
          {point && <ReplayDetail pid={pid} point={point} res={res} />}
        </section>
      )}

      {res?.lever_summary?.length > 0 && (
        <section className="card" data-testid="levers"><h3>What would make the model competitive? (actual recalculations)</h3>
          <p className="small muted">Each step changes one confirmed model input at the competitive ceiling tariff ({tariff(res.lever_summary[0].tariff)}) and recalculates the workbook with LibreOffice.
            These are scenarios to investigate, not facts about achievable costs. Your target is never changed automatically. Each step cell shows the input value tried, then the resulting equity IRR (✓ when the targets are met).</p>
          <table className="grid-table"><thead><tr><th>Assumption</th><th>Cell</th><th className="num">Base</th>{Array.from({ length: Math.max(...res.lever_summary.map((z: any) => z.steps.length)) }, (_, i) => <th key={i} className="num">Step {i + 1}</th>)}<th>Result</th></tr></thead>
            <tbody>{res.lever_summary.map((l: any) => <tr key={l.concept}><td>{conceptName(l.concept)}</td><td className="mono">{l.cell}</td><td className="num" title={String(l.base_value)}>{leverValue(l.concept, l.base_value)}</td>
              {l.steps.map((x: any) => <td key={x.step} className="num" title={`step value ${x.step}`}>{x.step}: {pct(x.equity_irr)}{x.meets_financial_targets ? ' ✓' : ''}</td>)}
              {Array.from({ length: Math.max(0, Math.max(...res.lever_summary.map((z: any) => z.steps.length)) - l.steps.length) }, (_, i) => <td key={'pad' + i} />)}
              <td className="small">{l.statement}</td></tr>)}</tbody></table>
        </section>
      )}

      {res?.strategies?.length > 1 && (
        <section className="card" data-testid="strategies"><h3>Alternative capacities</h3>
          <table className="grid-table"><thead><tr><th className="num">Capacity</th><th>Outcome</th><th className="num">Walk-away tariff</th><th>Bid range</th><th>At walk-away</th><th>Most competitive tariff meeting targets</th></tr></thead>
            <tbody>{res.strategies.map((s: any) => <tr key={s.capacity_mw}><td className="num">{s.capacity_mw} MW</td><td><Pill kind={OUTCOME[s.outcome].kind}>{OUTCOME[s.outcome].text}</Pill></td>
              <td className="num">{s.walk_away_tariff != null ? s.walk_away_tariff.toFixed(2) : 'none'}</td><td>{s.range_low != null ? `${s.range_low.toFixed(2)}–${s.range_high.toFixed(2)}` : '–'}</td>
              <td>{s.at_walk_away ? `allocation in ${s.at_walk_away.k_low} of ${s.at_walk_away.n}, equity IRR ${pct(s.at_walk_away.equity_irr)}` : s.invalid ? s.invalid.map((x: any) => x.message).join(' ') : '–'}</td>
              <td>{s.most_competitive_meeting_targets ? `${s.most_competitive_meeting_targets.tariff.toFixed(2)} (allocation in ${s.most_competitive_meeting_targets.k_low} of ${s.most_competitive_meeting_targets.n})` : 'none'}</td></tr>)}</tbody></table>
          <p className="small muted">Tariffs in INR/kWh. Each capacity is simulated with the same targets and policy.</p></section>
      )}
      {latest?.history?.length > 1 && <details className="card small"><summary>Earlier simulations ({latest.history.length})</summary><ul>{latest.history.slice().reverse().map((h: any) => <li key={h.run_id}>{new Date(h.at).toLocaleString()} · {h.capacity_mw} MW · ties {h.tie_policy} · <strong>{OUTCOME_TEXT[h.outcome] ?? h.outcome}</strong></li>)}</ul></details>}
    </div>
  )
}

function Disclosure({ d, engine, res }: { d: any; engine: any; res: any }) {
  if (!d) return null
  return (
    <details className="small" data-testid="disclosure" open>
      <summary><strong>Assumptions and evidence</strong></summary>
      <ul>
        <li>{d.source_synthetic ? 'The auction history declares itself synthetic: results describe that dataset, not the real market.' : 'Auction history as uploaded.'}</li>
        {(d.like_for_like === false || (d.like_for_like === undefined && !d.cni_examples_present)) && <li>The comparable auctions are not the same product as the tender (e.g. no C&amp;I auctions for a C&amp;I tender): they are the closest available.</li>}
        <li>Comparability: {d.comparability_criteria.join('; ')}.</li>
        {d.historical_rule_differences.map((x: string, i: number) => <li key={i}>{x}</li>)}
        <li>{d.competitor_assumption}</li><li>{d.tie_assumption}</li><li>{d.partial_allocation_assumption}</li><li>{d.timing_limitations}</li>
        <li>Capacity used per auction: {d.capacity_mode}. Market shift: {res.market_shift} INR/kWh (your assumption).</li>
        {Object.keys(d.interpretations_used ?? {}).length > 0 && <li>Your tender decisions: <ul>{Object.entries(d.interpretations_used).map(([k, v]) => <li key={k}>{interpretationText(k, v)}</li>)}</ul></li>}
        <li>Financial results: {engine.scenarios} recalculations of the workbook{engine.failed ? `, ${engine.failed} failed` : ''}; {res.view === 'corrected' ? `model with ${res.correction_ids?.length ?? 0} approved correction set(s)` : 'original model'}. <span className="muted">Engine: <span className="mono">{engine.name}</span></span></li>
        {res.evidence?.model?.health?.confirmed_defects > 0 && <li>The financial model has {res.evidence.model.health.confirmed_defects} confirmed structural defect(s) (Model health); results use the model as {res.view === 'corrected' ? 'corrected' : 'uploaded'}.</li>}
      </ul>
    </details>
  )
}

function ReplayDetail({ pid, point, res }: { pid: string; point: any; res: any }) {
  const [trace, setTrace] = useState<any>(null)
  const [err, setErr] = useState<unknown>(null)
  async function showTrace(aid: string) {
    try {
      const st = await api.marketAuction(pid, aid)
      const bids = st.bids.filter((b: any) => b.final_tariff?.value != null && b.quoted_capacity_mw?.value != null).map((b: any, i: number) => ({
        id: `h${i}`, final_tariff: b.final_tariff.value + (res.market_shift || 0), capacity_mw: b.quoted_capacity_mw.value,
        ...(b.first_round_tariff?.value != null ? { first_round_tariff: b.first_round_tariff.value + (res.market_shift || 0) } : {}) }))
      const cap = point.per_auction.find((a: any) => a.auction_id === aid)
      bids.push({ id: 'ours', final_tariff: point.tariff, capacity_mw: res.recommendation.evidence.capacity_mw, first_round_tariff: point.tariff, ours: true })
      const out = await api.auctionCheck(pid, { bids, tender_capacity_mw: res.capacity_mode === 'historical' ? undefined : undefined, tie_policy: res.tie_policy,
                                                ...(res.capacity_mode === 'historical' && st.auction?.capacity_offered_mw?.value ? { tender_capacity_mw: st.auction.capacity_offered_mw.value } : {}) })
      setTrace({ aid, out, cap })
    } catch (e) { setErr(e) }
  }
  return (
    <div className="group">
      <h4>Historical replay at {point.tariff.toFixed(2)} INR/kWh</h4>
      <p className="small">{point.statement} Full: {point.full_low === point.full_high ? point.full_low : `${point.full_low}–${point.full_high}`} · partial: {point.partial_low ?? '–'} · none: {point.none_low ?? '–'} of {point.n}.</p>
      <ErrorBanner error={err} />
      <table className="grid-table small"><thead><tr><th>Auction</th><th className="num">Our award (MW)</th><th>Outcome</th><th>Partial acceptance</th><th className="num" title="S_E: successful-bidder capacity after elimination">S_E</th><th className="num" title="L1: lowest quoted tariff">L1</th><th className="num">Range bound</th><th></th></tr></thead>
        <tbody>{point.per_auction.map((a: any) => <tr key={a.auction_id}><td className="mono">{a.auction_id}</td><td className="num">{a.mw_low === a.mw_high ? fmt(a.mw_low) : `${fmt(a.mw_low)}–${fmt(a.mw_high)}`}</td>
          <td>{a.conditional ? <Pill kind="warn">depends on tie-break</Pill> : words(a.outcome)}</td><td>{a.acceptance_low ?? '–'}</td>
          <td className="num">{fmt(a.S_E)}</td><td className="num">{a.L1}</td><td className="num">{a.band_bound}</td>
          <td><button className="btn link" onClick={() => showTrace(a.auction_id)}>Trace</button></td></tr>)}</tbody></table>
      {trace && <div data-testid="trace"><h4>Execution trace: {trace.aid}</h4>
        <ol className="small">{(Array.isArray(trace.out.result.trace) ? trace.out.result.trace : trace.out.result.trace.worst_case).map((s: any, i: number) => <li key={i}><span className="mono">{s.step}</span> {s.detail.replace(/\bh\d+\b/g, (m: string) => 'bidder ' + m.slice(1))}</li>)}</ol>
        {trace.out.result.conditional && <p className="small muted">Worst case shown; the best case differs because the tie-break needs time stamps that the data does not contain.</p>}</div>}
    </div>
  )
}

/** Run's decision policy as readable rows (the full JSON is not shown by default). */
function PolicyList({ policy }: { policy: Record<string, unknown> }) {
  const rows = Object.entries(policy).filter(([k, v]) => k !== 'comparable_auctions' && v !== undefined)
  return <dl className="kv">{rows.map(([k, v]) => <FragmentRow key={k} k={words(k)} v={typeof v === 'object' ? JSON.stringify(v) : String(v)} />)}</dl>
}
function FragmentRow({ k, v }: { k: string; v: string }) { return <><dt>{k}</dt><dd className="small">{v}</dd></> }
