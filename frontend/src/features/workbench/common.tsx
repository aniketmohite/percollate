import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import { ApiError, waitForRun } from '../../api/client'
import { conceptValue, pp } from '../../lib/format'
import type { Mappings, Run, SemanticResult, WorkbookIssue, WorkbookSummary } from '../../types/api'

/** Shared state for one workbook source. Everything shown comes from the backend; nothing is computed client-side. */
export interface WB {
  pid: string
  sid: string
  summary: WorkbookSummary | null
  semantic: SemanticResult | null
  issues: WorkbookIssue[]
  /** Total findings on the server (the list may be limited). */
  issuesTotal: number
  mappings: Mappings
  reload: () => Promise<void>
  goTo: (tab: string, params?: Record<string, string>) => void
  /** Human name for a cell: confirmed/identified concept name, else the mapping label, else ''. */
  nameOf: (cell: string) => string
  /** Semantic kind of the concept mapped to a cell (percent, ratio, tariff, …), used only for display formatting. */
  kindOf: (cell: string) => { kind: string; unit: string | null } | undefined
}

/**
 * A model value formatted by the meaning of its cell (identified concept kind and unit); cells without a known kind keep the
 * neutral number format. The exact value stays in `title` and `data-value`. `precise` shows tariffs to 4 decimals.
 */
export function Val({ cell, v, precise = false, delta = false }: { cell: string; v: unknown; precise?: boolean; delta?: boolean }) {
  const { kindOf } = useWB()
  const k = kindOf(cell)
  let text: string
  if (typeof v !== 'number' || !k) text = delta && typeof v === 'number' ? fmt(v, 4) : fmt(v, precise ? 8 : 6)
  else if (delta) {
    const sign = v > 0 ? '+' : v < 0 ? '−' : ''
    text = k.kind === 'percent' ? pp(v) : k.kind === 'tariff' ? `${sign}${Math.abs(v).toFixed(4)} ${k.unit || 'INR/kWh'}` : k.kind === 'ratio' ? `${sign}${Math.abs(v).toFixed(2)}×` : fmt(v, 4)
  }
  else if (precise && k.kind === 'tariff') text = `${v.toFixed(4)} ${k.unit || 'INR/kWh'}`
  else text = conceptValue(k.kind, v, k.unit)
  return <span title={`Exact value: ${String(v)}`} data-value={typeof v === 'number' ? String(v) : undefined}>{text}</span>
}

export const WBContext = createContext<WB | null>(null)
export function useWB(): WB {
  const v = useContext(WBContext)
  if (!v) throw new Error('useWB outside workbench')
  return v
}

export const PROVENANCE: Record<string, string> = {
  workbook_constant: 'workbook value',
  saved_value: 'saved in file (not recalculated)',
  fresh_recalculation: 'fresh recalculation',
  verified_against_cache: 'verified against saved value',
  recalculated_no_cache: 'fresh recalculation (no saved value)',
  recalculated_cache_mismatch: 'recalculated - differs from saved value',
  acknowledged_unverified: 'acknowledged - unverified',
}

export const STATUS_TEXT: Record<string, string> = {
  auto_resolved: 'identified', needs_confirmation: 'needs confirmation', not_found: 'not found',
  confirmed: 'user-confirmed', rejected: 'rejected', not_present: 'not in model',
}

export function fmt(v: unknown, digits = 6): string {
  if (v === null || v === undefined || v === '') return '–'
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) return String(v)
    const a = Math.abs(v)
    if (a !== 0 && (a < 1e-4 || a >= 1e9)) return v.toExponential(4)
    return Number(v.toPrecision(digits)).toLocaleString(undefined, { maximumFractionDigits: 8 })
  }
  if (typeof v === 'boolean') return v ? 'TRUE' : 'FALSE'
  return String(v)
}

export function errText(e: unknown): string {
  return e instanceof ApiError ? e.body.message : e instanceof Error ? e.message : 'Something went wrong.'
}

export function runError(r: Run): ApiError | null {
  if (r.status === 'succeeded' || r.status === 'partial') return null
  if (r.status === 'blocked' && r.results?.execution?.answer) return null       // agent asked a clarification question: an answer, not an error
  const b = r.results?.blocking_issues as { message: string }[] | undefined
  return new ApiError(0, {
    code: r.error?.code ?? r.status,
    message: r.error?.message ?? (b?.length ? b.map((x) => x.message).join(' ') : `The run ended with status "${r.status}".`),
    details: {}, request_id: '',
  })
}

/** Start a background run, wait for it, expose busy/error state. */
export function useJob() {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [run, setRun] = useState<Run | null>(null)
  const start = useCallback(async (label: string, fn: () => Promise<Run>, onDone?: (r: Run) => void | Promise<void>) => {
    setBusy(label); setError(null)
    try {
      const first = await fn()
      const r = first.status === 'pending' || first.status === 'running' ? await waitForRun(first.project_id, first.id, setRun) : first
      setRun(r)
      const err = runError(r)
      if (err) setError(err)
      await onDone?.(r)
      return r
    } catch (e) { setError(e); return null } finally { setBusy(null) }
  }, [])
  return { busy, error, run, start, setError, setRun }
}

export function Pill({ kind = 'neutral', children, title }: { kind?: string; children: ReactNode; title?: string }) {
  return <span className={`pill ${kind}`} title={title}>{children}</span>
}

export function statusKind(s: string) {
  return s === 'auto_resolved' || s === 'confirmed' || s === 'approved' || s === 'succeeded' || s === 'ok' ? 'ok'
    : s === 'needs_confirmation' || s === 'proposed' || s === 'partial' || s === 'blocked' ? 'warn'
    : s === 'failed' || s === 'rejected' || s === 'error' ? 'bad' : 'neutral'
}

export function CellLink({ cell, named = false }: { cell: string; named?: boolean }) {
  const { goTo, nameOf } = useWB()
  const n = named ? nameOf(cell) : ''
  return <>{n && <span className="cell-name">{n} </span>}<button type="button" className="btn link mono" onClick={() => goTo('inspector', { cell })} title="Show in worksheet inspector">{cell}</button></>
}

/** Mapped (confirmed / identified) cells as options for tool pickers, labelled with concept or label. */
export function mappedOptions(m: Mappings, kind: 'inputs' | 'outputs', nameOf?: (cell: string) => string) {
  return Object.values(m[kind] ?? {})
    .filter((e) => e.status === 'confirmed' || e.status === 'auto_resolved')
    .map((e) => ({ cell: e.cell, label: nameOf?.(e.cell) || e.label || e.concept || e.cell }))
}

export function CellSelect({ value, onChange, options, placeholder, id }: {
  value: string; onChange: (v: string) => void; options: { cell: string; label: string }[]; placeholder: string; id?: string
}) {
  const listId = `${id ?? placeholder}-list`.replace(/\W/g, '')
  return (
    <>
      <input id={id} list={listId} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value.trim())} className="mono" />
      <datalist id={listId}>{options.map((o) => <option key={o.cell} value={o.cell}>{o.label}</option>)}</datalist>
    </>
  )
}
