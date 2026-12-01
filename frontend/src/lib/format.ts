/** Shared financial formatting. Formatting follows the KNOWN meaning of a value (concept kind, unit, field), never its
 *  magnitude. Display only: callers keep the full-precision value (pass it to `title`/`data-value` where useful). */

export const NA = 'unavailable'

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

/** IRR / rate stored as a fraction (0.142107 → "14.21%"). */
export function pct(frac: unknown, digits = 2): string {
  return isNum(frac) ? `${(frac * 100).toFixed(digits)}%` : NA
}

/** Difference of two fractions in percentage points (−0.002614 → "−0.26 pp"). */
export function pp(fracDelta: unknown, digits = 2): string {
  if (!isNum(fracDelta)) return NA
  const v = fracDelta * 100
  return `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(digits)} pp`
}

/** Tariff with explicit currency and energy unit. 2 decimals by default (RfS precision); more for continuous results. */
export function tariff(v: unknown, digits = 2, unit = 'INR/kWh'): string {
  return isNum(v) ? `${v.toFixed(digits)} ${unit}` : NA
}

/** Coverage ratio such as DSCR (1.30928 → "1.31×"). */
export function multiple(v: unknown, digits = 2): string {
  return isNum(v) ? `${v.toFixed(digits)}×` : NA
}

export function mw(v: unknown, digits = 0): string {
  return isNum(v) ? `${v.toLocaleString('en-IN', { maximumFractionDigits: digits })} MW` : NA
}

export function years(v: unknown): string {
  return isNum(v) ? `${v.toLocaleString('en-IN', { maximumFractionDigits: 1 })} ${v === 1 ? 'year' : 'years'}` : NA
}

/** Plain number with Indian digit grouping and bounded decimals. */
export function num(v: unknown, digits = 2): string {
  return isNum(v) ? v.toLocaleString('en-IN', { maximumFractionDigits: digits }) : NA
}

/** Amount in rupees (absolute INR): lakh / crore wording where it reads better. */
export function inr(v: unknown): string {
  if (!isNum(v)) return NA
  const a = Math.abs(v)
  if (a >= 1e7) return `INR ${(v / 1e7).toLocaleString('en-IN', { maximumFractionDigits: 2 })} crore`
  if (a >= 1e5) return `INR ${(v / 1e5).toLocaleString('en-IN', { maximumFractionDigits: 2 })} lakh`
  return `INR ${v.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`
}

/** Concept kinds of the semantic catalogue (backend app/semantic/catalog.py). */
export const CONCEPT_KIND: Record<string, string> = {
  capacity_ac_mw: 'power', tariff: 'tariff', cuf: 'percent', degradation: 'percent', capex_total: 'currency', capex_per_mw: 'currency',
  opex_year1: 'currency', opex_escalation: 'percent', insurance: 'number', ppa_term: 'years', project_life: 'years', debt_amount: 'currency',
  debt_share: 'percent', interest_rate: 'percent', loan_tenor: 'years', tax_rate: 'percent', discount_rate: 'percent', target_return: 'percent',
  annual_generation: 'energy', revenue: 'currency', ebitda: 'currency', project_cash_flow: 'currency', equity_cash_flow: 'currency',
  project_irr: 'percent', equity_irr: 'percent', min_dscr: 'ratio', avg_dscr: 'ratio', npv: 'currency',
}

/**
 * Value of a model concept for display. `normalized` (from semantic discovery) is used for percentages stored as whole numbers
 * (e.g. 9.25 → 0.0925) - the decision whether a value is a whole-number percentage comes from discovery's evidence, not here.
 */
export function conceptValue(kind: string | undefined, value: unknown, unit?: string | null, normalized?: { value: number | null; status: string } | null): string {
  const k = kind ?? 'number'
  const v = normalized?.status === 'applied' && isNum(normalized.value) && k === 'percent' ? normalized.value : value
  if (!isNum(v)) return v == null || v === '' ? NA : String(v)
  switch (k) {
    case 'percent': return pct(v) + (unit && /\/\s*y(ea)?r|p\.?\s*a\.?|per\s+annum/i.test(unit) ? ' per year' : '')
    case 'ratio': return multiple(v)
    case 'tariff': return `${v.toFixed(unit && /mwh/i.test(unit) ? 0 : 2)}${unit ? ' ' + unit : ' INR/kWh'}`
    case 'power': return `${v.toLocaleString('en-IN', { maximumFractionDigits: 2 })}${unit ? ' ' + unit : ' MW'}`
    case 'years': return years(v)
    case 'currency': {
      const u = (unit ?? '').trim()
      if (/^(INR|Rs\.?|₹)\s*(cr|crores?)$/i.test(u)) return `INR ${num(v, 2)} crore`
      if (/^(INR|Rs\.?|₹)\s*lakhs?$/i.test(u)) return `INR ${num(v, 2)} lakh`
      return `${num(v, 2)}${u ? ' ' + u : ''}`
    }
    default: return `${num(v, 4)}${unit ? ' ' + unit : ''}`
  }
}

/** Humanise an internal identifier ("partial_award_granularity" → "partial award granularity"). */
export function words(id: string): string {
  return id.replace(/^(requirement|rule_absent):/, '').replace(/_/g, ' ').replace(/\s+/g, ' ').trim()
}

/** Humanised identifier with a capital first letter, for headings. */
export const sentence = (id: string) => { const w = words(id); return w.charAt(0).toUpperCase() + w.slice(1) }

export const OUTCOME_TEXT: Record<string, string> = {
  BID_RANGE: 'Bid range', NO_BID: 'No bid', INSUFFICIENT_EVIDENCE: 'Insufficient evidence', BLOCKED: 'Blocked',
}
