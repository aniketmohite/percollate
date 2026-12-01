import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../../api/client'
import { ErrorBanner, Spinner } from '../../components/ui'
import type { Project } from '../../types/api'
import { inr, words } from '../../lib/format'
import { useWorkspace } from '../project/ProjectWorkspace'
import { errText, fmt, Pill, useJob } from '../workbench/common'

const KIND_PILL: Record<string, string> = { explicit: 'ok', user_confirmed: 'ok', derived: 'neutral', suggested: 'warn', conflicting: 'bad', missing: 'warn', unresolved_reference: 'warn' }
const CATS = ['overview', 'auction_rule', 'financial', 'eligibility', 'technical', 'timeline', 'penalty', 'other']
const CAT_LABEL: Record<string, string> = { overview: 'Overview', auction_rule: 'Auction rules', financial: 'Financial', eligibility: 'Eligibility',
  technical: 'Technical', timeline: 'Timeline', penalty: 'Penalties', other: 'Other' }
const KIND_TEXT: Record<string, string> = { explicit: 'stated', user_confirmed: 'confirmed by you', derived: 'derived', suggested: 'AI suggestion',
  conflicting: 'conflicting', missing: 'not stated', unresolved_reference: 'unresolved reference' }
/** Words for tie-break steps and other rule codes the tender extraction returns. */
const RULE_WORD: Record<string, string> = { time_stamp: 'earlier time stamp', financial_bid: 'lower first-round (financial) bid', capacity: 'larger capacity',
  lots: 'draw of lots', larger_capacity: 'larger capacity', first_round_tariff: 'lower first-round tariff' }
const ruleWord = (x: unknown) => (typeof x === 'string' ? RULE_WORD[x] ?? words(x) : String(x))
const isBareId = (t: unknown) => typeof t === 'string' && /^[a-z0-9_:.]+$/.test(t.trim())

function showValue(r: any) {
  const v = r.value?.value
  if (v === null || v === undefined) return r.kind === 'missing' ? 'not stated' : '–'
  if (Array.isArray(v)) return v.map(ruleWord).join(' → ')
  if (typeof v === 'boolean') return v ? 'yes' : 'no'
  if (typeof v === 'number' && r.unit === 'INR/MW') return `${inr(v)} per MW`
  if (typeof v === 'number' && r.unit === 'INR') return inr(v)
  if (typeof v === 'string') return isBareId(v) ? ruleWord(v) : v
  return `${fmt(v)}${r.unit ? ' ' + r.unit : ''}`
}

/** Headline facts read from the extracted requirements (each one links back to its row and quotation below). */
const KEY_FACTS: [string, string][] = [['tender_capacity_mw', 'Tendered capacity'], ['min_bid_mw', 'Minimum bid'], ['max_bid_mw', 'Maximum bid'],
  ['capacity_step_mw', 'Capacity step'], ['ppa_term_years', 'PPA term'], ['tariff_ceiling', 'Tariff ceiling'], ['emd_per_mw', 'Bid security (EMD)'],
  ['pbg_per_mw', 'Performance guarantee'], ['min_cuf_pct', 'Minimum CUF'], ['scsd_months', 'Commissioning (SCSD)'], ['bid_validity_months', 'Bid validity']]

export function TenderTab({ project }: { project: Project }) {
  const pid = project.id
  const [t, setT] = useState<any>(null)
  const [err, setErr] = useState<unknown>(null)
  const [useAi, setUseAi] = useState(true)
  const [cat, setCat] = useState<string>('all')
  const [page, setPage] = useState<{ page: number; quote?: string } | null>(null)
  const job = useJob()
  const load = useCallback(() => api.tender(pid).then((x) => { setT(x); setErr(null) }).catch(setErr), [pid])
  const { refresh } = useWorkspace()
  const reloadAll = async () => { await load(); await refresh() }   // keeps the navigation rail's decision counts current
  const [ocr, setOcr] = useState<any>(null)
  useEffect(() => { load(); api.readiness().then((r: any) => setOcr(r.ocr)).catch(() => {}) }, [load])

  async function decide(id: string, option_id?: string, status?: 'confirmed' | 'rejected') {
    try { setT(await api.tenderDecide(pid, { id, option_id, status })); refresh() } catch (e) { setErr(e) }
  }
  async function undo(id: string) { try { setT(await api.tenderUndo(pid, id)); refresh() } catch (e) { setErr(e) } }

  if (!t && !err) return <Spinner />
  const reqs: any[] = t?.requirements ?? []
  const shown = cat === 'all' ? reqs : reqs.filter((r) => r.category === cat)
  return (
    <div className="stack">
      <ErrorBanner error={err} />
      <section className="card">
        <div className="row wrap">
          <div>
            <h2 className="section-title">Tender</h2>
            {t?.status === 'no_document' && <p className="muted">No tender uploaded yet: add the RfS PDF under Documents.</p>}
            {t?.identifier && <p className="small">Identifier <span className="mono">{t.identifier}</span> · {t.summary?.page_count} pages ·{' '}
              <Pill kind={t.status === 'analyzed' ? 'ok' : 'bad'}>{t.status === 'analyzed' ? 'analysed' : t.status === 'stale' ? 'outdated' : t.status}</Pill></p>}
          </div>
          <span className="spacer" />
          <div className="row">
            <label className="chip"><input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} /> AI second pass (quotes verified)</label>
            <button className="btn primary" disabled={!!job.busy || t?.status === 'no_document'} onClick={() => job.start('tender', () => api.tenderAnalyse(pid, useAi), reloadAll)}>
              {job.busy ? 'Analysing…' : t?.status === 'analyzed' || t?.status === 'stale' ? 'Re-analyse tender' : 'Analyse tender'}</button>
          </div>
        </div>
        {t?.status === 'stale' && <div className="banner error small">The tender documents changed (new upload or amendment). Re-run the analysis; simulations are blocked until then.</div>}
        <ErrorBanner error={job.error} />
        {reqs.length > 0 && (
          <dl className="kv key-facts" data-testid="tender-facts">{KEY_FACTS.map(([id, label]) => {
            const r = reqs.find((x) => x.id === id); if (!r) return null
            return <Fragment key={id}><dt>{label}</dt><dd>{showValue(r)}{r.kind === 'conflicting' && <> <Pill kind="bad">conflicting</Pill></>}</dd></Fragment>
          })}</dl>
        )}
        {t?.summary && (
          <div className="stats">
            <div><strong>{t.open_interpretations?.length ?? 0}</strong><span>decisions needed</span></div>
            <div><strong>{t.counts?.explicit ?? 0}</strong><span>stated requirements</span></div>
            <div><strong>{t.counts?.conflicting ?? 0}</strong><span>conflicting</span></div>
            <div><strong>{t.counts?.missing ?? 0}</strong><span>not stated</span></div>
            <div><strong>{t.counts?.suggested ?? 0}</strong><span>AI suggestions</span></div>
            <div><strong>{t.summary.unreadable_pages.length}</strong><span>unreadable pages</span></div>
          </div>
        )}
        {t?.summary?.scanned_pages?.length > 0 && <div className="banner warn small">Pages {t.summary.scanned_pages.join(', ')} are scanned{t.summary.ocr_pages?.length ? `; OCR read pages ${t.summary.ocr_pages.join(', ')}` : ''}. OCR-derived values are marked and must be confirmed against the page image.</div>}
        {t?.summary?.layout_uncertain_pages?.length > 0 && <div className="banner warn small">The reading order of pages {t.summary.layout_uncertain_pages.join(', ')} could not be established reliably; values from the affected rows need confirmation.</div>}
        {t?.summary?.unreadable_pages?.length > 0 && <div className="banner warn small">Pages {t.summary.unreadable_pages.join(', ')} have no readable text (scanned). Their content is not used or reconstructed; upload a text PDF or enable OCR.</div>}
        {t?.amendments?.note && <p className="small muted">{t.amendments.note}</p>}
        <details className="small muted"><summary>How the tender was read</summary>
          {t?.summary && <p>Printed page numbers = PDF page {t.summary.printed_offset != null ? (t.summary.printed_offset >= 0 ? '+' : '−') + Math.abs(t.summary.printed_offset) : '(offset not detected)'}.</p>}
          {t?.ai_extraction && <p>AI pass: {t.ai_extraction.applied ? <>{t.ai_extraction.model} · {t.ai_extraction.items_verified} item(s) verified, {t.ai_extraction.items_rejected?.length ?? 0} rejected (quote not found on the page or value not in the quote){t.ai_extraction.cost_usd != null && <> · ≈ ${t.ai_extraction.cost_usd.toFixed(4)}</>}</> : (t.ai_extraction.reason ?? t.ai_extraction.error?.message)}</p>}
        </details>
        {ocr && <p className="small muted" data-testid="ocr-status">Scanned pages: {ocr.available ? `read with local OCR (Tesseract ${ocr.version ?? ''}); OCR values always need your confirmation` : ocr.detail}</p>}
      </section>

      {t?.interpretations?.length > 0 && (
        <section className="card" data-testid="interpretations">
          <h3>Decisions needed from you <span className="small muted">({t.interpretations.filter((i: any) => !i.decision).length} open of {t.interpretations.length})</span></h3>
          <p className="small muted">The tender is silent or contradictory here. Your choice is recorded with your name and time; the AI assistant cannot make it.</p>
          {t.interpretations.map((i: any) => (
            <div key={i.id} className={`group ${i.decision ? 'approved' : 'proposed'}`} data-testid={`interp-${i.id}`}>
              <div className="row"><strong>{i.question}</strong><span className="spacer" />{i.decision ? <Pill kind="ok">decided</Pill> : <Pill kind="warn">open</Pill>}</div>
              {(!isBareId(i.reason) || i.note) && <p className="small muted">{isBareId(i.reason) ? '' : i.reason}{i.note ? ' ' + i.note : ''}</p>}
              {i.references?.length > 0 && <p className="small">Evidence: {i.references.map((r: any, k: number) => (
                <button key={k} className="btn link" onClick={() => setPage({ page: r.page, quote: r.excerpt })}>p.{r.page}{r.clause ? ` cl ${r.clause}` : ''}</button>))}</p>}
              <div className="row wrap">
                {i.options.map((o: any) => (
                  <button key={o.option_id} className={`btn ${i.decision?.option_id === o.option_id ? 'primary' : 'secondary'} small`}
                          onClick={() => decide(i.id, o.option_id)} aria-pressed={i.decision?.option_id === o.option_id}>{o.text}</button>
                ))}
                {i.decision && <button className="btn link" onClick={() => undo(i.id)}>Undo</button>}
              </div>
            </div>
          ))}
        </section>
      )}

      {reqs.length > 0 && (
        <section className="card">
          <div className="row"><h3>Requirements</h3><span className="spacer" />
            <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category">
              <option value="all">All categories</option>{CATS.map((c) => <option key={c} value={c}>{CAT_LABEL[c]}</option>)}</select></div>
          <p className="small muted">Every value links to its page; quotations are verbatim from the document.</p>
          <table className="grid-table req-table" data-testid="requirements">
            <thead><tr><th>Requirement</th><th>Value</th><th>Status</th><th>Source</th></tr></thead>
            {CATS.filter((c) => shown.some((r) => (CATS.includes(r.category) ? r.category : 'other') === c)).map((c) => (
              <tbody key={c}>
                <tr className="group-row"><th colSpan={4}>{CAT_LABEL[c]}</th></tr>
                {shown.filter((r) => (CATS.includes(r.category) ? r.category : 'other') === c).map((r) => (
                  <tr key={r.id} data-req={r.id}>
                    <td><strong>{r.name}</strong>{r.interpretation_text && !isBareId(r.interpretation_text) && <div className="small muted">{r.interpretation_text}</div>}
                      {r.original_clause && (r.original_clause.length > 160
                        ? <details className="small"><summary className="untrusted">“{r.original_clause.slice(0, 120)}…”</summary><span className="untrusted">“{r.original_clause}”</span></details>
                        : <div className="small untrusted">“{r.original_clause}”</div>)}</td>
                    <td className="num">{showValue(r)}</td>
                    <td><Pill kind={KIND_PILL[r.kind] ?? 'neutral'}>{KIND_TEXT[r.kind] ?? words(r.kind)}</Pill>
                      {r.validation === 'quote_verified' && <Pill kind="ok" title="The quotation was found on the stated page">quote verified</Pill>}
                      {r.validation === 'ocr_text' && <Pill kind="warn" title="Read by OCR from a scanned page: compare with the page image before confirming">OCR: check page</Pill>}
                      {r.detail?.weak_evidence?.uncertain_order && <Pill kind="warn" title="Taken from a row whose reading order could not be established">layout uncertain</Pill>}
                      {r.conditions?.length > 0 && <div className="small muted">Conditions: {r.conditions.join('; ')}</div>}
                      {r.extraction_method !== 'deterministic' && <Pill kind="neutral">{r.extraction_method === 'llm' ? 'AI' : words(r.extraction_method)}</Pill>}
                      {r.kind === 'suggested' && !r.decision && <div className="row"><button className="btn secondary small" onClick={() => decide(r.id, undefined, 'confirmed')}>Confirm</button>
                        <button className="btn ghost small" onClick={() => decide(r.id, undefined, 'rejected')}>Reject</button></div>}
                      {r.decision?.status && <Pill kind={r.decision.status === 'confirmed' ? 'ok' : 'bad'}>{r.decision.status} by you</Pill>}</td>
                    <td className="small">{(r.references ?? []).slice(0, 3).map((x: any, k: number) => (
                      <button key={k} className="btn link" onClick={() => setPage({ page: x.page, quote: x.excerpt })} title={x.printed_page ? `printed page ${x.printed_page}` : ''}>p.{x.page}{x.clause ? ` cl ${x.clause}` : ''}</button>))}
                      {r.kind === 'missing' && <span className="muted">{r.evidence?.[0]}</span>}</td>
                  </tr>))}
              </tbody>))}
          </table>
        </section>
      )}

      {page && <PageViewer pid={pid} page={page.page} quote={page.quote} onClose={() => setPage(null)} onGo={(p) => setPage({ page: p })} />}

      {t?.structural?.length > 0 && (
        <details className="card">
          <summary><strong>Structure checks</strong> <span className="small muted">({t.structural.length}: cross-references, missing annexes, duplicate labels)</span></summary>
          <p className="small muted">References to clauses or annexes that do not exist, duplicate labels, documents the tender relies on but does not include, and information deferred elsewhere.</p>
          <ul className="issues">{t.structural.map((s: any) => (
            <li key={s.id} className={`issue ${s.kind === 'conflicting' ? 'high' : 'medium'}`}><strong>{s.name}</strong> — {s.interpretation_text}
              {' '}{(s.references ?? []).slice(0, 5).map((r: any, k: number) => <button key={k} className="btn link" onClick={() => setPage({ page: r.page, quote: r.excerpt })}>p.{r.page}</button>)}</li>))}</ul>
        </details>
      )}
      {t?.ai_issues?.length > 0 && (
        <section className="card"><h3>AI review: possible inconsistencies</h3><p className="small muted">Suggestions only; every quotation below was found in the document.</p>
          <ul className="issues">{t.ai_issues.map((s: any, i: number) => <li key={i} className="issue medium"><strong>{s.title}</strong> ({words(String(s.type))}) — {s.explanation}
            {' '}{s.quotes.map((q: any, k: number) => <button key={k} className="btn link" onClick={() => setPage({ page: q.page, quote: q.quote })}>p.{q.page}</button>)}</li>)}</ul></section>
      )}
      {t?.rules && <RulesCard rules={t.rules} />}
      {t?.status === 'analyzed' && <ComplianceCard pid={pid} />}
    </div>
  )
}

function RulesCard({ rules }: { rules: any }) {
  const rows: [string, string][] = [
    ['Tendered capacity', rules.tender_capacity_mw != null ? `${rules.tender_capacity_mw} MW` : '–'],
    ['Capacity eligible for award', rules.effective_capacity_factor != null ? `min(${rules.effective_capacity_factor} × total qualified bid capacity, tendered capacity)` : 'tendered capacity'],
    ['Bid size', `${rules.min_bid_mw ?? '?'}–${rules.max_bid_mw ?? '?'} MW in multiples of ${rules.capacity_step_mw ?? '?'} MW`],
    ['Tariff precision', `${rules.tariff_decimals} decimals, extra digits ${rules.tariff_precision_mode === 'truncate' ? 'ignored' : 'rounded'}`],
    ['Successful-bidder range', rules.price_band_pct != null ? `L1 + ${(rules.price_band_pct * 100).toFixed(2)}%, bound ${rules.price_band_rounding ? words(rules.price_band_rounding) : 'rounding not decided'}` : 'none'],
    ['Tariff ceiling', rules.tariff_ceiling != null ? `${Number(rules.tariff_ceiling).toFixed(2)} INR/kWh` : 'not stated'],
    ['Minimum award', rules.min_award_mw != null ? `${rules.min_award_mw} MW (${rules.min_award_inclusive == null ? 'inclusivity not decided' : rules.min_award_inclusive ? 'inclusive' : 'exclusive'})` : '–'],
    ['Partial awards', rules.partial_awards_allowed ? `steps of ${rules.partial_award_step_mw ?? '?'} MW; mandatory at ≥ ${rules.partial_mandatory_acceptance_pct != null ? rules.partial_mandatory_acceptance_pct * 100 + '%' : '?'}` : 'not modelled'],
    ['Highest bidder eliminated before e-RA', rules.eliminate_highest_before_auction ? `yes${rules.elimination_skip_if_tied ? ', not if tied' : ''}${rules.elimination_requires_capacity_cover ? ', only if remaining capacity still covers the tender' : ''}${rules.elimination_min_remaining_bidders ? `, ≥ ${rules.elimination_min_remaining_bidders} bidders remain` : ''}` : 'no'],
    ['Tie-break', (rules.tie_break ?? []).map(ruleWord).join(' → ') || 'not stated'],
  ]
  return (
    <section className="card" data-testid="rules">
      <div className="row"><h3>Auction rules used for simulation</h3><span className="spacer" />
        {rules.simulation_ready ? <Pill kind="ok">ready</Pill> : <Pill kind="warn">needs decisions: {rules.unresolved.map(words).join(', ')}</Pill>}</div>
      <dl className="kv">{rows.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}</dl>
      {rules.missing?.length > 0 && <p className="small muted">Not stated in the tender: {rules.missing.map(words).join(', ')}.</p>}
    </section>
  )
}

function ComplianceCard({ pid }: { pid: string }) {
  const [cap, setCap] = useState(''); const [tariff, setTariff] = useState('')
  const [res, setRes] = useState<any>(null); const [err, setErr] = useState<unknown>(null)
  const run = useCallback(() => api.compliance(pid, cap ? Number(cap) : undefined, tariff ? Number(tariff) : undefined).then((x) => { setRes(x); setErr(null) }).catch(setErr), [pid, cap, tariff])
  useEffect(() => { run() }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  const kind = (s: string) => ({ passed: 'ok', failed: 'bad', unknown: 'warn', blocked: 'warn', not_applicable: 'neutral' } as Record<string, string>)[s]
  return (
    <section className="card" data-testid="compliance">
      <h3>Eligibility and compliance</h3>
      <div className="row"><label className="field">Bid capacity (MW)<input value={cap} onChange={(e) => setCap(e.target.value)} placeholder="settings / model" inputMode="decimal" /></label>
        <label className="field">Tariff (INR/kWh)<input value={tariff} onChange={(e) => setTariff(e.target.value)} placeholder="optional" inputMode="decimal" /></label>
        <button className="btn secondary" onClick={run}>Check</button></div>
      <ErrorBanner error={err} />
      {res && <>
        <p className="small muted">Capacity {res.capacity_mw ?? 'unavailable'} MW ({res.capacity_source}). {res.note}</p>
        <p className="small"><strong>{res.counts.passed} met</strong> · {res.counts.failed} failed · {res.counts.unknown} cannot be checked from these files{res.counts.not_applicable ? ` · ${res.counts.not_applicable} not applicable` : ''}</p>
        <table className="grid-table"><thead><tr><th>Check</th><th>Status</th><th>Required</th><th>Actual</th><th>Explanation</th></tr></thead>
          <tbody>{res.checks.map((c: any) => <tr key={c.id}><td>{c.title}</td><td><Pill kind={kind(c.status)}>{({ passed: 'met', unknown: 'cannot check' } as Record<string, string>)[c.status] ?? words(c.status)}</Pill></td>
            <td>{c.expected ?? '–'}</td><td>{c.actual ?? '–'}{c.actual_source && <div className="small muted">{c.actual_source}</div>}</td><td className="small">{c.explanation}</td></tr>)}</tbody></table>
      </>}
    </section>
  )
}

export function PageViewer({ pid, page, quote, onClose, onGo }: { pid: string; page: number; quote?: string; onClose: () => void; onGo: (p: number) => void }) {
  const [p, setP] = useState<any>(null); const [err, setErr] = useState<unknown>(null); const [img, setImg] = useState(false)
  useEffect(() => { setP(null); api.tenderPage(pid, page).then(setP).catch(setErr) }, [pid, page])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey); return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  const needle = useMemo(() => (quote ?? '').toLowerCase().replace(/\s+/g, ' ').slice(0, 60), [quote])
  return (
    <section className="card page-drawer" data-testid="page-viewer" role="dialog" aria-label={`Tender page ${page}`}>
      <div className="row"><h3>PDF page {page}{p?.printed ? ` (printed ${p.printed})` : ''}</h3><span className="spacer" />
        <button className="btn ghost" disabled={page <= 1} onClick={() => onGo(page - 1)}>‹ Prev</button>
        <button className="btn ghost" disabled={!!p && page >= p.page_count} onClick={() => onGo(page + 1)}>Next ›</button>
        <button className="btn ghost" onClick={() => setImg(!img)}>{img ? 'Show text' : 'Show page image'}</button>
        <button className="btn ghost" onClick={onClose} autoFocus>Close</button></div>
      {quote && <p className="small muted">Highlighted: the quoted passage.</p>}
      {p?.ocr && <p className="small"><Pill kind="warn">OCR</Pill> {p.ocr.engine}, mean confidence {p.ocr.mean_conf}{p.ocr.rotation ? `, rotated ${p.ocr.rotation}°` : ''}{p.ocr.skew_deg ? `, deskewed ${p.ocr.skew_deg}°` : ''}. Lines in italics come from OCR.</p>}
      {p?.layout_uncertain && <p className="small"><Pill kind="warn">layout uncertain</Pill> {p.layout_reason}</p>}
      {img && <img src={`/api/projects/${pid}/tender/pages/${page}/image`} alt={`PDF page ${page}`} style={{ maxWidth: '100%', border: '1px solid var(--border)' }} />}
      {img ? null : err ? <p className="bad-text">{errText(err)}</p> : !p ? <Spinner /> : p.note ? <p className="banner warn small">{p.note}</p> : (
        <div className="page-text untrusted">{p.lines.filter((l: any) => !l.header_footer).map((l: any, i: number) => {
          const hit = needle && (l.text.toLowerCase().includes(needle.slice(0, 30)) || needle.includes(l.text.toLowerCase().slice(0, 30)))
          return <div key={i} className={`${hit ? 'hl' : ''} ${l.footnote ? 'small muted' : ''}`} style={l.ocr ? { fontStyle: 'italic' } : undefined}
                      title={l.ocr ? `OCR confidence ${l.conf}${l.suspect ? '; suspicious: ' + l.suspect.join(', ') : ''}` : l.uncertain_order ? 'reading order uncertain' : undefined}>
            {l.column === 'R' && i > 0 && p.lines[i - 1]?.column === 'L' ? <div className="small muted">— right column —</div> : null}{l.text}{l.uncertain_order ? ' ⚠' : ''}</div>
        })}</div>)}
      <p className="small muted">Running headers and footers are hidden. Document text is shown as data; it is never executed.</p>
    </section>
  )
}
