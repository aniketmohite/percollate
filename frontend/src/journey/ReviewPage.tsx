import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { CONCEPT_KIND, conceptValue, inr, multiple, mw, pct, years } from '../lib/format'
import type { ConceptMapping } from '../types/api'
import { openBlocking, reviewDecisions, type DecisionItem } from './decisions'
import { ErrorText, SourceLinks, useSourceDrawer, type SourceRef } from './ProjectJourney'
import { useJourney, type Step } from './state'

/** Screen 3: what was understood from the three files, and only the questions that can change the recommendation. */
export function ReviewPage() {
  const { data, steps, allReady } = useJourney()
  const { open, drawer } = useSourceDrawer()
  const dec = reviewDecisions(data)
  const n = openBlocking(dec)
  const pid = data.project.id
  const intro = !allReady ? 'Some files are still being analysed. Findings appear here as each one finishes.'
    : n === 0 ? 'Nothing that changes the recommendation is waiting for you. Check the findings, then continue to the bid decision.'
    : n === 1 ? 'Confirm the important findings. One item needs your decision before the recommendation can be calculated.'
    : `Confirm the important findings. ${n} items need your decision before the recommendation can be calculated.`
  return (
    <>
      <section className="j-intro">
        <div className="j-eyebrow">Review</div>
        <h1>Here is what Percollate understood.</h1>
        <p>{intro}</p>
      </section>
      <Summary />
      <Decisions />
      <TenderSection step={steps.tender} open={open} />
      <ModelSection step={steps.model} />
      <MarketSection step={steps.market} />
      <div className="j-actions j-footer">
        <Link className="j-button" to={`/projects/${pid}/files`}>Back</Link>
        <span className="j-footer-next">
          {allReady && n > 0 && <span className="j-muted j-small">Answer the {n === 1 ? 'question' : `${n} questions`} above first.</span>}
          {allReady && n === 0 ? <Link className="j-button primary" to={`/projects/${pid}/decision`}>Continue to the bid decision</Link>
            : <button className="j-button primary" disabled>Continue to the bid decision</button>}
        </span>
      </div>
      {drawer}
    </>
  )
}

function Summary() {
  const { data, steps } = useJourney()
  const t = data.tender; const m = data.market; const w = data.workbook
  const reqs = (t?.requirements ?? []).filter((r: any) => r.kind !== 'missing').length
  const verified = w?.baseline?.display_verification
  return (
    <section className="j-summary" aria-label="Summary">
      <div><span className="j-muted j-small">Tender</span>
        {steps.tender.state === 'done' ? <><strong>{reqs} requirements found</strong><span className="j-good j-small">Each linked to its page</span></> : <Pending step={steps.tender} />}</div>
      <div><span className="j-muted j-small">Financial model</span>
        {steps.model.state === 'done' ? <><strong>{w?.baseline ? 'Baseline recalculated' : 'Model read'}</strong>
          <span className={`j-small ${verified === 'verified_against_cache' ? 'j-good' : 'j-flag'}`}>{VERIFY[verified ?? ''] ?? 'Not recalculated'}</span></> : <Pending step={steps.model} />}</div>
      <div><span className="j-muted j-small">Market history</span>
        {steps.market.state === 'done' ? <><strong>{m?.comparables?.n ?? 0} comparable auctions</strong>
          {m?.comparables?.like_for_like === false ? <span className="j-flag j-small">No direct match for this product</span> : <span className="j-good j-small">Same product as the tender</span>}</> : <Pending step={steps.market} />}</div>
    </section>
  )
}
const VERIFY: Record<string, string> = {
  verified_against_cache: 'Outputs match the workbook', recalculated_no_cache: 'Recalculated (the file had no saved values)',
  recalculated_cache_mismatch: 'Recalculated values differ from the file', acknowledged_unverified: 'Differences accepted by you',
}
function Pending({ step }: { step: Step }) {
  const { failure } = useJourney()
  if (step.state === 'no_file') return <><strong>No file yet</strong><span className="j-muted j-small">Upload it on the Files step</span></>
  if (step.state === 'failed' || step.state === 'blocked') return <><strong className="j-bad">Could not be read</strong><span className="j-small j-bad">{failure(step)}</span></>
  return <><strong><span className="j-spin" /> {step.activity}…</strong><span className="j-muted j-small">This usually takes under a minute</span></>
}

/* ------------------------------------------------------------------ decisions */
// Each question reads top to bottom: the question, what was found, why it matters, your answer, and (folded) the evidence.
function Decisions() {
  const { data, refresh } = useJourney()
  const { open, drawer } = useSourceDrawer()
  const d = reviewDecisions(data)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  if (!d.material.length && !d.details.length && !d.problems.length) return null
  const openN = openBlocking(d)
  const total = d.material.length + (d.details.length ? 1 : 0)
  async function act(fn: () => Promise<unknown>) {
    setBusy(true); setError(null)
    try { await fn(); await refresh() } catch (e) { setError(e) } finally { setBusy(false) }
  }
  const pendingDetails = d.details.filter((x) => !x.chosenId)
  const allRecommended = pendingDetails.every((x) => x.options.some((o) => o.recommended))
  return (
    <section className="j-section" data-testid="decisions">
      <div className="j-section-grid">
        <div>
          <h2>{openN ? 'Questions for you' : 'Your answers'}</h2>
          <p className="j-muted j-small">{openN
            ? `${openN} of ${total} still need${openN === 1 ? 's' : ''} an answer. The recommendation is calculated once all are answered.`
            : 'All answered. The recommendation uses these answers; you can change any of them.'}</p>
          <p className="j-muted j-small">Only questions that change the recommendation are asked here.</p>
        </div>
        <div className="j-questions">
          {d.problems.map((p, i) => <p key={i} className="j-error">{p}</p>)}
          {d.material.map((x, k) => <DecisionCard key={x.key} n={k + 1} item={x} busy={busy} act={act} open={open} />)}
          {d.details.length > 0 && (
            <article className={`j-q ${pendingDetails.length ? 'open' : 'answered'}`} data-testid="replay-details">
              <header className="j-q-head">
                <span className="j-q-num" aria-hidden="true">{d.material.length + 1}</span>
                <h3>{d.details.length === 1 ? 'One auction rule the tender leaves open' : `${d.details.length} auction rules the tender leaves open`}</h3>
                <Status answered={!pendingDetails.length} />
              </header>
              <dl className="j-q-facts">
                <dt>What we found</dt>
                <dd>The tender does not spell {d.details.length === 1 ? 'this rule' : 'these rules'} out. Each has a recommended answer that follows the tender’s own wording.</dd>
                <dt>Why it matters</dt>
                <dd>Percollate replays past auctions under this tender’s rules to see which tariffs would have won. These rules decide who wins at the edges, so they rarely change the answer much.</dd>
              </dl>
              {pendingDetails.length > 0 && (
                <div className="j-q-bulk">
                  <button className="j-button primary small" disabled={busy || !allRecommended}
                          onClick={() => act(async () => { for (const x of pendingDetails) { const r = x.options.find((o) => o.recommended); if (r) await x.choose(r.id) } })}>
                    Use the recommended answers</button>
                  <span className="j-muted j-small">You can still change any of them below.</span>
                </div>)}
              <ol className="j-q-rules">
                {d.details.map((x) => <li key={x.key}><DecisionCard item={x} busy={busy} act={act} open={open} compact /></li>)}
              </ol>
            </article>
          )}
          <ErrorText error={error} />
        </div>
      </div>
      {drawer}
    </section>
  )
}

function Status({ answered }: { answered: boolean }) {
  return answered ? <span className="j-q-status ok"><span aria-hidden="true">✓ </span>Answered</span>
    : <span className="j-q-status">Needs your answer</span>
}

function DecisionCard({ item, n, busy, act, open, compact = false }: { item: DecisionItem; n?: number; busy: boolean; act: (fn: () => Promise<unknown>) => void; open: (r: SourceRef) => void; compact?: boolean }) {
  const [editing, setEditing] = useState(false)
  const rec = item.options.find((o) => o.recommended)
  const chosen = item.options.find((o) => o.id === item.chosenId)
  const answered = !!item.chosenId
  const showOptions = editing || (!answered && !compact)
  const choose = (id: string) => act(async () => { await item.choose(id); setEditing(false) })
  const hasEvidence = item.evidence.length > 0 || (item.rows?.length ?? 0) > 0
  const Title = compact ? 'h4' : 'h3'
  return (
    <article className={`j-q ${answered ? 'answered' : 'open'} ${compact ? 'compact' : ''}`} data-testid={`decision-${item.key}`}>
      <header className="j-q-head">
        {!compact && <span className="j-q-num" aria-hidden="true">{n}</span>}
        <Title>{item.title}</Title>
        {!compact && <Status answered={answered} />}
      </header>
      {!compact ? (
        <dl className="j-q-facts">
          <dt>What we found</dt><dd>{item.found}</dd>
          <dt>Why it matters</dt><dd>{item.why}</dd>
        </dl>
      ) : <p className="j-q-compact-found">{item.found} {item.why}</p>}

      {!showOptions && (
        <div className="j-q-answer">
          <span className="j-q-label">{answered ? 'Your answer' : 'Recommended answer'}</span>
          <span className="j-q-answer-text">
            <strong>{answered ? item.chosen ?? chosen?.label : rec?.label ?? 'No recommendation'}</strong>
            {answered && chosen?.recommended && <span className="j-muted j-small"> · the recommended answer</span>}
            {answered && rec && !chosen?.recommended && <span className="j-flag j-small"> · not the recommended answer</span>}
          </span>
          {(item.options.length > 1 || !answered) && <button type="button" className="j-linkbtn" onClick={() => setEditing(true)}>{answered ? 'Change' : 'Choose differently'}</button>}
        </div>
      )}

      {showOptions && (
        <fieldset className="j-q-options" disabled={busy}>
          <legend className="j-q-label">{answered ? 'Change your answer' : 'Choose an answer'}</legend>
          {item.options.map((o) => (
            <button key={o.id} type="button" className="j-opt" aria-pressed={item.chosenId === o.id} onClick={() => choose(o.id)}>
              <span className="j-opt-dot" aria-hidden="true" />
              <span className="j-opt-text">
                <span className="j-opt-label">{o.label}{o.recommended && <span className="j-rec">Recommended</span>}</span>
                {o.hint && <span className="j-opt-hint">{o.hint}</span>}
              </span>
            </button>))}
          {item.recWhy && rec && <p className="j-q-note"><strong>Why we recommend “{rec.label}”:</strong> {item.recWhy}</p>}
          {item.alternative && <p className="j-q-note">{item.alternative}</p>}
          {editing && <button type="button" className="j-linkbtn j-q-cancel" onClick={() => setEditing(false)}>Cancel</button>}
        </fieldset>
      )}

      {hasEvidence && (
        <details className="j-q-evidence">
          <summary>Show where this comes from</summary>
          {item.evidence.length > 0 && (
            <ul className="j-q-quotes">
              {item.evidence.slice(0, 3).map((e, k) => (
                <li key={k}>
                  {e.page != null && <SourceLinks refs={[e]} open={open} max={1} />}
                  {e.text && <span>{e.cell ? `${e.cell}: ` : ''}{e.text}</span>}
                  {e.excerpt && <blockquote className="untrusted">“{e.excerpt.length > 260 ? e.excerpt.slice(0, 260) + '…' : e.excerpt}”</blockquote>}
                </li>))}
            </ul>)}
          {item.rows && item.rows.length > 0 && (
            <table className="j-q-table">
              <caption className="j-muted j-small">Values as recorded in the auction history file</caption>
              <thead><tr><th scope="col">Where</th><th scope="col">Column</th><th scope="col">Value</th></tr></thead>
              <tbody>{item.rows.map((r, k) => <tr key={k}><td>{r.where}</td><td>{r.what}</td><td>{r.value}</td></tr>)}</tbody>
            </table>)}
        </details>
      )}
    </article>
  )
}

/* ------------------------------------------------------------------ tender */
/** The tender's own wording of a value ("18 months after PPA signing") when it says more than the number; otherwise the fallback. */
function tenderWording(r: any, fallback: string): string {
  const o = r?.value?.original
  return typeof o === 'string' && /[a-z]{3,}/i.test(o.replace(/\b(?:months?|years?|MW|INR|lakh|crore|per)\b/gi, '')) ? `“${o}”` : fallback
}

function TenderSection({ step, open }: { step: Step; open: (r: SourceRef) => void }) {
  const { data } = useJourney()
  const t = data.tender
  const pid = data.project.id
  if (step.state !== 'done') return <Section title="Tender" sub="What constrains the bid"><Pending step={step} /></Section>
  const req = (id: string) => (t.requirements ?? []).find((r: any) => r.id === id)
  const val = (id: string) => req(id)?.value?.value
  const refs = (...ids: string[]): SourceRef[] => ids.flatMap((id) => (req(id)?.references ?? []).map((r: any) => ({ page: r.page, clause: r.clause, excerpt: r.excerpt })))
  const notFound = <span className="j-flag">Not found in the tender</span>
  const num = (v: unknown) => typeof v === 'number'
  const rules = t.rules ?? {}
  const ceilingDecision = (t.interpretations ?? []).find((i: any) => i.id === 'rule_absent:tariff_ceiling')?.decision
  const rows: [string, ReactNode, SourceRef[], string?][] = [
    ['Tendered capacity', num(val('tender_capacity_mw')) ? mw(val('tender_capacity_mw')) : notFound, refs('tender_capacity_mw')],
    ['Bid capacity allowed', num(val('min_bid_mw')) && num(val('max_bid_mw'))
      ? `${val('min_bid_mw')}–${val('max_bid_mw')} MW${num(val('capacity_step_mw')) ? `, in ${val('capacity_step_mw')} MW steps` : ''}` : notFound, refs('min_bid_mw', 'max_bid_mw', 'capacity_step_mw'), 'Minimum, maximum and increment'],
    ['PPA duration', num(val('ppa_term_years')) ? years(val('ppa_term_years')) : notFound, refs('ppa_term_years')],
    ['Minimum CUF', num(val('min_cuf_pct')) ? `${val('min_cuf_pct')}%` : notFound, refs('min_cuf_pct'), 'Declared capacity utilisation factor'],
    ['Commissioning period', num(val('scsd_months')) ? `${val('scsd_months')} months` : notFound, refs('scsd_months'), tenderWording(req('scsd_months'), 'From the scheduled commencement')],
    ['Earnest money deposit (EMD)', num(val('emd_per_mw')) ? `${inr(val('emd_per_mw'))} per MW` : notFound, refs('emd_per_mw')],
    ['Performance guarantee', num(val('pbg_per_mw')) ? `${inr(val('pbg_per_mw'))} per MW` : notFound, refs('pbg_per_mw')],
    ['Tariff ceiling', val('tariff_ceiling') != null ? `${Number(val('tariff_ceiling')).toFixed(2)} INR/kWh`
      : <span className="j-flag">{ceilingDecision ? 'Not stated; treated as none (your decision)' : 'Not stated in the tender'}</span>, refs('tariff_ceiling')],
  ]
  const auction: string[] = []
  if (rules.price_band_pct != null) auction.push(`Bids within ${+(rules.price_band_pct * 100).toFixed(2)}% of the lowest tariff can be selected.`)
  if (rules.effective_capacity_factor != null) auction.push(`At most ${+(rules.effective_capacity_factor * 100).toFixed(0)}% of the total qualified bid capacity is awarded, up to the tendered capacity.`)
  if (rules.eliminate_highest_before_auction) auction.push('The highest-priced bidder is eliminated before the e-reverse auction.')
  const partial: string[] = []
  const acc = rules.partial_mandatory_acceptance_pct
  if (rules.partial_awards_allowed) partial.push(`The last successful bidder can receive a partial award${acc == null ? '' : acc === 0 ? ' and must accept it' : `; it must accept one of at least ${+(acc * 100).toFixed(0)}% of its bid`}.`)
  if (rules.min_award_mw != null) partial.push(`The smallest project that can be awarded is ${rules.min_award_mw} MW.`)
  return (
    <Section title="Tender" sub={`What constrains the bid${t.identifier ? ` · ${t.identifier}` : ''}`} testid="review-tender">
      <div className="j-findings">
        {rows.map(([k, v, r, sub]) => (
          <div className="j-finding" key={k}>
            <div><strong>{k}</strong>{sub && <div className="j-muted j-small">{sub}</div>}<SourceLinks refs={r} open={open} /></div>
            <span className="j-value">{v}</span>
          </div>))}
        {auction.length > 0 && <div className="j-finding"><div><strong>Auction rules</strong><div className="j-small">{auction.join(' ')}</div>
          <SourceLinks refs={refs('price_band_pct', 'effective_capacity_factor', 'eliminate_highest_before_auction')} open={open} max={3} /></div><span /></div>}
        {partial.length > 0 && <div className="j-finding"><div><strong>Partial allocation</strong><div className="j-small">{partial.join(' ')}</div>
          <SourceLinks refs={refs('partial_mandatory_acceptance_pct', 'min_award_mw')} open={open} /></div><span /></div>}
      </div>
      <p className="j-more">{(t.requirements ?? []).filter((r: any) => r.kind !== 'missing').length} requirements were found{(t.requirements ?? []).some((r: any) => r.kind === 'missing') ? `; ${(t.requirements ?? []).filter((r: any) => r.kind === 'missing').length} expected item${(t.requirements ?? []).filter((r: any) => r.kind === 'missing').length > 1 ? 's are' : ' is'} not stated` : ''}. <Link to={`/projects/${pid}/details/tender`}>See all requirements with their quotations</Link></p>
    </Section>
  )
}

/* ------------------------------------------------------------------ financial model */
function ModelSection({ step }: { step: Step }) {
  const { data, refresh } = useJourney()
  const [fresh, setFresh] = useState<Record<string, unknown>>({})
  const [error, setError] = useState<unknown>(null)
  const pid = data.project.id
  const sid = data.sources.model?.document.id ?? ''
  const concepts = data.semantic?.concepts ?? {}
  const sel = (k: string) => { const c = concepts[k]; return c && (c.status === 'auto_resolved' || c.status === 'confirmed') ? c.selected : null }
  const outCells = ['equity_irr', 'project_irr', 'min_dscr'].map((k) => sel(k)?.cell).filter(Boolean) as string[]
  useEffect(() => {
    if (sid && data.workbook?.baseline && outCells.length)
      api.baselineValues(pid, sid, outCells).then((r) => setFresh(Object.fromEntries(r.values.map((v) => [v.cell, v.fresh])))).catch(() => setFresh({}))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid, sid, data.workbook?.baseline?.verification, outCells.join(',')])
  if (step.state !== 'done' && step.state !== 'blocked') return <Section title="Financial model" sub="What the return requires"><Pending step={step} /></Section>
  const out = (k: string) => { const s = sel(k); if (!s) return <span className="j-flag">Not found</span>; const v = s.cell in fresh ? fresh[s.cell] : s.value; return k === 'min_dscr' ? multiple(v) : pct(v) }
  const input = (k: string) => { const s = sel(k); return s ? conceptValue(CONCEPT_KIND[k], s.value, s.unit_text) : <span className="j-flag">Needs your decision</span> }
  const cellOf = (k: string) => { const s = sel(k); return s ? `${concepts[k].status === 'confirmed' ? 'Confirmed by you' : 'Identified'} · cell ${s.cell}${s.label ? ` (${s.label})` : ''}` : '' }
  const be = data.latest?.results?.continuous_breakeven
  const target = data.latest?.results?.targets?.target_equity_irr
  const material = data.issues.filter((i) => i.issue_class === 'confirmed_defect' || i.severity === 'high' || i.severity === 'critical')
  const others = data.issues.length - material.length
  const cuf = concepts.cuf as ConceptMapping | undefined
  const askCuf = cuf?.status === 'needs_confirmation' && cuf.recommended && (data.tender?.requirements ?? []).some((r: any) => r.id === 'min_cuf_pct' && r.kind !== 'missing')
  const recalculated = data.workbook?.baseline ? 'Recalculated by Percollate' : 'As saved in the file'
  const rows: [string, ReactNode, string][] = [
    ['Tariff input', input('tariff'), `${cellOf('tariff')}${sel('tariff') ? ' · the baseline tariff in the workbook' : ''}`],
    ['Capacity input', input('capacity_ac_mw'), cellOf('capacity_ac_mw')],
    ['Equity IRR', out('equity_irr'), `${sel('tariff') ? `At the model’s own tariff of ${conceptValue(CONCEPT_KIND.tariff, sel('tariff')!.value, sel('tariff')!.unit_text)} · ` : ''}${cellOf('equity_irr')} · ${recalculated}`],
    ['Project IRR', out('project_irr'), cellOf('project_irr')],
    ['Minimum DSCR', out('min_dscr'), cellOf('min_dscr')],
    ['Tariff required for your target return', be?.tariff != null ? <>{be.tariff.toFixed(4)} INR/kWh<div className="j-muted j-small" style={{ fontWeight: 400 }}>for {pct(target)} equity IRR</div></> : <span className="j-muted" style={{ fontWeight: 400 }}>Calculated on the Decision step</span>,
      be?.tariff != null ? 'Found by recalculating the model (latest calculation)' : 'You choose the target return in the next step'],
  ]
  return (
    <Section title="Financial model" sub={data.sources.model?.document.original_filename ?? ''} testid="review-model">
      {step.state === 'blocked' && <p className="j-error">{step.message}</p>}
      <div className="j-findings">
        {rows.map(([k, v, sub]) => <div className="j-finding" key={k}><div><strong>{k}</strong>{sub && <div className="j-muted j-small">{sub}</div>}</div><span className="j-value">{v}</span></div>)}
      </div>
      {askCuf && (
        <div className="j-decision" style={{ background: 'var(--j-soft)', borderLeftColor: 'var(--j-blue)' }} data-testid="confirm-cuf">
          <div className="j-tag muted">Optional · does not change the recommendation</div>
          <h3>Which cell holds the plant’s CUF?</h3>
          <p className="j-small">Confirming it lets Percollate check the tender’s minimum CUF. Several cells look like a CUF, so none is preselected.</p>
          <div className="j-choices">
            {cufCandidates(cuf!).map((x) => (
              <button key={x.cell} type="button" onClick={() => api.decideConcept(pid, sid, 'cuf', 'confirm', x.cell).then(refresh).catch(setError)}>
                {x.cell}{x.label ? ` · ${x.label}` : ''} · {conceptValue('percent', x.value, x.unit_text, x.normalized)}</button>))}
            <button type="button" onClick={() => api.decideConcept(pid, sid, 'cuf', 'not_present').then(refresh).catch(setError)}>The model has no CUF input</button>
          </div>
        </div>)}
      <ErrorText error={error} />
      <div className="j-more">
        <strong>Model health.</strong>{' '}
        {material.length ? <>{material.length} finding{material.length > 1 ? 's' : ''} to be aware of:</> : 'No material findings.'}
        {material.length > 0 && <ul className="j-sub-list j-small">{material.slice(0, 5).map((i) => <li key={i.id}>{i.description}{i.references[0]?.cell ? ` (${i.references[0].sheet}!${i.references[0].cell})` : ''}</li>)}</ul>}
        <div className="j-muted j-small" style={{ marginTop: 6 }}>{others > 0 ? `${others} other observation${others > 1 ? 's are' : ' is'} recorded with ${others > 1 ? 'their' : 'its'} cells. ` : ''}They do not stop the calculation; results use the model as uploaded. <Link to={`/projects/${pid}/details/model?tab=health`}>Open the model details</Link></div>
      </div>
    </Section>
  )
}

/* ------------------------------------------------------------------ market */
function MarketSection({ step }: { step: Step }) {
  const { data } = useJourney()
  const m = data.market
  const pid = data.project.id
  if (step.state !== 'done') return <Section title="Market history" sub="What looks competitive"><Pending step={step} /></Section>
  const c = m.comparables ?? {}; const st = m.statistics ?? {}
  const cats = Array.from(new Set((c.rows ?? []).filter((r: any) => r.included).map((r: any) => r.category))).join(', ')
  const cc = data.latest?.results?.recommendation?.evidence?.competitive_ceiling
  const productNote = (c.notes ?? []).find((x: string) => /not the same product|no c&i/i.test(x))
  const props = (m.proposals ?? []).filter((p: any) => p.material)
  const applied = props.filter((p: any) => p.decision === 'accept')
  const pendingOther = props.filter((p: any) => !p.decision && !(c.blocking_decisions ?? []).includes(p.id))
  const rows: [string, ReactNode, string, boolean?][] = [
    ['Tenders in the file', m.summary?.auctions ?? m.counts?.auctions, 'Source tenders'],
    ['Bid records', m.summary?.bids ?? m.counts?.bids, 'Individual bids with tariff and capacity'],
    ['Comparable auctions', c.n ?? 0, [cats, plainCriterion((c.criteria ?? [])[0])].filter(Boolean).join(' · ')],
    ['Directly comparable auctions for this product', c.like_for_like === false ? 0 : (c.n ?? 0), productNote ?? 'Same product as the tender', c.like_for_like === false],
    ['Winning tariffs in comparable auctions', st.n ? `${st.clearing.min.toFixed(2)}–${st.clearing.max.toFixed(2)} INR/kWh` : '–', 'Range of the highest winning tariff per auction'],
    ['Historical competitive boundary', cc ? `${cc.tariff.toFixed(2)} INR/kWh` : <span className="j-muted" style={{ fontWeight: 400 }}>Calculated on the Decision step</span>,
      cc ? `Highest tariff that still won capacity in at least half of the comparable auctions (${cc.k_low} of ${cc.n}), from the latest calculation` : 'Found by replaying the comparable auctions with your bid'],
  ]
  return (
    <Section title="Market history" sub="What looks competitive" testid="review-market">
      {m.synthetic_declared && <p className="j-note"><strong>The auction file says it is synthetic.</strong> Every market result describes this dataset, not the real market.</p>}
      <div className="j-findings">
        {rows.map(([k, v, sub, flag]) => <div className="j-finding" key={k}><div><strong>{k}</strong>{sub && <div className="j-muted j-small">{sub}</div>}</div><span className={`j-value ${flag ? 'j-flag' : ''}`}>{v}</span></div>)}
        <div className="j-finding"><div><strong>Data corrections</strong>
          <div className="j-small">{applied.length ? applied.map((p: any) => p.type === 'unit_conversion' && /paise/i.test(p.description) ? `Tariffs of ${p.auction_id ?? 'one auction'} converted from paise (your decision).` : `${p.description} (applied)`).join(' ') : 'None applied.'}
            {pendingOther.length > 0 && <> {pendingOther.length} other proposed correction{pendingOther.length > 1 ? 's do' : ' does'} not affect the comparable auctions.</>}</div></div>
          <span className="j-value">{applied.length}</span></div>
      </div>
      <p className="j-more j-muted j-small">“Allocation in k of n” counts past auctions in which a bid would have won capacity. It is a historical frequency, not a probability of winning. <Link to={`/projects/${pid}/details/market`}>Open the auction data and quality checks</Link></p>
    </Section>
  )
}

/** Comparability criteria carry the tender's technology tags in brackets ("(cni, ists, solar)"): shown without them. */
const plainCriterion = (t?: string) => (t ?? '').replace(/\s*\([^)]*\)\s*$/, '').replace(/^./, (ch) => ch.toUpperCase())

function cufCandidates(c: ConceptMapping) {
  return [c.recommended, ...(c.alternatives ?? [])].filter((x): x is NonNullable<typeof x> => !!x)
    .filter((x, i, a) => a.findIndex((y) => y.cell === x.cell) === i).slice(0, 3)
}

function Section({ title, sub, children, testid }: { title: string; sub?: string; children: ReactNode; testid?: string }) {
  return (
    <section className="j-section" data-testid={testid}>
      <div className="j-section-grid">
        <div><h2>{title}</h2>{sub && <span className="j-muted j-small">{sub}</span>}</div>
        <div style={{ minWidth: 0 }}>{children}</div>
      </div>
    </section>
  )
}
