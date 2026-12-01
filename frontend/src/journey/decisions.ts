import { api } from '../api/client'
import type { ConceptMapping } from '../types/api'
import { CONCEPT_KIND, conceptValue, words } from '../lib/format'
import type { JourneyData } from './state'

/**
 * The questions shown on the Review screen. Only questions that can change the recommendation are listed; the rest stay in the
 * detailed views. Every choice is recorded by the backend as the user's decision (nothing is decided silently). Where this module
 * names a "recommended" treatment, it is a reading the user still has to accept, chosen from the tender's own conventions.
 */
export interface Evidence { page?: number; clause?: string | null; excerpt?: string | null; cell?: string; text?: string }
export interface Option { id: string; label: string; recommended?: boolean; note?: string; /** What choosing it means, in a few words. */ hint?: string }
export interface EvidenceRow { where: string; what: string; value: string }
export interface DecisionItem {
  key: string
  source: 'tender' | 'market' | 'model'
  /** The question, asked in plain language. */
  title: string
  /** What Percollate found in the files. */
  found: string
  /** Why the answer changes the recommendation. */
  why: string
  /** Why the recommended answer is recommended. */
  recWhy?: string
  /** Cell-level evidence shown as a table (auction data). */
  rows?: EvidenceRow[]
  options: Option[]
  /** Text of the option currently chosen (decided), if any. */
  chosen?: string
  chosenId?: string
  evidence: Evidence[]
  blocks: boolean
  /** Extra guidance when no option covers the alternative (e.g. "upload the amendment"). */
  alternative?: string
  choose: (optionId: string) => Promise<unknown>
  undo?: () => Promise<unknown>
}

/** Replay details: questions about how past auctions are replayed that change results only at the margin (grouped, one action). */
const REPLAY_DETAIL = (i: any) => i.id === 'price_band_rounding' || i.id === 'partial_award_granularity' || i.reason === 'threshold_inclusivity'
  || (String(i.id).startsWith('rule_absent:') && i.id !== 'rule_absent:tariff_ceiling')

function recommendedOption(i: any, rules: any): string | undefined {
  const ids = (i.options ?? []).map((o: any) => o.option_id)
  const suggested = (i.options ?? []).find((o: any) => o.suggested)
  if (suggested) return suggested.option_id
  if (i.id === 'price_band_rounding') {
    const only = i.evidence?.consistent_with?.length === 1 ? i.evidence.consistent_with[0] : null
    return only ?? (rules?.tariff_precision_mode === 'truncate' ? 'truncate' : 'round_half_up')
  }
  if (i.id === 'partial_award_granularity' && ids.includes('capacity_step')) return 'capacity_step'
  if (i.reason === 'threshold_inclusivity' && ids.includes('inclusive')) return 'inclusive'
  if (String(i.id).startsWith('rule_absent:') && ids.length === 1) return ids[0]
  if (i.id === 'rule_absent:min_award_mw' && ids.includes('use_min_bid')) return 'use_min_bid'
  if (i.id === 'rule_absent:partial_mandatory_acceptance_pct' && ids.includes('all_mandatory')) return 'all_mandatory'
  return undefined
}

function tenderText(i: any, rules: any): { title: string; found: string; why: string; alternative?: string; recWhy?: string } {
  const band = rules?.price_band_pct != null ? `${+(rules.price_band_pct * 100).toFixed(2)}%` : 'x%'
  const clause = (i.references ?? [])[0]?.clause
  if (i.id === 'rule_absent:tariff_ceiling') return {
    title: 'Is there a maximum tariff you are allowed to bid?',
    found: 'The tender does not state a tariff ceiling anywhere.',
    why: 'A ceiling would put a hard cap on your bid. Without one, your bid is limited only by your minimum return and by the tariffs that have won past auctions.',
    alternative: 'Has an amendment set a ceiling? Add it on the Files step and the tender is read again.',
    recWhy: 'Nothing in the tender sets a ceiling.',
  }
  if (i.id === 'rule_absent:price_band_pct') return {
    title: 'Can a bid above the lowest price still win?',
    found: 'The tender sets no price range above the lowest bid (such as “within 2% of the lowest tariff”).',
    why: 'It decides which bids win when past auctions are replayed.',
    recWhy: 'With no range stated, capacity is filled from the cheapest bid upward.',
  }
  if (i.id === 'rule_absent:effective_capacity_factor') return {
    title: 'Is the whole tendered capacity awarded?',
    found: 'The tender does not cut the capacity awarded when few bidders take part.',
    why: 'It decides how much capacity past auctions hand out when they are replayed.',
    recWhy: 'No reduction is stated, so the full capacity is assumed.',
  }
  if (i.id === 'rule_absent:min_award_mw') return {
    title: 'Is there a smallest project that can be awarded?',
    found: 'The tender does not state a minimum award size.',
    why: 'It decides whether a small leftover amount of capacity can go to the last winner.',
    recWhy: 'Tenders normally do not award less than the smallest bid they accept.',
  }
  if (i.id === 'rule_absent:partial_mandatory_acceptance_pct') return {
    title: 'Must the last winner accept a partial award?',
    found: 'The tender allows partial awards but does not say whether a bidder can refuse one.',
    why: 'It decides whether the last winner in a replayed auction takes the leftover capacity.',
    recWhy: 'The tender gives no right to refuse.',
  }
  if (String(i.id).startsWith('rule_absent:')) return {
    title: String(i.question ?? '').replace(/:\s*not stated in the tender\..*$/i, '') + ': which rule applies?',
    found: 'The tender does not state this rule.',
    why: 'Past auctions are replayed under this tender’s rules, and this rule is needed to do that.',
    alternative: 'Has an amendment stated it? Add the amendment on the Files step.',
  }
  if (i.id === 'price_band_rounding') return {
    title: `How is the ${band} winning range rounded?`,
    found: `Bids within ${band} of the lowest tariff can win${clause ? ` (clause ${clause})` : ''}, but the tender does not say how that limit is rounded.${i.evidence?.page ? ` Its own example on page ${i.evidence.page} fits more than one reading.` : ''}`,
    why: 'It decides whether a bid sitting exactly on the limit wins or loses when past auctions are replayed.',
    recWhy: rules?.tariff_precision_mode === 'truncate' ? 'The tender cuts off extra decimal places in quoted tariffs, so the same is done for the limit.' : undefined,
  }
  if (i.id === 'partial_award_granularity') return {
    title: 'In what sizes can the last winner’s partial award be made?',
    found: `The tender allows a partial award to the last winning bidder${clause ? ` (clause ${clause})` : ''}, but does not say in what steps.`,
    why: 'It decides how much capacity the last winner receives when past auctions are replayed.',
    recWhy: 'Bids must already be made in these steps, so partial awards are assumed to follow them.',
  }
  if (i.reason === 'threshold_inclusivity') {
    const name = String(i.question ?? '').replace(/\s*\(.*?\)\s*/g, ' ').replace(/:\s*which statement applies\?$/i, '').trim()
    const limit = (i.options ?? []).map((o: any) => /exactly ([\d.]+ ?MW)/i.exec(o.text)?.[1]).find(Boolean)
    return {
      title: limit ? `${name}: is exactly ${limit} allowed?` : `${name}: is the minimum itself allowed?`,
      found: `The tender states this limit in two different ways${clause ? ` (clause ${clause})` : ''}.`,
      why: 'It matters only for an award exactly at the limit.',
      recWhy: '“Minimum” is normally read as “at least”.',
    }
  }
  return { title: i.question, found: i.reason && !/^[a-z_]+$/.test(i.reason) ? i.reason : 'The tender is inconsistent here.',
    why: 'Past auctions are replayed under this tender’s rules, and they need one reading.' }
}

/** Splits "Label (detail)" option texts from the tender analysis into a short label and a hint; replaces technical wording. */
function optionText(i: any, o: any): { label: string; hint?: string } {
  if (i.id === 'rule_absent:tariff_ceiling' && o.option_id === 'none') return { label: 'No ceiling: any tariff can be bid', hint: 'Use this unless an amendment says otherwise' }
  const PLAIN: Record<string, Record<string, { label: string; hint?: string }>> = {
    'rule_absent:price_band_pct': { none: { label: 'No: capacity is filled from the lowest price upward', hint: 'until the tendered capacity is used' } },
    'rule_absent:effective_capacity_factor': { full: { label: 'Yes: the full tendered capacity is awarded' } },
    'rule_absent:min_award_mw': { none: { label: 'No: any size can be awarded' }, use_min_bid: { label: 'Yes: the same as the minimum bid' } },
    'rule_absent:partial_mandatory_acceptance_pct': { all_mandatory: { label: 'Yes: a partial award must be accepted' }, all_optional: { label: 'No: the bidder may refuse it' } },
  }
  if (PLAIN[i.id]?.[o.option_id]) return PLAIN[i.id][o.option_id]
  const m = /^(.*?)\s*\(([^()]*)\)\s*$/.exec(String(o.text))
  let label = m ? m[1] : String(o.text); let hint = m ? m[2] : undefined
  if (hint && /^[\d.]+ ?MW$/i.test(hint)) { label = `${label} (${hint})`; hint = undefined }
  label = label.replace(/^Truncate to the tariff precision$/i, 'Cut off the extra decimals').replace(/^Round to the nearest$/i, 'Round to the nearest')
    .replace(/^No rounding: compare against the exact value$/i, 'Don’t round; use the exact limit').replace(/ in simulation$/i, '')
  return { label, hint }
}

export interface ReviewDecisions {
  /** Questions that can change the recommendation, shown one by one. */
  material: DecisionItem[]
  /** Replay details that block the calculation but change results only at the margin (accepted together). */
  details: DecisionItem[]
  /** Problems that are not choices (e.g. calculations unavailable). */
  problems: string[]
}

export function reviewDecisions(d: JourneyData): ReviewDecisions {
  const pid = d.project.id
  const material: DecisionItem[] = []; const details: DecisionItem[] = []; const problems: string[] = []
  const t = d.tender; const rules = t?.rules
  const blockingInterps = new Set<string>((d.readiness?.blockers ?? []).find((b: any) => b.code === 'INTERPRETATION_REQUIRED')?.interpretations ?? [])

  // Tender readings that change the auction replay (backend: affects "auction_simulation"). Compliance-only and information-only
  // questions do not change the recommendation; they remain in the tender details.
  if (t?.status === 'analyzed') {
    for (const i of t.interpretations ?? []) {
      if (!(i.affects ?? []).includes('auction_simulation')) continue
      const rec = recommendedOption(i, rules)
      const text = tenderText(i, rules)
      const item: DecisionItem = {
        key: `tender:${i.id}`, source: 'tender', title: text.title, found: text.found, why: text.why, alternative: text.alternative, recWhy: text.recWhy,
        options: (i.options ?? []).map((o: any) => ({ id: o.option_id, ...optionText(i, o), recommended: o.option_id === rec })),
        chosen: i.decision ? (() => { const o = (i.options ?? []).find((x: any) => x.option_id === i.decision.option_id); return o ? optionText(i, o).label : i.decision.option_id })() : undefined,
        chosenId: i.decision?.option_id,
        evidence: (i.references ?? []).map((r: any) => ({ page: r.page, clause: r.clause, excerpt: r.excerpt })),
        blocks: !i.decision && blockingInterps.has(i.id),
        choose: (opt) => api.tenderDecide(pid, { id: i.id, option_id: opt }),
        undo: () => api.tenderUndo(pid, i.id),
      }
      ;(REPLAY_DETAIL(i) ? details : material).push(item)
    }
    // AI-suggested values that the simulation needs (only present when an AI reading was run from the details view).
    for (const r of t.requirements ?? []) {
      if (r.kind !== 'suggested' || r.decision || !(rules?.blocking_for_simulation ?? []).includes(r.rule_field)) continue
      material.push({
        key: `tender-req:${r.id}`, source: 'tender', title: `Is this ${String(r.name).toLowerCase()} correct?`,
        found: `An AI reading of the tender suggested this value${r.value?.value != null ? ` (${r.value.value}${r.value.unit ? ` ${r.value.unit}` : ''})` : ''}; it was not stated plainly.`,
        why: 'Past auctions are replayed with this value.', options: [{ id: 'confirmed', label: 'Confirm the value', recommended: false }, { id: 'rejected', label: 'Reject it' }],
        evidence: (r.references ?? []).map((x: any) => ({ page: x.page, clause: x.clause, excerpt: x.excerpt })), blocks: true,
        choose: (opt) => api.tenderDecide(pid, { id: r.id, status: opt as 'confirmed' | 'rejected' }),
      })
    }
  }

  // Auction-data corrections that change which past auctions are compared (backend: comparables.blocking_decisions), plus the
  // unit corrections already decided (kept visible so the choice can be reviewed).
  const m = d.market
  if (m?.status === 'analyzed') {
    const blocking = new Set<string>(m.comparables?.blocking_decisions ?? [])
    for (const p of m.proposals ?? []) {
      const decidedUnit = p.type === 'unit_conversion' && p.decision
      if (!blocking.has(p.id) && !decidedUnit) continue
      const unit = p.type === 'unit_conversion'
      const conv = unit && /paise/i.test(p.description ?? '') ? 'paise' : null
      const range = /between ([\d.]+) and ([\d.]+)/.exec(p.description ?? '')
      const lo = range ? Number(range[1]) : null
      const remark = p.evidence?.remark ? String(p.evidence.remark) : ''
      const rows: EvidenceRow[] = (p.evidence?.sample ?? []).slice(0, 6).map((x: any) => ({ where: `${x.sheet}, row ${x.row}`, what: FIELD[x.field] ?? words(String(x.field)), value: String(x.original) }))
      const auction = p.auction_id ? `auction ${p.auction_id}` : 'one auction'
      material.push(conv ? {
        key: `market:${p.id}`, source: 'market',
        title: `Are the tariffs for ${auction} recorded in paise?`,
        found: `${p.count ?? 'Some'} tariff${p.count === 1 ? '' : 's'} in this auction ${range ? `are between ${range[1]} and ${range[2]}` : 'are very high'}, about 100 times the other auctions.${remark ? ` The file’s remark says “${remark}”.` : ''}`,
        why: `Until you answer, this auction is left out of the comparison with your bid.${lo != null ? ` As paise, ${lo} is ₹${(lo / 100).toFixed(2)}/kWh.` : ''}`,
        recWhy: `The values only make sense as paise${remark ? ', and the file’s own remark says so' : ''}.`,
        options: [{ id: 'accept', label: 'Yes: convert to rupees (divide by 100)', recommended: true, hint: lo != null ? `${lo} becomes ₹${(lo / 100).toFixed(2)}/kWh` : undefined },
                  { id: 'reject', label: 'No: keep the values as recorded', hint: lo != null ? `the auction is compared at ₹${lo}/kWh` : 'the auction is compared with these values' }],
        chosen: p.decision === 'accept' ? 'Yes: converted to rupees (divided by 100)' : p.decision === 'reject' ? 'No: kept as recorded' : undefined,
        chosenId: p.decision ?? undefined, evidence: [], rows,
        blocks: blocking.has(p.id),
        choose: (opt) => api.marketDecide(pid, p.id, opt as 'accept' | 'reject'),
        undo: () => api.marketDecide(pid, p.id, 'undecided'),
      } : {
        key: `market:${p.id}`, source: 'market', title: unit ? `Should the tariffs for ${auction} be converted?` : 'Should this correction to the auction data be applied?',
        found: p.description ?? '', why: 'This changes which past auctions are compared with your bid.',
        options: unit ? [{ id: 'accept', label: `Yes: convert (${p.transformation ?? 'as proposed'})`, recommended: true }, { id: 'reject', label: 'No: keep the values as recorded' }]
                      : [{ id: 'accept', label: 'Yes: apply the correction', recommended: true }, { id: 'reject', label: 'No: keep the data as recorded' }],
        chosen: p.decision === 'accept' ? 'Correction applied' : p.decision === 'reject' ? 'Kept as recorded' : undefined,
        chosenId: p.decision ?? undefined, evidence: [], rows,
        blocks: blocking.has(p.id),
        choose: (opt) => api.marketDecide(pid, p.id, opt as 'accept' | 'reject'),
        undo: () => api.marketDecide(pid, p.id, 'undecided'),
      })
    }
  }

  // Financial model: the three cells the calculation cannot do without, and recalculation differences.
  const sid = d.sources.model?.document.id
  for (const b of d.readiness?.blockers ?? []) {
    if ((b.code === 'MAPPING_MISSING' || b.code === 'MAPPING_AMBIGUOUS') && sid && b.concept) {
      const c: ConceptMapping | undefined = d.semantic?.concepts?.[b.concept]
      const cands = [c?.recommended, ...(c?.alternatives ?? [])].filter(Boolean).filter((x, k, a) => a.findIndex((y) => y!.cell === x!.cell) === k).slice(0, 4)
      if (!c || !cands.length) { problems.push(`The financial model’s ${CONCEPT_NAME[b.concept] ?? 'input'} could not be found. Check the model in the detailed view.`); continue }
      material.push({
        key: `model:${b.concept}`, source: 'model', title: `Which cell holds the model’s ${CONCEPT_NAME[b.concept] ?? c.name.toLowerCase()}?`,
        found: cands.length > 1 ? `${cands.length} cells in your model could be the ${CONCEPT_NAME[b.concept] ?? 'input'}.` : `One cell looks like the ${CONCEPT_NAME[b.concept] ?? 'input'}, but it is not certain.`,
        why: 'The recommendation recalculates your model through this cell, so it must be the right one.',
        recWhy: c.recommended?.evidence?.slice(0, 2).join('; ') || undefined,
        options: cands.map((x) => ({ id: x!.cell, label: `${x!.cell}${x!.label ? ` · ${x!.label}` : ''}`, hint: `currently ${conceptValue(CONCEPT_KIND[b.concept], x!.value, x!.unit_text)}`,
                                     recommended: x!.cell === c.recommended?.cell })),
        evidence: cands.slice(0, 1).map((x) => ({ cell: x!.cell, text: x!.evidence?.slice(0, 3).join('; ') })), blocks: true,
        choose: (cell) => api.decideConcept(pid, sid, b.concept, 'confirm', cell),
      })
    }
    if (b.code === 'CACHE_MISMATCH' && sid) {
      const n = d.workbook?.baseline?.mismatch_count
      material.push({
        key: 'model:baseline', source: 'model', title: 'Should the recalculated values be used?',
        found: `When your model was recalculated, ${n ? `${n} cell${n === 1 ? '' : 's'} came out` : 'some cells came out'} different from the values saved in the file.`,
        why: 'The recommendation uses recalculated values. A difference can mean the file was saved before it finished calculating, or that a formula behaves differently.',
        options: [{ id: 'ack', label: 'Use the recalculated values', recommended: true }], alternative: 'Or upload a version of the workbook saved after a full recalculation.',
        evidence: [], blocks: true, choose: () => api.acknowledge(pid, sid),
      })
    }
    if (PROBLEM_TEXT[b.code]) problems.push(PROBLEM_TEXT[b.code])
  }
  return { material, details, problems }
}

/** Auction-file fields in the words of the file's own columns. */
const FIELD: Record<string, string> = { l1_tariff: 'lowest (L1) tariff', highest_winning_tariff: 'highest winning tariff', final_tariff: 'final tariff',
  first_round_tariff: 'first-round tariff', ceiling_tariff: 'ceiling tariff', quoted_capacity_mw: 'quoted capacity', capacity_awarded_mw: 'awarded capacity' }
const CONCEPT_NAME: Record<string, string> = { tariff: 'tariff', capacity_ac_mw: 'capacity', equity_irr: 'equity IRR' }
const PROBLEM_TEXT: Record<string, string> = {
  EXTERNAL_REFERENCE: 'The financial model links to other files, so it cannot be recalculated. Upload a version without external links.',
  ENGINE_UNAVAILABLE: 'Calculations are not available on this server right now, so a recommendation cannot be produced.',
  TENDER_CAPACITY_MISSING: 'The tendered capacity could not be read from the tender.',
  MARKET_MISSING: 'The auction history could not be used. Check the file on the Files step.',
}

/** Open questions that stop the recommendation (the grouped replay details count as one, since one action settles them). */
export function openBlocking(r: ReviewDecisions): number {
  return r.material.filter((x) => x.blocks && !x.chosenId).length + (r.details.some((x) => x.blocks && !x.chosenId) ? 1 : 0) + r.problems.length
}
