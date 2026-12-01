import { useState } from 'react'

/** Small SVG charts. One y-axis per chart (never dual-axis); hover tooltips; reference lines; values come from the backend only. */
export const INK = { text: '#1c2430', muted: '#5b6676', grid: '#e8ebef', axis: '#c8ccd3', s1: '#257de0', s1band: '#b6d5f8', s2: '#f47230', surface: '#ffffff' }

export interface XYPoint { x: number; y: number | null; lo?: number | null; hi?: number | null; tip: string }
export interface RefLine { x?: number; y?: number; label: string }

const W = 640, H = 220, M = { l: 56, r: 16, t: 16, b: 36 }

function ticks(lo: number, hi: number, n = 5, integer = false) {
  if (integer) { const st = Math.max(1, Math.ceil((hi - lo) / n)); const out = []; for (let v = Math.ceil(lo); v <= hi; v += st) out.push(v); return out }
  const step = (hi - lo) / n
  return Array.from({ length: n + 1 }, (_, i) => lo + i * step)
}

export function LineChart({ title, points, xLabel, yLabel, yFmt, xFmt, refs = [], yMin, yMax, band = false, step = false, integerY = false }: {
  title: string; points: XYPoint[]; xLabel: string; yLabel: string; yFmt: (v: number) => string; xFmt: (v: number) => string
  refs?: RefLine[]; yMin?: number; yMax?: number; band?: boolean; step?: boolean; integerY?: boolean
}) {
  const [hover, setHover] = useState<number | null>(null)
  const pts = points.filter((p) => p.y !== null)
  if (!pts.length) return <p className="muted small">No values to chart.</p>
  const xs = points.map((p) => p.x)
  const x0 = Math.min(...xs), x1 = Math.max(...xs)
  const ys = pts.flatMap((p) => [p.y as number, p.lo ?? (p.y as number), p.hi ?? (p.y as number)]).concat(refs.filter((r) => r.y !== undefined).map((r) => r.y as number))
  const y0 = yMin ?? Math.min(...ys), y1 = yMax ?? Math.max(...ys)
  const sx = (x: number) => M.l + ((x - x0) / (x1 - x0 || 1)) * (W - M.l - M.r)
  const sy = (y: number) => H - M.b - ((y - y0) / (y1 - y0 || 1)) * (H - M.t - M.b)
  const path = (key: 'y' | 'lo' | 'hi') => {
    const seq = points.filter((p) => (p[key] ?? null) !== null)
    return seq.map((p, i) => {
      const X = sx(p.x), Y = sy(p[key] as number)
      if (!step || i === 0) return `${i ? 'L' : 'M'}${X},${Y}`
      return `H${X} V${Y}`
    }).join(' ')
  }
  const bandPath = band ? (() => {
    const seq = points.filter((p) => p.lo != null && p.hi != null)
    if (!seq.length) return ''
    const top = seq.map((p, i) => `${i ? 'L' : 'M'}${sx(p.x)},${sy(p.hi as number)}`).join(' ')
    const bot = [...seq].reverse().map((p) => `L${sx(p.x)},${sy(p.lo as number)}`).join(' ')
    return `${top} ${bot} Z`
  })() : ''
  const hp = hover !== null ? points[hover] : null
  return (
    <figure className="chart" aria-label={title}>
      <figcaption className="small"><strong>{title}</strong></figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title} onMouseLeave={() => setHover(null)}
           onMouseMove={(e) => {
             const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
             const x = ((e.clientX - r.left) / r.width) * W
             let best = 0, bd = Infinity
             points.forEach((p, i) => { const d = Math.abs(sx(p.x) - x); if (d < bd) { bd = d; best = i } })
             setHover(best)
           }}>
        {ticks(y0, y1, 4, integerY).map((t) => (
          <g key={t}><line x1={M.l} x2={W - M.r} y1={sy(t)} y2={sy(t)} stroke={INK.grid} />
            <text x={M.l - 6} y={sy(t) + 4} textAnchor="end" fontSize="11" fill={INK.muted}>{yFmt(t)}</text></g>
        ))}
        {ticks(x0, x1, Math.min(8, points.length - 1 || 1)).map((t) => (
          <text key={t} x={sx(t)} y={H - M.b + 16} textAnchor="middle" fontSize="11" fill={INK.muted}>{xFmt(t)}</text>
        ))}
        <line x1={M.l} x2={W - M.r} y1={H - M.b} y2={H - M.b} stroke={INK.axis} />
        <text x={(M.l + W - M.r) / 2} y={H - 4} textAnchor="middle" fontSize="11" fill={INK.muted}>{xLabel}</text>
        <text x={12} y={M.t + (H - M.t - M.b) / 2} textAnchor="middle" fontSize="11" fill={INK.muted} transform={`rotate(-90 12 ${M.t + (H - M.t - M.b) / 2})`}>{yLabel}</text>
        {bandPath && <path d={bandPath} fill={INK.s1band} opacity={0.7} />}
        <path d={path('y')} fill="none" stroke={INK.s1} strokeWidth={2} strokeLinejoin="round" />
        {refs.map((r, i) => r.x !== undefined ? (
          <g key={i}><line x1={sx(r.x)} x2={sx(r.x)} y1={M.t} y2={H - M.b} stroke={INK.text} strokeDasharray="4 3" />
            <text x={sx(r.x) + 4} y={M.t + 10 + 13 * i} fontSize="11" fill={INK.text}>{r.label}</text></g>
        ) : (
          <g key={i}><line x1={M.l} x2={W - M.r} y1={sy(r.y as number)} y2={sy(r.y as number)} stroke={INK.s2} strokeDasharray="4 3" strokeWidth={1.5} />
            <text x={W - M.r - 4} y={sy(r.y as number) - 4} textAnchor="end" fontSize="11" fill={INK.text}>{r.label}</text></g>
        ))}
        {hp && hp.y !== null && (
          <g pointerEvents="none">
            <line x1={sx(hp.x)} x2={sx(hp.x)} y1={M.t} y2={H - M.b} stroke={INK.axis} />
            <circle cx={sx(hp.x)} cy={sy(hp.y)} r={5} fill={INK.s1} stroke={INK.surface} strokeWidth={2} />
          </g>
        )}
      </svg>
      {hp && <div className="chart-tip small" role="status">{hp.tip}</div>}
    </figure>
  )
}

export function DotStrip({ title, items, fmt, xLabel }: { title: string; items: { v: number; label: string }[]; fmt: (v: number) => string; xLabel: string }) {
  const [hover, setHover] = useState<number | null>(null)
  if (!items.length) return null
  const vs = items.map((i) => i.v); const lo = Math.min(...vs), hi = Math.max(...vs)
  const pad = (hi - lo) * 0.1 || 0.05
  const a = lo - pad, b = hi + pad
  const sx = (v: number) => M.l + ((v - a) / (b - a)) * (W - M.l - M.r)
  const stackY: Record<string, number> = {}
  return (
    <figure className="chart" aria-label={title}>
      <figcaption className="small"><strong>{title}</strong></figcaption>
      <svg viewBox={`0 0 ${W} 120`} role="img" aria-label={title}>
        {ticks(a, b, 6).map((t) => <text key={t} x={sx(t)} y={100} textAnchor="middle" fontSize="11" fill={INK.muted}>{fmt(t)}</text>)}
        <line x1={M.l} x2={W - M.r} y1={84} y2={84} stroke={INK.axis} />
        <text x={(M.l + W - M.r) / 2} y={116} textAnchor="middle" fontSize="11" fill={INK.muted}>{xLabel}</text>
        {items.map((it, i) => {
          const k = it.v.toFixed(3); stackY[k] = (stackY[k] ?? 0) + 1
          const cy = 84 - 10 * stackY[k]
          return <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <circle cx={sx(it.v)} cy={cy} r={12} fill="transparent" />
            <circle cx={sx(it.v)} cy={cy} r={5} fill={INK.s1} stroke={INK.surface} strokeWidth={2} />
          </g>
        })}
      </svg>
      <div className="chart-tip small" role="status">{hover !== null ? `${items[hover].label}: ${fmt(items[hover].v)}` : 'Hover a dot for the auction.'}</div>
    </figure>
  )
}
