import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, waitForRun } from '../api/client'
import { multiple, pct } from '../lib/format'
import { openBlocking, reviewDecisions } from './decisions'
import { errorText } from './ProjectJourney'
import { plainError, useJourney } from './state'

const rs = (v: number, d = 2) => `₹${v.toFixed(d)}`
const near = (a: unknown, b: unknown, eps = 1e-9) => typeof a === 'number' && typeof b === 'number' && Math.abs(a - b) < eps

/** Screen 4: proposed capacity and minimum acceptable equity IRR in; the backend's recommendation, its reasons and risks out. */
export function DecisionPage() {
  const { data, refresh, allReady, simulating } = useJourney()
  const pid = data.project.id
  const rules = data.tender?.rules ?? {}
  const st = data.settings?.settings ?? {}
  const modelCap = data.semantic?.concepts?.capacity_ac_mw?.selected?.value
  const modelTarget = data.readiness?.settings?.target_equity_irr
  const [cap, setCap] = useState<string>(String(st.capacity_mw ?? (typeof modelCap === 'number' ? modelCap : rules.min_bid_mw ?? '')))
  const [irr, setIrr] = useState<string>(st.target_equity_irr != null ? String(+(st.target_equity_irr * 100).toFixed(4)) : typeof modelTarget === 'number' ? String(+(modelTarget * 100).toFixed(4)) : '')
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [blockers, setBlockers] = useState<any[] | null>(null)
  const [comp, setComp] = useState<any>(null)
  const latest = data.latest
  const res = latest?.results; const rec = res?.recommendation; const ev = rec?.evidence ?? {}
  const capN = Number(cap); const irrN = Number(irr) / 100
  const ranWith = rec ? { cap: ev.capacity_mw, target: res.targets?.target_equity_irr } : null
  const matches = !!ranWith && near(ranWith.cap, capN) && near(ranWith.target, irrN, 1e-7)
  const stale = !!rec && (!matches || latest.up_to_date === false)
  const review = reviewDecisions(data)
  const openN = openBlocking(review)
  const valid = Number.isFinite(capN) && capN > 0 && Number.isFinite(irrN) && irr !== '' && irrN > 0 && irrN < 1

  // Total EMD and performance guarantee at the capacity the recommendation used (tender compliance check, backend).
  const compCap = rec ? ev.capacity_mw : null
  useEffect(() => {
    if (!compCap || data.tender?.status !== 'analyzed') { setComp(null); return }
    api.compliance(pid, compCap).then(setComp).catch(() => setComp(null))
  }, [pid, compCap, data.tender?.status])

  async function calculate() {
    setRunning(true); setError(null); setBlockers(null)
    try {
      await api.bidSaveSettings(pid, { capacity_mw: capN, target_equity_irr: irrN })
      let run
      try { run = await api.bidSimulate(pid) } catch (e) {
        if (e instanceof ApiError && Array.isArray(e.body.details?.blockers)) { setBlockers(e.body.details.blockers as any[]); await refresh(); return }
        throw e
      }
      const done = run.status === 'pending' || run.status === 'running' ? await waitForRun(pid, run.id) : run
      if (done.status !== 'succeeded' && done.status !== 'partial') setError(new Error(plainError(done.error ?? (done.results?.blocking_issues?.[0] ?? null))))
      await refresh()
    } catch (e) { setError(e) } finally { setRunning(false) }
  }

  const capHint = rules.min_bid_mw != null && rules.max_bid_mw != null
    ? `The tender allows ${rules.min_bid_mw}–${rules.max_bid_mw} MW${rules.capacity_step_mw ? ` in ${rules.capacity_step_mw} MW steps` : ''}.` : 'The tender’s capacity limits could not be read.'
  const busy = running || simulating
  const notReady = !allReady || openN > 0
  return (
    <>
      <section className="j-intro">
        <div className="j-eyebrow">Decision</div>
        <h1>Should we bid, and at what tariff?</h1>
        <p>Set the proposed capacity and the minimum return the company will accept. Everything else comes from the reviewed files.</p>
      </section>
      <section className="j-decision-layout">
        <div>
          <form className="j-inputs" onSubmit={(e) => { e.preventDefault(); if (valid && !busy && !notReady) calculate() }} aria-label="Bid inputs">
            <div className="j-input-row">
              <div className="j-input-head"><label htmlFor="j-cap"><strong>Proposed capacity</strong></label>
                <span><input id="j-cap" type="number" inputMode="decimal" min={0} step={rules.capacity_step_mw ?? 1} value={cap} onChange={(e) => setCap(e.target.value)} /><span className="j-input-unit">MW</span></span></div>
              <div className="j-muted j-small">{capHint}</div>
              {rules.min_bid_mw != null && rules.max_bid_mw != null && (
                <input type="range" aria-label="Proposed capacity slider" min={rules.min_bid_mw} max={rules.max_bid_mw} step={rules.capacity_step_mw ?? 1}
                       value={Number.isFinite(capN) ? capN : rules.min_bid_mw} onChange={(e) => setCap(e.target.value)} />)}
            </div>
            <div className="j-input-row">
              <div className="j-input-head"><label htmlFor="j-irr"><strong>Minimum acceptable equity IRR</strong></label>
                <span><input id="j-irr" type="number" inputMode="decimal" min={0} max={99} step={0.1} value={irr} onChange={(e) => setIrr(e.target.value)} /><span className="j-input-unit">%</span></span></div>
              <div className="j-muted j-small">The return below which the company should not bid.{typeof modelTarget === 'number' && st.target_equity_irr == null ? ` Pre-filled from the model’s own target (${pct(modelTarget, 1)}).` : ''}</div>
              <input type="range" aria-label="Minimum acceptable equity IRR slider" min={8} max={20} step={0.1} value={Number.isFinite(irrN) && irr !== '' ? Math.min(20, Math.max(8, irrN * 100)) : 14} onChange={(e) => setIrr(e.target.value)} />
            </div>
            <div className="j-actions">
              <button className="j-button primary" type="submit" disabled={!valid || busy || notReady}>
                {busy ? <><span className="j-spin" /> Preparing recommendation…</> : rec ? (stale ? 'Update recommendation' : 'Recalculate') : 'Calculate recommendation'}</button>
            </div>
            {busy && <p className="j-muted j-small" role="status">Recalculating your model across the tariff range and replaying the comparable auctions. This usually takes 10–30 seconds.</p>}
            {notReady && <p className="j-note">{!allReady ? 'The files are still being analysed.' : `${openN} item${openN > 1 ? 's' : ''} on the Review step need${openN > 1 ? '' : 's'} your decision first.`} <Link to={`/projects/${pid}/${!allReady ? 'files' : 'review'}`}>{!allReady ? 'See progress' : 'Go to Review'}</Link></p>}
            {blockers && <div className="j-blockers">{blockers.map((b, i) => <p key={i} className="j-error">{blockerText(b)}</p>)}</div>}
            {error ? <p className="j-error" role="alert">{errorText(error)}</p> : null}
          </form>
        </div>
        <Result stale={stale} matches={matches} comp={comp} />
      </section>
      <div className="j-actions j-footer">
        <Link className="j-button" to={`/projects/${pid}/review`}>Back</Link>
        <span className="j-footer-next">
          {!busy && (!rec ? <span className="j-muted j-small">No recommendation yet. You can come back to it later.</span>
            : stale ? <span className="j-muted j-small">{matches ? 'Your files changed since this was calculated.' : 'Your inputs changed and have not been recalculated.'}</span>
            : null)}
          <Link className={`j-button ${rec && !stale && !busy ? 'primary' : ''}`} to="/projects">Done</Link>
        </span>
      </div>
    </>
  )
}

function blockerText(b: any): string {
  const t: Record<string, string> = {
    ELIGIBILITY_FAILED: 'This capacity does not meet the tender’s requirements. ', TARGET_REQUIRED: 'Enter the minimum acceptable equity IRR.',
    CAPACITY_REQUIRED: 'Enter the proposed capacity.', INTERPRETATION_REQUIRED: 'A tender question on the Review step needs your decision.',
    DATA_DECISION_REQUIRED: 'An auction-data question on the Review step needs your decision.', MARKET_ANALYSIS_PENDING: 'The auction history is being re-checked with your decision; try again in a moment.',
    GRID_EMPTY: 'No tariff range could be derived from the comparable auctions.',
  }
  if (b.code === 'ELIGIBILITY_FAILED') return t.ELIGIBILITY_FAILED + String(b.message).replace(/^The bid fails tender requirements:\s*/, '')
  return t[b.code] ?? b.message
}

function Result({ stale, matches, comp }: { stale: boolean; matches: boolean; comp: any }) {
  const { data } = useJourney()
  const pid = data.project.id
  const latest = data.latest; const res = latest?.results; const rec = res?.recommendation
  const facts = useMemo(() => (rec ? decisionFacts(res, comp) : null), [res, rec, comp])
  if (!rec || !facts) return (
    <div className="j-result neutral" data-testid="result" aria-live="polite">
      <div className="j-eyebrow">Recommendation</div>
      <p className="j-result-copy j-muted">Enter the proposed capacity and your minimum equity IRR, then calculate. Percollate recalculates your model across the tariff range and replays the comparable auctions under this tender’s rules.</p>
    </div>)
  const { outcome } = facts
  const cls = outcome === 'BID_RANGE' ? 'bid' : outcome === 'NO_BID' ? '' : 'neutral'
  return (
    <div className={`j-result ${cls} ${stale ? 'stale' : ''}`} data-testid="result" aria-live="polite">
      <div className="j-eyebrow">Recommendation · {facts.cap} MW at {facts.target} minimum equity IRR</div>
      {stale && <p className="j-note j-stale-note">{matches ? 'Your files or decisions changed since this was calculated.' : 'You changed the inputs.'} Update the recommendation to see the new result.</p>}
      <div className="j-result-word">{facts.word}</div>
      {facts.range && <div className="j-result-range j-mono">{facts.range}</div>}
      <p className="j-result-copy">{facts.headline}</p>
      {facts.story.length > 0 && (
        <div className="j-story" data-testid="in-short"><h2>In short</h2>
          <ol>{facts.story.map((x, i) => <li key={i}>{x}</li>)}</ol></div>)}
      <div className="j-numbers">
        {facts.numbers.map((n) => (
          <div key={n.k} className={`j-number ${n.gap ? 'gap' : ''}`}><span>{n.k}</span><strong className="j-mono">{n.v}</strong>{n.sub && <span className="j-muted j-small">{n.sub}</span>}</div>))}
      </div>
      <div className="j-why"><h2>How your minimum return changes the answer</h2>{facts.why.map((p, i) => <p key={i}>{p}</p>)}</div>
      <div className="j-risks"><h2>What you should know before acting</h2>
        {facts.risks.map((r, i) => (
          <div key={i} className="j-risk"><span className={`j-risk-mark ${r.ok ? 'ok' : ''}`} aria-hidden="true">{r.ok ? '✓' : '!'}</span>
            <div><strong>{r.title}</strong>{r.sub && <div className="j-muted j-small">{r.sub}</div>}</div></div>))}
      </div>
      <p className="j-evidence-line">Based on tender clauses, {res.engine?.scenarios ?? 'several'} recalculations of your workbook and a replay of {facts.n} comparable auctions. “Allocation in k of n” is a count of past auctions, not a probability of winning.{' '}
        <Link to={`/projects/${pid}/details/simulation`}>Source evidence and calculation details</Link></p>
    </div>
  )
}

interface Facts { outcome: string; word: string; range?: string; headline: string; cap: number; target: string; n: number; story: string[]
  numbers: { k: string; v: string; sub?: string; gap?: boolean }[]; why: string[]; risks: { title: string; sub?: string; ok?: boolean }[] }

/** Everything shown is read from the simulation result (and the compliance check for guarantee totals); only differences are formed here. */
function decisionFacts(res: any, comp: any): Facts {
  const rec = res.recommendation; const ev = rec.evidence ?? {}
  const t = res.targets?.target_equity_irr
  const be = res.continuous_breakeven?.tariff ?? ev.continuous_breakeven?.tariff
  const cc = ev.competitive_ceiling; const wa = ev.walk_away
  const n = ev.comparable_n ?? cc?.n
  const thr = Math.round((res.targets?.competitiveness_threshold ?? 0.5) * 100)
  const share = thr === 50 ? 'at least half' : `at least ${thr}%`
  const frontier: any[] = (res.frontier ?? []).filter((p: any) => !p.invalid)
  const at = (tariff: number | undefined) => frontier.find((p) => near(p.tariff, tariff, 1e-6))
  const out: Facts = { outcome: rec.outcome, word: '', headline: '', cap: ev.capacity_mw, target: pct(t, t != null && Math.round(t * 1000) === t * 1000 ? 1 : 2), n, story: [], numbers: [], why: [], risks: [] }
  const topTariff: number | undefined = ev.search_domain?.tariffs?.[1] ?? frontier[frontier.length - 1]?.tariff
  const topPoint = [...frontier].reverse().find((p) => p.equity_irr != null)

  if (rec.outcome === 'BID_RANGE') {
    out.word = 'Bid range'; out.range = `${rs(rec.range_low)} – ${rs(rec.range_high)} /kWh`
    out.headline = 'Bids in this range earn the return you require and were low enough to win in past auctions.'
  } else if (rec.outcome === 'NO_BID') {
    out.word = 'No bid'
    out.headline = 'A tariff low enough to win would not earn the return you require.'
  } else {
    out.word = rec.outcome === 'INSUFFICIENT_EVIDENCE' ? 'Not enough evidence' : 'Cannot recommend yet'
    out.headline = rec.explanation
  }

  const req = be != null ? `${rs(be, 4)}/kWh` : wa?.tariff != null ? `${rs(wa.tariff)}/kWh` : topTariff != null ? `Above ${rs(topTariff)}/kWh` : 'Above the tariffs tested'
  out.numbers.push({ k: 'Required tariff', v: req,
    sub: be != null ? `Break-even for ${out.target} equity IRR, found by recalculating your model.${rec.walk_away_tariff != null ? ` At the tender’s two-decimal precision the lowest bid that meets it is ${rs(rec.walk_away_tariff)}.` : ''}`
      : rec.walk_away_tariff == null ? `${topTariff != null ? `${rs(topTariff)} is the highest tariff tested` : 'No tariff tested meets your minimum'}${topPoint ? `; there your model earns ${pct(topPoint.equity_irr)}, still below ${out.target}` : ''}.` : undefined })
  out.numbers.push({ k: 'Competitive boundary', v: cc ? `${rs(cc.tariff)}/kWh` : 'None found',
    sub: cc ? `Highest tariff that still won capacity in ${share} of the comparable auctions (allocation in ${cc.k_low}${cc.k_high !== cc.k_low ? `–${cc.k_high}` : ''} of ${cc.n}).`
      + (cc.k_high !== cc.k_low ? ` The range exists because ${cc.k_high - cc.k_low === 1 ? 'one auction depends' : `${cc.k_high - cc.k_low} auctions depend`} on a tie-break the data cannot settle; the boundary uses the lower count.` : '')
      : `No tariff won capacity in ${share} of the comparable auctions.` })
  if (rec.outcome === 'BID_RANGE') {
    out.numbers.push({ k: 'Available bidding room', v: `${rs(rec.range_high - rec.range_low)}/kWh`, gap: true, sub: `Between the lowest tariff that meets your return (${rs(rec.range_low)}) and the boundary (${rs(rec.range_high)}).` })
  } else if (rec.outcome === 'NO_BID' && cc) {
    const need = rec.walk_away_tariff ?? be
    if (need != null) out.numbers.push({ k: 'Gap to competitiveness', v: `${rs(need - cc.tariff)}/kWh`, gap: true,
      sub: `${rec.walk_away_tariff != null ? `Lowest qualifying bid ${rs(rec.walk_away_tariff)}` : `Required ${rs(be, 4)}`} minus the boundary ${rs(cc.tariff)}.` })
  }
  // Returns at the tariffs that frame the decision: the range ends for a bid range; the boundary otherwise.
  const points = rec.outcome === 'BID_RANGE' ? [rec.range_low, rec.range_high].filter((x, i, a) => a.indexOf(x) === i) : cc ? [cc.tariff] : []
  const ret = (f: (p: any) => string) => points.map((x: number) => { const p = at(x); return p ? `${f(p)} at ${rs(x)}` : null }).filter(Boolean).join(' · ')
  const eq = ret((p) => pct(p.equity_irr)); const pi = ret((p) => pct(p.project_irr)); const ds = ret((p) => multiple(p.min_dscr))
  if (eq) out.numbers.push({ k: 'Equity IRR', v: eq, sub: rec.outcome === 'NO_BID' ? `At the competitive boundary; your minimum is ${out.target}.` : undefined })
  if (pi && !pi.includes('unavailable')) out.numbers.push({ k: 'Project IRR', v: pi })
  if (ds && !ds.includes('unavailable')) out.numbers.push({ k: 'Minimum DSCR', v: ds })
  const chk = (id: string) => comp?.checks?.find((c: any) => c.id === id)
  const emd = chk('emd_per_mw'); const pbg = chk('pbg_per_mw')
  if (emd?.actual) out.numbers.push({ k: `Total EMD at ${ev.capacity_mw} MW`, v: plainInr(emd.actual), sub: emd.expected ? `${plainInr(emd.expected)} per the tender` : undefined })
  if (pbg?.actual) out.numbers.push({ k: `Total performance guarantee at ${ev.capacity_mw} MW`, v: plainInr(pbg.actual), sub: pbg.expected ? `${plainInr(pbg.expected)} per the tender` : undefined })

  // In short: the decision as a four-step story, in the order a bid manager reasons about it.
  if (rec.outcome === 'BID_RANGE' || rec.outcome === 'NO_BID') {
    out.story.push(cc ? `Past comparable auctions were won at up to ${rs(cc.tariff)}/kWh (in ${cc.k_low}${cc.k_high !== cc.k_low ? `–${cc.k_high}` : ''} of ${cc.n}).`
      : `No tariff won capacity in ${share} of the ${n ?? ''} comparable auctions.`.replace('  ', ' '))
    if (cc?.equity_irr != null) out.story.push(`At ${rs(cc.tariff)}/kWh your model earns ${pct(cc.equity_irr)} equity IRR.`)
    out.story.push(`Your minimum is ${out.target}. ` + (be != null ? `To earn it, your model needs ${rs(be, 4)}/kWh.`
      : topPoint ? `Even at ${rs(topPoint.tariff)}/kWh, the highest tariff tested, your model earns only ${pct(topPoint.equity_irr)}.` : 'No tariff tested earns it.'))
    out.story.push(rec.outcome === 'BID_RANGE'
      ? `So a bid from ${rs(rec.range_low)} to ${rs(rec.range_high)}/kWh earns your minimum and was low enough to win before.`
      : `So any tariff low enough to win earns less than your minimum: do not bid at ${out.target}.`
        + (cc?.equity_irr != null ? ` It becomes a bid only if you accept ${pct(cc.equity_irr)} or less, or the model’s costs fall.` : ''))
  }

  // Why, and why it moves with the target return.
  if (cc?.equity_irr != null) out.why.push(`The required tariff rises with the return you demand${ev.sensitivity?.equity_irr_change_per_0_01_tariff ? ` (each ${rs(0.01)}/kWh is worth about ${(ev.sensitivity.equity_irr_change_per_0_01_tariff * 100).toFixed(2)} percentage points of equity IRR)` : ''}. At the boundary of ${rs(cc.tariff)}/kWh your model returns ${pct(cc.equity_irr)}, so a minimum at or below ${pct(cc.equity_irr)} gives a bid range and a higher minimum gives no bid.`)
  if (!out.why.length) out.why.push(rec.explanation)

  // Risks and limits, from the evidence the backend recorded with this result.
  const disc = res.disclosure ?? ev.disclosure ?? {}
  const tc = ev.tender_compliance
  if (tc) {
    const failed = (tc.failed ?? []).length
    out.risks.push(failed ? { title: `${failed} tender requirement${failed > 1 ? 's are' : ' is'} not met at ${ev.capacity_mw} MW`, sub: (tc.failed ?? []).map((c: any) => c.title ?? c).join('; ') }
      : { ok: true, title: `Capacity and core tender rules are met at ${ev.capacity_mw} MW`, sub: `${tc.counts?.passed ?? 0} checks met.` })
    if (tc.unknown?.length) out.risks.push({ title: 'Could not be checked from these files', sub: tc.unknown.join('; ') + '.' })
  }
  if (disc.source_synthetic) out.risks.push({ title: 'Synthetic market history', sub: 'The auction file says it is synthetic. Use the boundary as context, not as a prediction.' })
  if (disc.like_for_like === false || (disc.like_for_like === undefined && disc.cni_examples_present === false))
    out.risks.push({ title: 'No directly comparable auction for this product', sub: `The boundary comes from ${n} broader auctions of the same technology.` })
  if ((ev.partial_award_risks ?? []).length) out.risks.push({ title: 'A partial award could miss your return', sub: ev.partial_award_risks.slice(0, 3).map((r: any) => `${r.mw} MW at ${rs(r.tariff)}: equity IRR ${pct(r.equity_irr)}`).join('; ') + '.' })
  const defects = ev.model?.health?.confirmed_defects ?? res.evidence?.model?.health?.confirmed_defects
  if (defects) out.risks.push({ title: `The financial model has ${defects} confirmed structural defect${defects > 1 ? 's' : ''}`, sub: 'Results use the model as uploaded. See the model details.' })
  out.risks.push({ title: 'Competitors are held at their past tariffs', sub: 'Real bidders would respond to your bid in the e-reverse auction; that is not modelled.' })
  return out
}

/** Compliance totals arrive as "INR 16.00 crore" or "INR 8.00 lakh/MW": shown with the rupee sign. */
function plainInr(s: string): string {
  return String(s).replace(/^INR\s*/, '₹').replace(/(\d+)\.00(\s)/, '$1$2').replace('/MW', ' per MW')
}
