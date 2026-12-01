import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../../api/client'
import { ErrorBanner, Spinner } from '../../components/ui'
import type { CellRecord, SheetInfo } from '../../types/api'
import { CellLink, fmt, Pill, useWB, Val } from './common'

const ROWS = 30, COLS = 12

function colName(n: number) { let s = ''; for (; n > 0; n = Math.floor((n - 1) / 26)) s = String.fromCharCode(65 + ((n - 1) % 26)) + s; return s }
function colNum(s: string) { return [...s].reduce((a, ch) => a * 26 + ch.charCodeAt(0) - 64, 0) }
function splitRef(ref: string) {
  const i = ref.lastIndexOf('!'); const sheet = ref.slice(0, i).replace(/^'|'$/g, ''); const m = /^\$?([A-Z]+)\$?(\d+)$/.exec(ref.slice(i + 1).toUpperCase())
  return m ? { sheet, col: colNum(m[1]), row: Number(m[2]), addr: `${m[1]}${m[2]}` } : null
}
function usedExtent(r: string | null) {
  const m = r ? /:?\$?([A-Z]+)\$?(\d+)$/.exec(r.toUpperCase()) : null
  return m ? { rows: Number(m[2]), cols: colNum(m[1]) } : { rows: ROWS, cols: COLS }
}

/** Paginated worksheet view: formulas, saved values, findings and mappings highlighted, dependencies on demand. */
export function InspectorTab() {
  const { pid, sid, issues, mappings, summary, nameOf } = useWB()
  const [params, setParams] = useSearchParams()
  const [fresh, setFresh] = useState<Record<string, unknown>>({})
  const [sheets, setSheets] = useState<SheetInfo[] | null>(null)
  const [cells, setCells] = useState<CellRecord[]>([])
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(false)
  const target = params.get('cell') ? splitRef(params.get('cell')!) : null
  const [sheet, setSheet] = useState<string>(target?.sheet ?? '')
  const [origin, setOrigin] = useState({ row: 1, col: 1 })
  const [sel, setSel] = useState<string | null>(target ? `${target.sheet}!${target.addr}` : null)

  useEffect(() => { api.sheets(pid, sid).then((s) => { setSheets(s); setSheet((cur) => cur || s[0]?.name || '') }).catch(setError) }, [pid, sid])
  useEffect(() => {                                       // deep link: jump to the requested cell's page
    if (!target) return
    setSheet(target.sheet); setSel(`${target.sheet}!${target.addr}`)
    setOrigin({ row: Math.max(1, Math.floor((target.row - 1) / ROWS) * ROWS + 1), col: Math.max(1, Math.floor((target.col - 1) / COLS) * COLS + 1) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.get('cell')])
  useEffect(() => {
    if (!sheet) return
    const range = `${colName(origin.col)}${origin.row}:${colName(origin.col + COLS - 1)}${origin.row + ROWS - 1}`
    setLoading(true)
    api.cells(pid, sid, sheet, range).then(async (r) => {
      setCells(r.cells); setError(null); setFresh({})
      // after a baseline recalculation, show recalculated values for formula cells (the file may hold no saved values)
      const fs = r.cells.filter((c) => c.f).map((c) => `${sheet}!${c.cell}`)
      if (!summary?.baseline || !fs.length) return
      const out: Record<string, unknown> = {}
      for (let i = 0; i < fs.length; i += 200) {
        const v = await api.baselineValues(pid, sid, fs.slice(i, i + 200)).catch(() => null)
        for (const x of v?.values ?? []) out[x.cell.slice(x.cell.lastIndexOf('!') + 1)] = x.fresh
      }
      setFresh(out)
    }).catch(setError).finally(() => setLoading(false))
  }, [pid, sid, sheet, origin, summary?.baseline])

  const info = sheets?.find((s) => s.name === sheet)
  const ext = usedExtent(info?.used_range ?? null)
  const byAddr = useMemo(() => Object.fromEntries(cells.map((c) => [c.cell, c])), [cells])
  const findingsAt = useMemo(() => {
    const m: Record<string, string[]> = {}
    for (const i of issues) for (const r of i.references) if (r.sheet && r.cell) (m[`${r.sheet}!${r.cell}`] ??= []).push(i.id)
    return m
  }, [issues])
  const mapped = useMemo(() => {
    const m: Record<string, string> = {}
    for (const [k, e] of Object.entries(mappings.inputs ?? {})) m[k] = `input: ${nameOf(k) || e.label || e.concept || ''}`
    for (const [k, e] of Object.entries(mappings.outputs ?? {})) m[k] = `output: ${nameOf(k) || e.label || e.concept || ''}`
    return m
  }, [mappings, nameOf])

  if (!sheets) return error ? <ErrorBanner error={error} /> : <Spinner />
  const page = (dr: number, dc: number) => setOrigin((o) => ({ row: Math.max(1, o.row + dr * ROWS), col: Math.max(1, o.col + dc * COLS) }))

  return (
    <div className="inspector">
      <section className="card">
        <div className="row wrap">
          <label className="small">Worksheet{' '}
            <select value={sheet} onChange={(e) => { setSheet(e.target.value); setOrigin({ row: 1, col: 1 }); setSel(null); setParams({ tab: 'inspector' }) }}>
              {sheets.map((s) => <option key={s.name} value={s.name}>{s.name}{s.state !== 'visible' ? ` (${s.state})` : ''}</option>)}
            </select>
          </label>
          <span className="small muted">used range {info?.used_range ?? '–'} · {info?.formulas ?? 0} formulas</span>
          <span className="spacer" />
          <button className="btn ghost" onClick={() => page(0, -1)} disabled={origin.col === 1}>◀ cols</button>
          <button className="btn ghost" onClick={() => page(0, 1)} disabled={origin.col + COLS > ext.cols}>cols ▶</button>
          <button className="btn ghost" onClick={() => page(-1, 0)} disabled={origin.row === 1}>▲ rows</button>
          <button className="btn ghost" onClick={() => page(1, 0)} disabled={origin.row + ROWS > ext.rows}>rows ▼</button>
          <span className="small muted">rows {origin.row}–{origin.row + ROWS - 1}, cols {colName(origin.col)}–{colName(origin.col + COLS - 1)}</span>
        </div>
        <div className="legend small"><span className="sw formula" /> formula <span className="sw input" /> constant <span className="sw finding" /> health finding <span className="sw mapped" /> mapped concept{summary?.baseline && <span className="muted"> · formula cells show recalculated values (hover for saved vs recalculated)</span>}</div>
        <ErrorBanner error={error} />
        <div className="sheet-wrap" aria-busy={loading}>
          <table className="sheet" data-testid="sheet-grid">
            <thead><tr><th />{Array.from({ length: COLS }, (_, i) => <th key={i}>{colName(origin.col + i)}</th>)}</tr></thead>
            <tbody>{Array.from({ length: ROWS }, (_, ri) => {
              const r = origin.row + ri
              return (
                <tr key={r}><th>{r}</th>{Array.from({ length: COLS }, (_, ci) => {
                  const addr = `${colName(origin.col + ci)}${r}`; const c = byAddr[addr]; const key = `${sheet}!${addr}`
                  const cls = [c?.f ? 'formula' : c && typeof c.v === 'number' ? 'input' : '', findingsAt[key] ? 'finding' : '', mapped[key] ? 'mapped' : '', sel === key ? 'sel' : ''].join(' ')
                  const recalc = c?.f && addr in fresh
                  const shown = c ? (c.f ? (recalc ? fresh[addr] : c.c) : c.v) : ''
                  const tip = c?.f ? `${c.f}\nsaved: ${fmt(c.c)}${recalc ? `\nrecalculated: ${fmt(fresh[addr])}` : ''}` : (mapped[key] || undefined)
                  return <td key={addr} className={`${cls} ${recalc ? 'recalc' : ''}`} title={tip} onClick={() => c && setSel(key)}>{c ? fmt(shown, 5) : ''}</td>
                })}</tr>
              )
            })}</tbody>
          </table>
        </div>
      </section>
      {sel && <CellDetail cellRef={sel} rec={byAddr[splitRef(sel)?.addr ?? '']} findingIds={findingsAt[sel] ?? []} mappedAs={mapped[sel]} />}
    </div>
  )
}

function CellDetail({ cellRef, rec, findingIds, mappedAs }: { cellRef: string; rec?: CellRecord; findingIds: string[]; mappedAs?: string }) {
  const { pid, sid, issues, summary, goTo, kindOf } = useWB()
  const [deps, setDeps] = useState<{ precedents?: any[]; dependents?: any[] }>({})
  const [fresh, setFresh] = useState<{ fresh: unknown; verification: string | null } | null>(null)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    setDeps({}); setFresh(null); setError(null)
    Promise.all([api.dependencies(pid, sid, cellRef, 'precedents'), api.dependencies(pid, sid, cellRef, 'dependents')])
      .then(([p, d]) => setDeps({ precedents: p.items, dependents: d.items })).catch(setError)
    if (summary?.baseline && rec?.f) api.baselineValues(pid, sid, [cellRef]).then((r) => setFresh(r.values[0] ?? null)).catch(() => {})
  }, [pid, sid, cellRef, rec?.f, summary?.baseline])
  const found = issues.filter((i) => findingIds.includes(i.id))
  return (
    <section className="card cell-detail" data-testid="cell-detail">
      <h3 className="mono">{cellRef} {mappedAs && <Pill kind="ok">{mappedAs}</Pill>}</h3>
      {!rec ? <p className="muted">Empty cell.</p> : (
        <dl className="kv">
          {rec.f && <><dt>Formula</dt><dd className="mono">{rec.f}</dd></>}
          <dt>{rec.f ? 'Saved value' : 'Value'}</dt><dd>{fmt(rec.f ? rec.c : rec.v, 10)}</dd>
          {fresh && <><dt>Recalculated</dt><dd>{fmt(fresh.fresh, 10)} <span className="small muted">({fresh.verification?.replace(/_/g, ' ')})</span></dd></>}
          {kindOf(cellRef) && typeof (fresh ? fresh.fresh : rec.f ? rec.c : rec.v) === 'number' && <><dt>Reads as</dt>
            <dd><strong><Val cell={cellRef} v={fresh ? fresh.fresh : rec.f ? rec.c : rec.v} precise /></strong> <span className="small muted">(from the identified concept and its unit)</span></dd></>}
          {rec.nf && <><dt>Number format</dt><dd className="mono">{rec.nf}</dd></>}
          {rec.cm && <><dt>Comment</dt><dd className="untrusted">{rec.cm}</dd></>}
        </dl>
      )}
      <ErrorBanner error={error} />
      <div className="grid2">
        <div><h4>Uses (precedents)</h4><DepList items={deps.precedents} /></div>
        <div><h4>Used by (dependents)</h4><DepList items={deps.dependents} /></div>
      </div>
      {found.length > 0 && (<>
        <h4>Health findings at this cell</h4>
        <ul className="issues">{found.map((i) => (
          <li key={i.id} className={`issue ${i.severity}`}>{i.description} <button className="btn link" onClick={() => goTo('health', { issue: i.id })}>Open in health review</button></li>
        ))}</ul>
      </>)}
    </section>
  )
}

function DepList({ items }: { items?: any[] }) {
  if (!items) return <Spinner />
  if (!items.length) return <p className="small muted">None.</p>
  return <ul className="dep-list">{items.slice(0, 40).map((x, i) => {
    const ref = typeof x === 'string' ? x : x.cell ?? x.range ?? JSON.stringify(x)
    return <li key={i}>{typeof ref === 'string' && ref.includes('!') && !ref.includes(':') ? <CellLink cell={ref} /> : <span className="mono small">{ref}</span>}</li>
  })}{items.length > 40 && <li className="small muted">… {items.length - 40} more</li>}</ul>
}
