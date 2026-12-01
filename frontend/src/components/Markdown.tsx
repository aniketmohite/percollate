import { Fragment, type ReactNode } from 'react'
import { OUTCOME_TEXT, words } from '../lib/format'

/**
 * Minimal, safe Markdown for AI answers: paragraphs, headings, bold/italic, inline code, bullet and numbered lists (nested by
 * indentation). Output is React elements only - no HTML is ever injected, so answer text cannot execute anything.
 * Presentation-only clean-ups (never content changes): internal outcome codes and snake_case identifiers in inline code are shown
 * as words; numbers with more than 4 decimals are shortened for display with the exact value kept in a tooltip.
 */
export function Markdown({ text }: { text: string }) {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  let para: string[] = []
  let list: { ordered: boolean; items: { depth: number; text: string }[] } | null = null
  const flushPara = () => { if (para.length) { blocks.push(<p key={blocks.length}>{inline(para.join(' '))}</p>); para = [] } }
  const flushList = () => { if (list) { blocks.push(<Fragment key={blocks.length}>{renderList(list.items, list.ordered)}</Fragment>); list = null } }
  for (const raw of lines) {
    const line = raw.replace(/\t/g, '    ')
    const h = /^\s{0,3}(#{1,4})\s+(.*)$/.exec(line)
    const li = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(line)
    if (!line.trim()) { flushPara(); flushList(); continue }
    if (h) { flushPara(); flushList(); blocks.push(<h4 key={blocks.length} className="md-h">{inline(h[2])}</h4>); continue }
    if (li) {
      flushPara()
      const ordered = /\d/.test(li[2])
      if (!list) list = { ordered, items: [] }
      list.items.push({ depth: Math.floor(li[1].length / 2), text: li[3] }); continue
    }
    if (list && /^\s{2,}\S/.test(line)) { list.items[list.items.length - 1].text += ' ' + line.trim(); continue }
    flushList(); para.push(line.trim())
  }
  flushPara(); flushList()
  return <div className="md">{blocks}</div>
}

function renderList(items: { depth: number; text: string }[], ordered: boolean): ReactNode {
  // build a nested structure from depths
  type Node = { text: string; children: Node[] }
  const root: Node[] = []; const stack: { depth: number; nodes: Node[] }[] = [{ depth: -1, nodes: root }]
  for (const it of items) {
    while (stack.length > 1 && it.depth <= stack[stack.length - 1].depth) stack.pop()
    const n: Node = { text: it.text, children: [] }
    stack[stack.length - 1].nodes.push(n)
    stack.push({ depth: it.depth, nodes: n.children })
  }
  const render = (nodes: Node[], top: boolean): ReactNode => {
    const L = top && ordered ? 'ol' : 'ul'
    return <L>{nodes.map((n, i) => <li key={i}>{inline(n.text)}{n.children.length > 0 && render(n.children, false)}</li>)}</L>
  }
  return render(root, true)
}

/** Inline: `code`, **bold**, *italic*, then number shortening. */
function inline(s: string): ReactNode[] {
  const out: ReactNode[] = []
  const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(__[^_]+__)|(\*[^*\s][^*]*\*)/g
  let last = 0, m: RegExpExecArray | null, k = 0
  while ((m = re.exec(s))) {
    if (m.index > last) out.push(...plain(s.slice(last, m.index), k++))
    const t = m[0]
    if (t.startsWith('`')) out.push(<Code key={`c${k++}`} text={t.slice(1, -1)} />)
    else if (t.startsWith('**') || t.startsWith('__')) out.push(<strong key={`b${k++}`}>{plain(t.slice(2, -2), k++)}</strong>)
    else out.push(<em key={`i${k++}`}>{plain(t.slice(1, -1), k++)}</em>)
    last = m.index + t.length
  }
  if (last < s.length) out.push(...plain(s.slice(last), k++))
  return out
}

const LONG_NUM = /-?\d+\.\d{5,}/g
const CODE_WORD = new RegExp(`\\b(${Object.keys(OUTCOME_TEXT).join('|')})\\b`, 'g')

function plain(s: string, key: number): ReactNode[] {
  const t = s.replace(CODE_WORD, (c) => OUTCOME_TEXT[c] ?? c)
  const out: ReactNode[] = []; let last = 0, m: RegExpExecArray | null, i = 0
  LONG_NUM.lastIndex = 0
  while ((m = LONG_NUM.exec(t))) {
    if (m.index > last) out.push(t.slice(last, m.index))
    const v = Number(m[0])
    out.push(<span key={`n${key}-${i++}`} className="num-short" title={`exact value ${m[0]}`}>{Number(v.toFixed(4)).toString()}</span>)
    last = m.index + m[0].length
  }
  if (last < t.length) out.push(t.slice(last))
  return out
}

function Code({ text }: { text: string }) {
  if (OUTCOME_TEXT[text]) return <>{OUTCOME_TEXT[text]}</>
  if (/^[a-z][a-z0-9]*(_[a-z0-9]+)+$/.test(text)) return <>{words(text)}</>        // internal identifier → words
  if (/^[0-9a-f]{24,}$/.test(text)) return <span className="muted" title={text}>(reference {text.slice(0, 8)})</span>
  return <code>{text}</code>                                                          // cell references, formulas
}
