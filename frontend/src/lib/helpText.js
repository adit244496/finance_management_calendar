import { GLOSSARY } from './glossary'
import { PAGE_HELP, helpFor } from './pageHelp'
import { term } from './glossary'

/** Plain text of a help entry written as JSX (<>…<b>…</b>…</>). */
export function jsxText(node) {
  if (node == null || node === false || node === true) return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(jsxText).join('')
  if (node.props) return jsxText(node.props.children)
  return ''
}

/** The help of a page as text (what the online AI is given about the page the user is on). */
export function pageHelpText(pathname, search = '') {
  const h = helpFor(pathname, search)
  const lines = [h.title, 'Steps:', ...h.steps.map((s, i) => `${i + 1}. ${jsxText(s)}`)]
  if (h.more?.length) lines.push('Good to know:', ...h.more.map((s) => `- ${jsxText(s)}`))
  const words = (h.terms || []).map(term).filter(Boolean)
  if (words.length) lines.push('Short forms:', ...words.map((w) => `- ${w.label}: ${w.text}`))
  return { title: h.title, text: lines.join('\n') }
}

const STOP = new Set(['how', 'do', 'i', 'a', 'an', 'the', 'to', 'is', 'of', 'in', 'on', 'for', 'and', 'or', 'can', 'what', 'where', 'my', 'me', 'it', 'with', 'this', 'that', 'be', 'are'])
const words = (t) => t.toLowerCase().replace(/[^a-z0-9 ]+/g, ' ').split(/\s+/).filter((w) => w.length > 1 && !STOP.has(w))

/** Offline help search over every page's help and the glossary: best matches first. */
export function searchHelp(query) {
  const q = words(query)
  if (!q.length) return []
  const score = (text) => {
    const t = text.toLowerCase()
    return q.reduce((s, w) => s + (t.includes(w) ? (t.includes(` ${w} `) ? 2 : 1) : 0), 0)
  }
  const hits = []
  PAGE_HELP.forEach((h) => {
    ;[...h.steps.map((s) => ['step', s]), ...(h.more || []).map((s) => ['more', s])].forEach(([kind, s]) => {
      const text = jsxText(s)
      const sc = score(`${h.title} ${text}`) + (score(h.title) ? 1 : 0)
      if (sc > 0) hits.push({ page: h.title, path: h.path + (h.view ? `?view=${h.view}` : ''), text, kind, score: sc })
    })
  })
  Object.keys(GLOSSARY).forEach((k) => {
    const w = term(k)
    const sc = score(`${w.label} ${w.text}`)
    if (sc > 0) hits.push({ page: 'Short forms', path: null, text: `${w.label} – ${w.text}`, kind: 'term', score: sc + 0.5 })
  })
  return hits.sort((a, b) => b.score - a.score).slice(0, 8)
}
