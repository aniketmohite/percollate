import { useState, type FormEvent } from 'react'
import { api, type InputSpec, type View } from '../../api/client'
import { ErrorBanner } from '../../components/ui'
import type { Run } from '../../types/api'
import { CellLink, CellSelect, fmt, mappedOptions, Pill, statusKind, useJob, useWB, Val } from './common'

type InputRow = { cell: string; value: string; rep: 'as_stored' | 'percent_points' }

/** Scenario, sensitivity batch, goal seek and original-vs-corrected comparison. Every number is an actual LibreOffice recalculation. */
export function ToolsTab({ canCalc }: { canCalc: boolean }) {
  const { summary } = useWB()
  if (!canCalc || !summary?.baseline) {
    return (
      <section className="card notice">
        <h3>Calculations unavailable</h3>
        <p className="muted">{!summary?.calculation.engine_available ? 'The calculation engine (LibreOffice) is not available on this server.'
          : !summary?.calculation.eligible ? 'This workbook is not eligible for recalculation (see Model health for the blocking reason).'
          : summary.status !== 'analyzed' ? 'Analyse the current workbook version first.'
          : 'Run “Recalculate baseline” first so scenario results can be compared with a verified baseline.'}</p>
      </section>
    )
  }
  return (
    <div className="stack">
      <ScenarioTool />
      <SensitivityTool />
      <GoalSeekTool />
      <CompareTool />
    </div>
  )
}

/** Inputs typed by hand that are not yet mapped are confirmed explicitly (the user's choice is the confirmation). */
async function ensureMapped(pid: string, sid: string, known: Set<string>, kind: 'input' | 'output', cells: string[]) {
  for (const c of cells) if (!known.has(c)) await api.mapping(pid, sid, kind, c)
}

function useOptions() {
  const { mappings, nameOf } = useWB()
  const ins = mappedOptions(mappings, 'inputs', nameOf); const outs = mappedOptions(mappings, 'outputs', nameOf)
  return { ins, outs, knownIn: new Set(Object.keys(mappings.inputs ?? {})), knownOut: new Set(Object.keys(mappings.outputs ?? {})) }
}

function OutputsPicker({ value, onChange, options }: { value: string[]; onChange: (v: string[]) => void; options: { cell: string; label: string }[] }) {
  const [extra, setExtra] = useState('')
  return (
    <div className="row wrap outputs-picker">
      {options.map((o) => (
        <label key={o.cell} className="chip"><input type="checkbox" checked={value.includes(o.cell)}
          onChange={(e) => onChange(e.target.checked ? [...value, o.cell] : value.filter((x) => x !== o.cell))} /> {o.label} <span className="mono small">{o.cell}</span></label>
      ))}
      {value.filter((v) => !options.some((o) => o.cell === v)).map((v) => <span key={v} className="chip mono">{v} <button className="btn link" onClick={() => onChange(value.filter((x) => x !== v))}>×</button></span>)}
      <input className="mono" placeholder="add output cell" value={extra} onChange={(e) => setExtra(e.target.value.trim())} />
      <button type="button" className="btn ghost" disabled={!extra} onClick={() => { onChange([...new Set([...value, extra])]); setExtra('') }}>Add</button>
    </div>
  )
}

function ViewPicker({ view, setView }: { view: View; setView: (v: View) => void }) {
  const { summary } = useWB()
  const approved = (summary?.correction_groups ?? []).filter((g) => g.status === 'approved').length + (summary?.corrections ?? []).filter((c) => c.patch.applied).length
  return (
    <label className="small">Model view{' '}
      <select value={view} onChange={(e) => setView(e.target.value as View)}>
        <option value="original">original workbook</option>
        <option value="corrected" disabled={!approved}>with approved corrections ({approved})</option>
      </select>
    </label>
  )
}

function ScenarioTool() {
  const { pid, sid, nameOf } = useWB()
  const { ins, outs, knownIn, knownOut } = useOptions()
  const [rows, setRows] = useState<InputRow[]>([{ cell: ins[0]?.cell ?? '', value: '', rep: 'as_stored' }])
  const [outputs, setOutputs] = useState<string[]>(outs.slice(0, 3).map((o) => o.cell))
  const [view, setView] = useState<View>('original')
  const job = useJob()
  async function submit(e: FormEvent) {
    e.preventDefault()
    await job.start('scenario', async () => {
      await ensureMapped(pid, sid, knownIn, 'input', rows.map((r) => r.cell)); await ensureMapped(pid, sid, knownOut, 'output', outputs)
      const spec: InputSpec = Object.fromEntries(rows.map((r) => [r.cell, { value: Number(r.value), representation: r.rep }]))
      return api.scenarioRun(pid, sid, spec, outputs, view)
    })
  }
  const r = job.run?.type === 'scenario_batch' ? job.run : null
  const valid = rows.every((x) => x.cell && x.value.trim() !== '' && !isNaN(Number(x.value))) && outputs.length > 0
  return (
    <form className="card" onSubmit={submit} data-testid="scenario-tool">
      <h3>Scenario</h3>
      <p className="small muted">Change one or more confirmed inputs and read the outputs. Values are entered as stored in the cell unless you choose “percentage points”.</p>
      {rows.map((row, i) => (
        <div className="row wrap" key={i}>
          <CellSelect value={row.cell} onChange={(v) => setRows(rows.map((x, j) => (j === i ? { ...x, cell: v } : x)))} options={ins} placeholder="Input cell" id={`sc-in-${i}`} />
          <span className="small muted cell-hint">{nameOf(row.cell)}</span>
          <input placeholder="New value" inputMode="decimal" value={row.value} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))} aria-label="New value" />
          <select value={row.rep} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, rep: e.target.value as InputRow['rep'] } : x)))}>
            <option value="as_stored">as stored</option><option value="percent_points">percentage points</option>
          </select>
          {rows.length > 1 && <button type="button" className="btn ghost" onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</button>}
        </div>
      ))}
      <button type="button" className="btn ghost" onClick={() => setRows([...rows, { cell: '', value: '', rep: 'as_stored' }])}>Add input</button>
      <h4>Outputs</h4>
      <OutputsPicker value={outputs} onChange={setOutputs} options={outs} />
      <div className="row"><ViewPicker view={view} setView={setView} /><span className="spacer" />
        <button className="btn primary" disabled={!!job.busy || !valid}>{job.busy ? 'Calculating…' : 'Run scenario'}</button></div>
      <ErrorBanner error={job.error} />
      {r?.results && <ScenarioTable run={r} />}
    </form>
  )
}

function ScenarioTable({ run }: { run: Run }) {
  const res = run.results!; const scs = res.scenarios as any[]; const base = res.baseline_outputs as Record<string, unknown>
  const keys = Object.keys(base ?? scs[0]?.outputs ?? {})
  return (
    <table className="grid-table result" data-testid="scenario-result">
      <thead><tr><th>Output</th><th>Baseline</th>{scs.map((s) => <th key={s.id}>{scs.length > 1 ? s.id : 'Scenario'}</th>)}</tr></thead>
      <tbody>{keys.map((k) => (
        <tr key={k}><td><CellLink cell={k} named /></td><td className="num"><Val cell={k} v={base?.[k]} /></td>
          {scs.map((s) => <td key={s.id} className="num">{s.status === 'ok' ? <><strong><Val cell={k} v={s.outputs?.[k]} /></strong>{s.deltas?.[k] !== undefined && <div className="small muted">change <Val cell={k} v={s.deltas[k]} delta /></div>}</> : <span className="bad-text">{s.error?.message ?? 'failed'}</span>}</td>)}</tr>
      ))}</tbody>
      <caption className="small muted">Fresh recalculation by LibreOffice · {res.view === 'corrected' ? 'with approved corrections' : 'original workbook'} · <Pill kind={statusKind(run.status)}>{run.status}</Pill>
        <details><summary>Run details</summary>Run <span className="mono">{run.id}</span>{run.execution_metadata?.engine ? <> · engine <span className="mono">{String(run.execution_metadata.engine)}</span></> : null}</details></caption>
    </table>
  )
}

function SensitivityTool() {
  const { pid, sid } = useWB()
  const { ins, outs, knownIn, knownOut } = useOptions()
  const [cell, setCell] = useState(ins[0]?.cell ?? '')
  const [values, setValues] = useState('')
  const [outputs, setOutputs] = useState<string[]>(outs.slice(0, 2).map((o) => o.cell))
  const job = useJob()
  const nums = values.split(/[,\s]+/).filter(Boolean).map(Number)
  async function submit(e: FormEvent) {
    e.preventDefault()
    await job.start('batch', async () => {
      await ensureMapped(pid, sid, knownIn, 'input', [cell]); await ensureMapped(pid, sid, knownOut, 'output', outputs)
      return api.batch(pid, sid, nums.map((v, i) => ({ id: `${i + 1}: ${v}`.slice(0, 40), inputs: { [cell]: { value: v } } })), outputs)
    })
  }
  return (
    <form className="card" onSubmit={submit} data-testid="batch-tool">
      <h3>Sensitivity (batch of scenarios)</h3>
      <p className="small muted">Recalculate the outputs for several values of one input. The variation you choose determines what the results show.</p>
      <div className="row wrap">
        <CellSelect value={cell} onChange={setCell} options={ins} placeholder="Input cell" id="bt-in" />
        <input placeholder="Values, e.g. 2.4, 2.5, 2.6" value={values} onChange={(e) => setValues(e.target.value)} aria-label="Values" />
      </div>
      <OutputsPicker value={outputs} onChange={setOutputs} options={outs} />
      <div className="row"><span className="spacer" /><button className="btn primary" disabled={!!job.busy || !cell || !nums.length || nums.some(isNaN) || !outputs.length}>{job.busy ? 'Calculating…' : `Run ${nums.length || ''} scenarios`}</button></div>
      <ErrorBanner error={job.error} />
      {job.run?.results?.scenarios && <ScenarioTable run={job.run} />}
    </form>
  )
}

function GoalSeekTool() {
  const { pid, sid, nameOf } = useWB()
  const { ins, outs, knownIn, knownOut } = useOptions()
  const [f, setF] = useState({ input: ins[0]?.cell ?? '', output: outs[0]?.cell ?? '', target: '', lower: '', upper: '' })
  const [view, setView] = useState<View>('original')
  const job = useJob()
  const ok = f.input && f.output && [f.target, f.lower, f.upper].every((x) => x.trim() !== '' && !isNaN(Number(x))) && Number(f.lower) < Number(f.upper)
  async function submit(e: FormEvent) {
    e.preventDefault()
    await job.start('goal', async () => {
      await ensureMapped(pid, sid, knownIn, 'input', [f.input]); await ensureMapped(pid, sid, knownOut, 'output', [f.output])
      return api.goalSeek(pid, sid, { input: f.input, output: f.output, target: Number(f.target), lower: Number(f.lower), upper: Number(f.upper), view })
    })
  }
  const g = job.run?.results
  return (
    <form className="card" onSubmit={submit} data-testid="goal-seek-tool">
      <h3>Goal seek</h3>
      <p className="small muted">Find the input value that makes an output reach a target (e.g. the tariff for a 14% equity IRR: enter the target as the cell stores it, 0.14 when the IRR cell holds a fraction). Searches the whole range adaptively and reports every solution found.</p>
      <div className="fields">
        <label className="field">Input to change<CellSelect value={f.input} onChange={(v) => setF({ ...f, input: v })} options={ins} placeholder="Sheet!A1" id="gs-in" /></label>
        <label className="field">Output to hit<CellSelect value={f.output} onChange={(v) => setF({ ...f, output: v })} options={outs} placeholder="Sheet!A1" id="gs-out" /></label>
        <label className="field">Target<input value={f.target} inputMode="decimal" onChange={(e) => setF({ ...f, target: e.target.value })} placeholder="e.g. 0.14" /></label>
        <label className="field">Lower bound<input value={f.lower} inputMode="decimal" onChange={(e) => setF({ ...f, lower: e.target.value })} /></label>
        <label className="field">Upper bound<input value={f.upper} inputMode="decimal" onChange={(e) => setF({ ...f, upper: e.target.value })} /></label>
      </div>
      {(f.input || f.output) && <p className="small muted">{nameOf(f.input) || f.input} → {nameOf(f.output) || f.output}</p>}
      <div className="row"><ViewPicker view={view} setView={setView} /><span className="spacer" /><button className="btn primary" disabled={!!job.busy || !ok}>{job.busy ? 'Searching…' : 'Find value'}</button></div>
      <ErrorBanner error={job.error} />
      {g?.outcome && (
        <div className="gs-result" data-testid="goal-seek-result">
          <div className={`banner ${g.outcome === 'converged' ? 'ok' : 'warn'}`}>
            {g.outcome === 'converged' && <>Solution: <strong data-testid="gs-solution"><Val cell={f.input} v={g.solution} precise /></strong> gives <Val cell={f.output} v={g.achieved} precise /> (residual {fmt(g.residual, 3)}).</>}
            {g.outcome === 'multiple_solutions' && <>{g.solutions.length} solutions found; lowest discovered: <strong data-testid="gs-solution"><Val cell={f.input} v={g.lowest_solution} precise /></strong>. {g.note}</>}
            {g.outcome === 'unreachable' && <>The target is not reachable between <Val cell={f.input} v={g.search_domain[0]} /> and <Val cell={f.input} v={g.search_domain[1]} />. Achieved range: <Val cell={f.output} v={g.achieved_range?.[0]} /> to <Val cell={f.output} v={g.achieved_range?.[1]} />.</>}
            {g.outcome === 'not_converged' && <>No solution found. Closest: input <Val cell={f.input} v={g.best_input} precise /> gives <Val cell={f.output} v={g.best_output} precise />. {g.note}</>}
            {g.outcome === 'not_computable' && <>The output could not be computed in this range.</>}
          </div>
          {g.solutions?.length > 1 && <table className="grid-table"><thead><tr><th>Input</th><th>Output</th><th>Residual</th></tr></thead>
            <tbody>{g.solutions.map((s: any) => <tr key={s.input}><td className="num"><Val cell={f.input} v={s.input} precise /></td><td className="num"><Val cell={f.output} v={s.output} precise /></td><td className="num">{fmt(s.residual, 3)}</td></tr>)}</tbody></table>}
          <details className="small muted"><summary>How the search ran</summary><ul>
            <li>{g.iterations} recalculations · {g.grid_points}-point initial grid · {g.engine_ms} ms · view {g.view}</li>
            {g.invalid_points?.length > 0 && <li>{g.invalid_points.length} sampled input(s) produced errors (e.g. {fmt(g.invalid_points[0])})</li>}
            {g.discontinuities?.length > 0 && <li>Discontinuities detected near {g.discontinuities.slice(0, 3).map((d: any) => d.between ? `${fmt(d.between[0])}–${fmt(d.between[1])}` : fmt(d.at)).join(', ')}</li>}
            {g.exploration_notes?.slice(0, 5).map((n: string, i: number) => <li key={i}>{n}</li>)}
          </ul></details>
          {g.limitations && <p className="small muted">Limitations: {g.limitations}</p>}
        </div>
      )}
    </form>
  )
}

function CompareTool() {
  const { pid, sid, summary } = useWB()
  const { outs } = useOptions()
  const [outputs, setOutputs] = useState<string[]>(outs.slice(0, 3).map((o) => o.cell))
  const job = useJob()
  const approved = (summary?.correction_groups ?? []).filter((g) => g.status === 'approved').length + (summary?.corrections ?? []).filter((c) => c.patch.applied).length
  const impact = job.run?.results?.impact as Record<string, { original: unknown; corrected: unknown; delta: number | null }> | undefined
  return (
    <section className="card" data-testid="compare-tool">
      <h3>Original vs corrected model</h3>
      <p className="small muted">{approved ? `${approved} approved correction(s) are applied to a copy; the original file is unchanged.` : 'No approved corrections yet. Approve a correction group in Model health first.'}</p>
      <OutputsPicker value={outputs} onChange={setOutputs} options={outs} />
      <div className="row"><span className="spacer" /><button className="btn primary" disabled={!!job.busy || !approved || !outputs.length}
        onClick={() => job.start('compare', () => api.compare(pid, sid, outputs))}>{job.busy ? 'Calculating…' : 'Compare'}</button></div>
      <ErrorBanner error={job.error} />
      {impact && (
        <table className="grid-table result" data-testid="compare-result"><thead><tr><th>Output</th><th>Original</th><th>Corrected</th><th>Δ</th></tr></thead>
          <tbody>{Object.entries(impact).map(([k, v]) => <tr key={k}><td><CellLink cell={k} named /></td><td className="num"><Val cell={k} v={v.original} /></td><td className="num"><strong><Val cell={k} v={v.corrected} /></strong></td><td className="num">{v.delta === null ? '–' : <Val cell={k} v={v.delta} delta />}</td></tr>)}</tbody>
          <caption className="small muted">Both columns are fresh recalculations · applied: {(job.run?.results?.applied_corrections ?? []).length} correction set(s)</caption>
        </table>
      )}
    </section>
  )
}
