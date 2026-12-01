import type { ReactNode } from 'react'
import { NA, OUTCOME_TEXT, pct, tariff, words } from '../../lib/format'

/** Plain-language labels for the tender decisions the user records (ids and option values come from the backend). */
const INTERP: Record<string, { name: string; values: Record<string, string> }> = {
  'requirement:min_award_mw': { name: 'Minimum project size', values: { inclusive: 'a project of exactly the minimum is allowed', exclusive: 'a project must be larger than the minimum' } },
  price_band_rounding: { name: 'Successful-bidder range bound', values: { truncate: 'truncated to the tariff precision', round_half_up: 'rounded to the nearest', none: 'compared without rounding' } },
  partial_award_granularity: { name: 'Partial awards', values: { capacity_step: 'in multiples of the bid capacity step', any_mw: 'any whole number of MW', none: 'not modelled (full award or nothing)' } },
  cuf_band_basis: { name: 'CUF tolerance band', values: { relative: 'relative to the declared CUF', absolute: 'in absolute percentage points' } },
  'rule_absent:tariff_ceiling': { name: 'Tariff ceiling', values: { none: 'no tariff ceiling applies' } },
  era_extension_trigger: { name: 'e-RA auto-extension', values: {} },
}
export function interpretationText(id: string, value: unknown): string {
  const d = INTERP[id]
  const v = String(value)
  return `${d?.name ?? words(id)}: ${d?.values[v] ?? words(v)}`
}

const LEVER: Record<string, string> = {
  target_equity_irr: 'Accept a lower return', competitiveness_threshold: 'Accept lower historical competitiveness',
  returns: "Improve the project's returns", market: 'Market conditions', tariff_grid: 'Extend the tariff grid',
}
export const leverName = (id: string) => LEVER[id] ?? words(id)

const KIND: Record<string, string> = { BID_RANGE: 'ok', NO_BID: 'bad', INSUFFICIENT_EVIDENCE: 'warn', BLOCKED: 'blocked' }

/** The decision, first and unmistakable. Allocation counts are historical frequencies, never presented as probabilities. */
export function OutcomeBanner({ latest, children }: { latest: any; children?: ReactNode }) {
  const res = latest?.results; const rec = res?.recommendation
  if (!rec) return null
  const target = res.targets?.target_equity_irr
  const cap = rec.evidence?.capacity_mw
  const head = rec.outcome === 'BID_RANGE' ? <>Recommended bid range <span className="nowrap">{rec.range_low?.toFixed(2)}–{rec.range_high?.toFixed(2)} INR/kWh</span></>
    : rec.outcome === 'NO_BID' ? <>No bid at the {pct(target)} equity IRR target</>
    : rec.outcome === 'INSUFFICIENT_EVIDENCE' ? <>Insufficient evidence for a recommendation</>
    : <>Blocked: decisions or inputs are missing</>
  return (
    <section className={`outcome ${KIND[rec.outcome] ?? 'warn'}`} data-testid="outcome-banner">
      <div className="outcome-label">{OUTCOME_TEXT[rec.outcome] ?? rec.outcome}{cap ? ` · ${cap} MW` : ''}{!latest.up_to_date && <span className="pill warn">inputs changed since this run: re-run to refresh</span>}</div>
      <h2 className="outcome-head">{head}</h2>
      <p className="outcome-text">{rec.explanation}</p>
      {children}
    </section>
  )
}

/** Key figures, each with what it means. Continuous (recalculated) results are kept apart from evaluated tariff-grid results. */
export function KeyFigures({ res }: { res: any }) {
  const rec = res?.recommendation; if (!rec) return null
  const ev = rec.evidence ?? {}
  const be = res.continuous_breakeven ?? ev.continuous_breakeven
  const wa = ev.walk_away; const cc = ev.competitive_ceiling; const sd = ev.search_domain
  const thr = res.targets?.competitiveness_threshold
  const tiles: [string, string, string][] = [
    ['Target equity IRR', pct(res.targets?.target_equity_irr), res.targets?.target_source ? `from ${res.targets.target_source}` : ''],
    ['Required tariff', be?.tariff != null ? tariff(be.tariff, 4) : NA, be?.tariff != null ? 'continuous break-even for the target (model recalculated)' : 'not calculated in this run'],
    ['Walk-away tariff', rec.walk_away_tariff != null ? tariff(rec.walk_away_tariff) : 'none on the grid', wa ? `lowest evaluated tariff meeting the targets · allocation in ${wa.k_low}${wa.k_high !== wa.k_low ? '–' + wa.k_high : ''} of ${ev.comparable_n} comparable auctions` : 'no evaluated tariff meets the financial targets'],
    ['Competitive ceiling', cc?.tariff != null ? tariff(cc.tariff) : NA, cc ? `highest tariff with an allocation in ≥ ${Math.round((thr ?? 0) * 100)}% of comparables (${cc.k_low} of ${cc.n})` : 'no tariff reached the competitiveness threshold'],
    ['Evaluated tariffs', sd?.tariffs ? `${sd.tariffs[0].toFixed(2)}–${sd.tariffs[1].toFixed(2)} INR/kWh` : NA, sd?.step ? `step ${sd.step}` : ''],
    ['Comparable auctions', ev.comparable_n != null ? String(ev.comparable_n) : NA, 'historical auctions replayed under this tender\'s rules'],
  ]
  return (
    <div className="figures" data-testid="key-figures">
      {tiles.map(([k, v, sub]) => <div key={k} className="figure"><span className="figure-k">{k}</span><strong className="figure-v">{v}</strong>{sub && <span className="figure-sub">{sub}</span>}</div>)}
    </div>
  )
}
