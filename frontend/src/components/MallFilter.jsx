import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Building2, Check, ChevronDown, Search } from 'lucide-react'
import { useApp } from '../lib/context'
import { useFetch } from '../lib/useFetch'

/**
 * Selected projects for the reports, kept in the URL as ?malls=1,2,3 (none = every project the user has).
 * Returns { ids, param, setIds, all, malls } - `param` is what the API takes as mall_ids ('' = all).
 */
export function useMallSelection(only) {
  // `only`: keep just the projects it accepts (e.g. hasFootfall - footfall & parking exist only for some segments)
  const { malls: everyMall } = useApp()
  const malls = useMemo(() => (only ? (everyMall || []).filter(only) : everyMall), [everyMall, only])
  const [sp, setSp] = useSearchParams()
  const raw = sp.get('malls') || ''
  const known = useMemo(() => new Set((malls || []).map((m) => m.id)), [malls])
  const ids = useMemo(() => raw.split(',').map(Number).filter((n) => known.has(n)), [raw, known])
  const all = !ids.length || ids.length === known.size
  const setIds = (next) => {
    const p = new URLSearchParams(sp)
    const list = [...new Set(next)].filter((n) => known.has(n)).sort((a, b) => a - b)
    if (!list.length || list.length === known.size) p.delete('malls')
    else p.set('malls', list.join(','))
    p.delete('page')
    setSp(p)
  }
  return { ids: all ? [...known] : ids, param: all ? '' : ids.join(','), setIds, all, malls: malls || [] }
}

/** Dropdown with a tick box per segment and per project (grouped by segment), search and "only". */
export default function MallFilter({ selection }) {
  const { ids, setIds, all, malls } = selection
  const { data: order } = useFetch('/segments')
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  // "All projects" unticked: every box shows empty while you tick the ones you want. Nothing changes on the page
  // until the first project is ticked; closing the list with nothing ticked keeps All projects.
  const [none, setNone] = useState(false)
  const ref = useRef(null)
  useEffect(() => { if (!open) setNone(false) }, [open])
  useEffect(() => {
    if (!open) return undefined
    const close = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false)
    const esc = (e) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', esc) }
  }, [open])

  const chosen = new Set(none ? [] : ids)
  const groups = useMemo(() => {
    const g = {}
    malls.forEach((m) => { (g[m.segment || 'Malls'] ||= []).push(m) })
    const rank = Object.fromEntries((order || []).map((s, i) => [s, i]))
    return Object.entries(g)
      .sort(([a], [b]) => (rank[a] ?? 99) - (rank[b] ?? 99) || a.localeCompare(b))
      .map(([seg, ms]) => [seg, ms.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }))])
  }, [malls, order])
  const needle = q.trim().toLowerCase()
  const shown = groups
    .map(([seg, ms]) => [seg, needle ? ms.filter((m) => `${m.code} ${m.name} ${seg}`.toLowerCase().includes(needle)) : ms])
    .filter(([, ms]) => ms.length)

  const label = (() => {
    if (all) return 'All projects'
    if (ids.length === 1) return malls.find((m) => m.id === ids[0])?.name || '1 project'
    const full = groups.filter(([, ms]) => ms.every((m) => chosen.has(m.id)))
    if (full.length && full.reduce((n, [, ms]) => n + ms.length, 0) === ids.length) return full.map(([s]) => s).join(' + ')
    return `${ids.length} projects`
  })()

  const toggle = (list, on) => {
    const next = new Set(none ? [] : ids)
    list.forEach((m) => (on ? next.add(m.id) : next.delete(m.id)))
    if (!next.size) return // keep at least one project
    setNone(false)
    setIds([...next])
  }
  const only = (list) => { setNone(false); setIds(list.map((m) => m.id)) }

  if (malls.length < 2) return null
  return (
    <div className="mall-filter" ref={ref}>
      <button type="button" className={`btn mf-btn ${all ? '' : 'is-filtered'}`} onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="dialog">
        <Building2 size={15} aria-hidden /> <span className="mf-label">{label}</span>
        {!all && <span className="mf-count">{ids.length}/{malls.length}</span>}
        <ChevronDown size={14} aria-hidden />
      </button>
      {open && (
        <div className="mf-pop" role="dialog" aria-label="Choose projects">
          {malls.length > 6 && (
            <label className="mf-search"><Search size={14} aria-hidden />
              <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find project or segment…" />
            </label>
          )}
          <label className="mf-row mf-all">
            <input type="checkbox" checked={all && !none}
              onChange={() => { if (all && !none) setNone(true); else { setNone(false); setIds(malls.map((m) => m.id)) } }} />
            <span>All projects</span><span className="mf-n">{malls.length}</span>
          </label>
          <div className="mf-list">
            {shown.map(([seg, ms]) => {
              const on = ms.filter((m) => chosen.has(m.id)).length
              return (
                <div key={seg} className="mf-group">
                  <div className="mf-row mf-seg">
                    <label>
                      <input type="checkbox" checked={on === ms.length} ref={(el) => { if (el) el.indeterminate = on > 0 && on < ms.length }}
                        onChange={(e) => toggle(ms, e.target.checked)} />
                      <span>{seg}</span>
                    </label>
                    <span className="mf-n">{on}/{ms.length}</span>
                    <button type="button" className="mf-only" onClick={() => only(ms)}>only</button>
                  </div>
                  {ms.map((m) => (
                    <div key={m.id} className="mf-row mf-mall">
                      <label>
                        <input type="checkbox" checked={chosen.has(m.id)} onChange={(e) => toggle([m], e.target.checked)} />
                        <span><strong>{m.code}</strong> <span className="muted">{m.name}</span></span>
                      </label>
                      <button type="button" className="mf-only" onClick={() => only([m])}>only</button>
                    </div>
                  ))}
                </div>
              )
            })}
            {!shown.length && <div className="muted mf-empty">No project matches “{q}”.</div>}
          </div>
          <div className="mf-foot">
            <span className={none ? 'text-warning' : 'muted'}>{none ? 'Tick at least one project' : all ? 'Showing every project' : `${ids.length} of ${malls.length} selected`}</span>
            <button type="button" className="btn btn-sm btn-primary" onClick={() => setOpen(false)}><Check size={14} /> Done</button>
          </div>
        </div>
      )}
    </div>
  )
}
