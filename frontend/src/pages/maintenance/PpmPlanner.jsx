import { pageZoom } from '../../lib/fitScreen'
import { Fragment, memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { CalendarCog, ChevronLeft, ChevronRight, CopyPlus, History, Lock, Pencil, Printer, Repeat, Save, Search, Send, Undo2, X } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { Wordmark } from '../../components/Brand'
import { Alert, ErrorBox, Field, InfoTip, Modal, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtDate, fmtDateTime, todayISO } from '../../lib/format'
import { confirmLeave, draftStore, useLeaveGuard } from '../../lib/leaveGuard'
import { FREQUENCIES, FREQ_SHORT } from '../../lib/maintenance'
import { useFetch } from '../../lib/useFetch'
import { FREQ_LABEL, MON, PERIOD_WORD, STATUS_CLS, STATUS_TEXT, analyse, fyOf, inWindow, iso, parse, periodLabel, periodOf, periodRange, rowState } from '../../lib/ppmPlan'
import { usePhone } from '../../lib/usePhone'
import PlanSheetFile from './PlanSheetFile'
import TaskModal from './TaskModal'

const DOW = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
/** Due-window filters (relative to today, financial-year quarters / halves / year). */
const WINDOWS = [['all', 'All'], ['today', 'Today'], ['week', 'This week'], ['month', 'This month'],
  ['quarter', 'This quarter'], ['half', 'This half-year'], ['year', 'This year']]
const WINDOW_TITLE = { today: 'Due today', week: 'Due this week', month: 'Due this month', quarter: 'Due this quarter',
  half: 'Due this half-year', year: 'Due this year' }
function windowRange(kind, today, fy) {
  const d = parse(today)
  if (kind === 'today') return [today, today]
  if (kind === 'week') {
    const mon = new Date(d); mon.setDate(d.getDate() - ((d.getDay() + 6) % 7))
    const sun = new Date(mon); sun.setDate(mon.getDate() + 6)
    return [iso(mon), iso(sun)]
  }
  if (kind === 'month') return [iso(new Date(d.getFullYear(), d.getMonth(), 1)), iso(new Date(d.getFullYear(), d.getMonth() + 1, 0))]
  if (kind === 'quarter') return periodRange(fyOf(today), 'quarterly', periodOf('quarterly', today))
  if (kind === 'half') return periodRange(fyOf(today), 'half_yearly', periodOf('half_yearly', today))
  if (kind === 'year') return [`${fy}-04-01`, `${fy + 1}-03-31`]
  return null
}
const Row = memo(function Row({ row, sl, freqSpan, data, editing, draft, error, flash, onFreq, onAssign, onTick, onRepeat, onOpen, onCopyRow, prev, catDefaultName, assignees, focus, winWeeks, compact }) {
  const st = rowState(row, draft)
  const a = editing ? analyse(row, st, data) : null
  const cellsByWeek = useMemo(() => Object.fromEntries(row.cells.map((c) => [c.w, c])), [row.cells])
  const letter = st.frequency ? FREQ_SHORT[st.frequency] || '' : ''
  const ticked = new Set(st.weeks)
  const hist = row.schedule?.has_history
  const weekStart = (w) => data.weeks[w - 1].start

  return (
    <tr className={`pp-row ${error ? 'has-error' : ''} ${draft ? 'is-dirty' : ''}`}>
      {!compact && <td className="pp-sl">{sl}</td>}
      <td className="pp-asset">
        <span className="pp-asset-line">
          <span className="pp-asset-name">{row.asset.name}</span>
          <InfoTip text={row.asset.title} heading={`${row.asset.name} – actual name`} label={`Actual name of ${row.asset.name}`} />
        </span>
        {row.asset.title && <span className="pp-asset-title">{row.asset.title}</span>}
        {error && <span className="pp-row-error">{error}</span>}
      </td>
      {editing ? (
        <td className="pp-freq pp-freq-edit">
          <select value={st.frequency} onChange={(e) => onFreq(row, e.target.value)} aria-label={`Frequency for ${row.asset.name}`}
            title={hist ? 'Has jobs on record – change the frequency on the schedule list to keep its history' : ''}>
            <option value="">—</option>
            <option value="none" disabled={hist}>No PPM</option>
            {FREQUENCIES.map(([v, l]) => <option key={v} value={v} disabled={hist && row.schedule.frequency !== v}>{l}</option>)}
          </select>
          {prev && (
            <button type="button" className="pp-copy-row" onClick={() => onCopyRow(row, prev)}
              title={`Copy last year: ${prev.frequency === 'none' ? 'No PPM' : FREQ_LABEL[prev.frequency] || ''}${prev.weeks.length ? ` – weeks ${prev.weeks.join(', ')}` : ''}`}>
              <Undo2 size={11} /> last yr
            </button>
          )}
          {a && (
            <span className="pp-freq-meta">
              <span className={`pp-count ${a.ok === a.required.length ? 'is-ok' : 'is-warn'}`}>{a.ok}/{a.required.length}</span>
              {a.missing.length > 0 && st.weeks.length > 0 && (
                <button type="button" className="pp-repeat" onClick={() => onRepeat(row)} title="Repeat the same week of the period in every missing period">
                  <Repeat size={12} />
                </button>
              )}
            </span>
          )}
          {st.frequency === 'weekly' && <span className="pp-freq-meta"><span className="pp-count is-ok">every week</span></span>}
          {st.frequency === 'none' && <span className="pp-freq-meta"><span className="pp-count is-ok">no PPM needed</span></span>}
        </td>
      ) : freqSpan > 0 ? (
        <td className="pp-freq" rowSpan={freqSpan} title={row.schedule?.frequency_label}>
          <span>{row.schedule ? (compact ? FREQ_SHORT[row.schedule.frequency] : row.schedule.frequency_label) : '—'}</span>
        </td>
      ) : null}
      {editing && (
        <td className="pp-assign">
          <select value={st.assigned_user_id || ''} onChange={(e) => onAssign(row, e.target.value ? Number(e.target.value) : null)} disabled={!st.frequency}
            aria-label={`Assigned to for ${row.asset.name}`}>
            <option value="">{catDefaultName ? `Default · ${catDefaultName}` : 'System default'}</option>
            {assignees.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
          </select>
        </td>
      )}
      {data.weeks.map((w) => {
        const cell = cellsByWeek[w.n]
        const cur = (w.n === data.current_week ? ' is-now' : '') + (winWeeks?.has(w.n) ? ' pp-in' : '')
        if (!editing) {
          if (!cell) return <td key={w.n} className={`pp-w${cur}`} />
          const lbl = `${row.asset.name} · week ${w.n} · ${STATUS_TEXT[cell.s]}`
          const dim = focus && (focus.kind === 'overdue' ? cell.s !== 'overdue' : (cell.s === 'overdue' || !inWindow(cell, focus.range)))
          return (
            <td key={w.n} className={`pp-w${cur}${dim ? ' pp-dim' : ''}`}>
              <button type="button" className={`pp-box ${STATUS_CLS[cell.s]}`} onClick={() => onOpen(row, cell)} title={lbl} aria-label={lbl}>
                {cell.s === 'cancelled' ? '–' : letter}
              </button>
            </td>
          )
        }
        // ---- edit mode
        if (!st.frequency || st.frequency === 'none') return <td key={w.n} className={`pp-w${cur}`} />
        if (st.frequency === 'weekly') return <td key={w.n} className={`pp-w${cur}`}><span className="pp-box pp-auto">W</span></td>
        const p = periodOf(st.frequency, w.start)
        const lockedWeek = a.closed.get(p)
        const prev = w.n > 1 ? periodOf(st.frequency, weekStart(w.n - 1)) : -1
        const edge = p !== prev ? ' pp-edge' : ''
        const notRequired = !a.required.includes(p)
        const missing = a.missing.includes(p) ? ' pp-missing' : ''
        const band = p % 2 ? ' pp-band' : ''
        const fl = flash === `${row.key}:${w.n}` ? ' pp-flash' : ''
        if (lockedWeek === w.n) {
          const c = cellsByWeek[w.n]
          return (
            <td key={w.n} className={`pp-w${cur}${edge}${band}`}>
              <span className={`pp-box ${STATUS_CLS[c.s]} pp-locked`} title="Closed by a recorded job – cannot be moved"><Lock size={9} /></span>
            </td>
          )
        }
        const disabled = lockedWeek != null || notRequired
        return (
          <td key={w.n} className={`pp-w${cur}${edge}${band}${missing}${disabled ? ' pp-off' : ''}`}>
            <button type="button" className={`pp-tick ${ticked.has(w.n) ? 'is-on' : ''}${fl}`} onClick={() => onTick(row, w.n)}
              aria-pressed={ticked.has(w.n)} aria-label={`${row.asset.name} week ${w.n}`}>
              {ticked.has(w.n) ? letter : ''}
            </button>
          </td>
        )
      })}
    </tr>
  )
})

/** Planning window, deadline, lock and submission state of the year's plan. */
function PlanStatusBar({ data, fy, showMissing, setShowMissing, onSubmit, submitting, editing, dirty }) {
  const w = data.window
  const st = data.status
  const comp = data.completeness
  const label = `FY ${fy}-${String(fy + 1).slice(-2)}`
  const planned = comp.assets - comp.missing.length
  const today = data.today
  const daysLeft = Math.ceil((new Date(w.due) - new Date(today)) / 86400000)
  let tone = 'info'
  let head
  if (w.state === 'not_open') head = <>Planning for <strong>{label}</strong> opens on <strong>{fmtDate(w.opens)}</strong>. The plan is due by {fmtDate(w.due)} and can be changed until {fmtDate(w.last_edit_day)}.</>
  else if (st.submitted) {
    tone = 'success'
    head = <><strong>{label} plan submitted</strong> by {st.submitted_by} on {fmtDateTime(st.submitted_at)}. {w.state === 'open' ? `It can still be changed until ${fmtDate(w.last_edit_day)}.` : `Locked since ${fmtDate(w.locks)}.`}</>
  } else if (w.state === 'locked') {
    tone = 'error'
    head = <><Lock size={14} aria-hidden /> The <strong>{label}</strong> plan was <strong>never submitted</strong> and is locked since {fmtDate(w.locks)}.</>
  } else if (w.overdue) {
    tone = 'error'
    head = <>The <strong>{label}</strong> plan was due on <strong>{fmtDate(w.due)}</strong> and is <strong>not submitted</strong>. It can be completed until {fmtDate(w.last_edit_day)}.</>
  } else {
    tone = 'warning'
    head = <>Planning for <strong>{label}</strong> is open – submit it by <strong>{fmtDate(w.due)}</strong> ({daysLeft} day{daysLeft === 1 ? '' : 's'} left). Changes are possible until {fmtDate(w.last_edit_day)}.</>
  }
  return (
    <Alert type={tone}>
      <div className="plan-bar">
        <div className="plan-bar-text">
          <div>{head}</div>
          {w.state !== 'not_open' && (
            <div className="plan-bar-progress">
              <span className={`pp-count ${comp.complete ? 'is-ok' : 'is-warn'}`}>{planned}/{comp.assets} equipment planned</span>
              {comp.missing.length > 0 && <button type="button" className="link-btn" onClick={() => setShowMissing((s) => !s)}>{showMissing ? 'Hide' : 'Show'} what is missing ({comp.missing.length})</button>}
              {w.state === 'locked' && data.can_edit && <span className="muted small">You may still change it – a reason is required.</span>}
            </div>
          )}
          {showMissing && comp.missing.length > 0 && (
            <ul className="plan-missing">{comp.missing.slice(0, 40).map((m) => <li key={m.asset + m.reason}><strong>{m.asset}</strong> – {m.reason}</li>)}
              {comp.missing.length > 40 && <li>…and {comp.missing.length - 40} more</li>}</ul>
          )}
        </div>
        {data.can_submit && !editing && (
          <button className="btn btn-sm btn-primary" onClick={onSubmit} disabled={submitting || !comp.complete || dirty}
            title={!comp.complete ? 'Every equipment needs a frequency (or No PPM) and all its weeks planned' : ''}>
            {submitting ? <span className="spinner spinner-light" /> : <Send size={14} />} {st.submitted ? 'Re-submit plan' : `Submit ${label} plan`}
          </button>
        )}
      </div>
    </Alert>
  )
}

const FIRST_ROWS = 40
const ROW_BATCH = 60

export default function PpmPlanner({ mallId, mallName, bump }) {
  const { notify, has, user } = useApp()
  const [params] = useSearchParams()
  const [fy, setFy] = useState(() => Number(params.get('fy')) || fyOf(todayISO()))
  const [prevPlan, setPrevPlan] = useState(null)   // last year's rows, for "copy last year" per equipment
  const [reasonAsk, setReasonAsk] = useState(null) // reason prompt when saving after the lock
  const [showMissing, setShowMissing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const { data, error, loading, reload, setData } = useFetch('/maintenance/ppm-plan', { mall_id: mallId, fy })
  const [editing, setEditing] = useState(false)
  const [drafts, setDrafts] = useState({})
  const draftsRef = useRef(drafts)
  draftsRef.current = drafts
  const [catDrafts, setCatDrafts] = useState({})
  const [rowErrors, setRowErrors] = useState({})
  const [flash, setFlash] = useState(null)
  const [busy, setBusy] = useState(false)
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(null)
  // Progressive rendering: the first rows appear at once, the rest are added in small batches right
  // after, so the page opens quickly however many assets a project has.
  const [shown, setShown] = useState(FIRST_ROWS)
  const [win, setWin] = useState('all') // due-window filter
  const scrollRef = useRef(null)
  const manage = has('maintenance.schedules', 'ppm_plan.override') && data?.can_edit
  // Phones: the same grid, compact - month + week header only, a narrow equipment column, frequency as a letter
  const compact = usePhone()

  const dirty = Object.keys(drafts).length + Object.keys(catDrafts).length
  const dirtyRef = useRef(0)
  dirtyRef.current = dirty
  useLeaveGuard(() => dirtyRef.current > 0, () => `unsaved PPM plan changes for FY ${fy}-${String(fy + 1).slice(-2)} (${dirtyRef.current} row(s))`, true)
  const draftKey = user && mallId ? `fm_draft_ppmplan:${user.id}:${mallId}:${fy}` : null
  const [savedDraft, setSavedDraft] = useState(null)
  useEffect(() => { setSavedDraft(draftKey ? draftStore.get(draftKey) : null) }, [draftKey, data])
  useEffect(() => {
    if (!editing || !draftKey || !dirty) return undefined
    const t = window.setTimeout(() => draftStore.set(draftKey, { drafts, catDrafts }), 400)
    return () => window.clearTimeout(t)
  }, [drafts, catDrafts, editing, draftKey, dirty])
  const restoreDraft = () => {
    const keys = new Set((data?.rows || []).map((r) => r.key))
    const kept = Object.fromEntries(Object.entries(savedDraft.drafts || {}).filter(([k]) => keys.has(k)))
    setDrafts(kept); setCatDrafts(savedDraft.catDrafts || {}); setRowErrors({}); setEditing(true); setSavedDraft(null)
    notify(`Restored ${Object.keys(kept).length} unsaved row(s) of the plan – review and save`)
  }
  const discardDraft = () => { draftStore.clear(draftKey); setSavedDraft(null) }
  const changeFy = async (n) => {
    if (!(await confirmLeave())) return
    setDrafts({}); setCatDrafts({}); setRowErrors({}); setEditing(false); setFy(n)
  }

  const userName = useMemo(() => Object.fromEntries((data?.assignees || []).map((u) => [u.id, u.name])), [data])
  const catDefault = (cid) => (cid in catDrafts ? catDrafts[cid] : data?.categories.find((c) => c.id === cid)?.default_user_id)

  // ---- header geometry: months over week columns, day numbers per weekday row
  const head = useMemo(() => {
    if (!data) return null
    const months = []
    data.weeks.forEach((w) => {
      const d = parse(w.start)
      const key = `${d.getFullYear()}-${d.getMonth()}`
      const last = months[months.length - 1]
      if (last && last.key === key) last.span += 1
      else months.push({ key, span: 1, label: `${MON[d.getMonth()]}-${String(d.getFullYear()).slice(-2)}`, idx: months.length })
    })
    const days = DOW.map((_, di) => data.weeks.map((w) => {
      const s = parse(w.start); const e = parse(w.end)
      const monday = new Date(s); monday.setDate(s.getDate() - ((s.getDay() + 6) % 7))
      const d = new Date(monday); d.setDate(monday.getDate() + di)
      if (d < s || d > e) return null
      return { day: d.getDate(), odd: (d.getMonth() + 12 - 3) % 2 === 1, today: iso(d) === data.today }
    }))
    return { months, days }
  }, [data])

  // ---- rows grouped by system, with SL numbers and frequency merges like the sheet
  const isCurrentFy = !!data?.current_week
  const visibleRows = useMemo(() => {
    if (!data) return []
    const needle = q.trim().toLowerCase()
    return data.rows.filter((r) => (editing || r.schedule) && (!needle || `${r.asset.name} ${r.asset.title || ''}`.toLowerCase().includes(needle)))
  }, [data, q, editing])
  const activeWin = editing || !data ? 'all' : (isCurrentFy || win === 'year' ? win : 'all')
  const range = useMemo(() => (data && activeWin !== 'all' ? windowRange(activeWin, data.today, data.fy) : null), [data, activeWin])
  // job counts per window (for the buttons) and overdue count
  const counts = useMemo(() => {
    const out = { overdue: 0 }
    if (!data) return out
    const ranges = Object.fromEntries(WINDOWS.filter(([k]) => k !== 'all').map(([k]) => [k, windowRange(k, data.today, data.fy)]))
    for (const r of visibleRows) {
      for (const c of r.cells) {
        if (c.s === 'overdue') { out.overdue += 1; continue }
        for (const [k, rg] of Object.entries(ranges)) if (inWindow(c, rg)) out[k] = (out[k] || 0) + 1
      }
    }
    return out
  }, [data, visibleRows])

  /** [{key, title, tone, count, groups:[{id, name, rows:[{row, sl, span}]}]}] */
  const sections = useMemo(() => {
    let sl = 0
    const build = (rows) => {
      const out = []
      rows.forEach((r) => {
        let g = out[out.length - 1]
        if (!g || g.id !== r.asset.category_id) {
          g = { id: r.asset.category_id, name: r.asset.category, rows: [] }
          out.push(g)
        }
        sl += 1
        g.rows.push({ row: r, sl, span: 1 })
      })
      out.forEach((g) => {
        let i = 0
        while (i < g.rows.length) {
          const f = g.rows[i].row.schedule?.frequency || ''
          let j = i + 1
          while (j < g.rows.length && (g.rows[j].row.schedule?.frequency || '') === f) { g.rows[j].span = 0; j++ }
          g.rows[i].span = j - i
          i = j
        }
      })
      return out
    }
    if (!range) return [{ key: 'all', groups: build(visibleRows) }]
    const overdue = visibleRows.filter((r) => r.cells.some((c) => c.s === 'overdue'))
    const due = visibleRows.filter((r) => r.cells.some((c) => c.s !== 'overdue' && inWindow(c, range)))
    const overdueSec = { key: 'overdue', title: 'Overdue – not done', tone: 'overdue', count: counts.overdue, groups: build(overdue) }
    const dueSec = { key: 'due', title: WINDOW_TITLE[activeWin], tone: 'due', count: counts[activeWin] || 0, groups: build(due),
      sub: `${parse(range[0]).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}${range[0] !== range[1] ? ` – ${parse(range[1]).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}` : ''}` }
    return activeWin === 'today' ? [dueSec, overdueSec] : [overdueSec, dueSec] // Today: today's jobs first
  }, [visibleRows, range, activeWin, counts])
  const focusOverdue = useMemo(() => ({ kind: 'overdue' }), [])
  const focusDue = useMemo(() => (range ? { kind: 'window', range } : null), [range])
  const winWeeks = useMemo(() => (range && data ? new Set(data.weeks.filter((w) => w.start <= range[1] && w.end >= range[0]).map((w) => w.n)) : null), [range, data])
  // scroll the grid to the chosen window
  useEffect(() => {
    if (!winWeeks?.size || !scrollRef.current) return
    const first = Math.min(...winWeeks)
    const th = scrollRef.current.querySelector(`th[data-w="${first}"]`)
    if (th) scrollRef.current.scrollLeft = Math.max(0, th.offsetLeft - (compact ? 150 : 386) - 24)
  }, [winWeeks]) // eslint-disable-line react-hooks/exhaustive-deps
  // phones: open the grid at the current week
  useEffect(() => {
    if (!compact || !scrollRef.current || !data?.current_week || winWeeks?.size) return
    const th = scrollRef.current.querySelector(`th[data-w="${data.current_week}"]`)
    if (th) scrollRef.current.scrollLeft = Math.max(0, th.offsetLeft - 150 - 40)
  }, [compact, data, editing]) // eslint-disable-line react-hooks/exhaustive-deps
  const totalRows = useMemo(() => sections.reduce((n, sec) => n + sec.groups.reduce((m, g) => m + g.rows.length, 0), 0), [sections])

  // The sheet scrolls with the page (not inside a box). Its heading rows stay frozen just under the app header:
  // a box that scrolls sideways cannot pin them to the page with CSS, so they are moved down as the page scrolls.
  const barRef = useRef(null)
  const [hbar, setHbar] = useState(0) // width of the sheet when it is wider than the screen (then the pinned scrollbar shows)
  useEffect(() => {
    const box = scrollRef.current
    const table = box?.querySelector('table.pp-table')
    if (!box || !table || !table.tHead) return undefined
    if (compact) { // phones keep the original sheet: scrolls inside its box, headings stick there
      setHbar(0); table.style.removeProperty('--pp-shift'); table.classList.remove('pp-head-frozen')
      return undefined
    }
    const place = () => {
      const z = pageZoom()
      const app = document.querySelector('.deck-head')
      const top = app && getComputedStyle(app).position === 'sticky' ? app.getBoundingClientRect().bottom : 0
      const r = table.getBoundingClientRect()
      const hh = table.tHead.getBoundingClientRect().height
      const shift = Math.max(0, Math.min(top - r.top, r.height - hh))
      table.style.setProperty('--pp-shift', `${shift / z}px`)
      table.classList.toggle('pp-head-frozen', shift > 0)
    }
    const measure = () => { setHbar(box.scrollWidth > box.clientWidth + 1 ? box.scrollWidth : 0); place() }
    measure()
    window.addEventListener('scroll', place, { passive: true })
    window.addEventListener('resize', measure)
    const ro = new ResizeObserver(measure)
    ro.observe(table)
    return () => { window.removeEventListener('scroll', place); window.removeEventListener('resize', measure); ro.disconnect() }
  }, [data, editing, compact, shown]) // eslint-disable-line react-hooks/exhaustive-deps
  const syncFromBox = () => { const b = barRef.current, box = scrollRef.current; if (b && box && Math.abs(b.scrollLeft - box.scrollLeft) > 1) b.scrollLeft = box.scrollLeft }
  const syncFromBar = () => { const b = barRef.current, box = scrollRef.current; if (b && box && Math.abs(b.scrollLeft - box.scrollLeft) > 1) box.scrollLeft = b.scrollLeft }
  useEffect(() => { setShown(FIRST_ROWS) }, [data, q, editing, activeWin])
  useEffect(() => {
    if (shown >= totalRows) return undefined
    const id = window.setTimeout(() => setShown((n) => n + ROW_BATCH), 0)
    return () => window.clearTimeout(id)
  }, [shown, totalRows])

  const setDraft = useCallback((row, patch) => {
    setDrafts((ds) => {
      const base = ds[row.key] || rowState(row, null)
      return { ...ds, [row.key]: { ...base, ...patch } }
    })
    setRowErrors((e) => { if (!e[row.key]) return e; const n = { ...e }; delete n[row.key]; return n })
  }, [])

  const blink = (key) => { setFlash(key); window.setTimeout(() => setFlash((f) => (f === key ? null : f)), 650) }

  const onFreq = useCallback((row, f) => {
    if (!f && row.schedule && !window.confirm(`Stop planning PPM for ${row.asset.name}? ${row.schedule.has_history ? 'The schedule is deactivated and its history kept.' : 'The schedule is removed.'}`)) return
    setDraft(row, { frequency: f, weeks: [] })
  }, [setDraft])
  const onAssign = useCallback((row, uid) => setDraft(row, { assigned_user_id: uid }), [setDraft])

  const onTick = useCallback((row, n) => {
    const st = draftsRef.current[row.key] || rowState(row, null)
    const a = analyse(row, st, data)
    const p = periodOf(st.frequency, data.weeks[n - 1].start)
    const refuse = (msg) => { blink(`${row.key}:${n}`); notify(msg, 'error') }
    if (a.closed.has(p)) return refuse(`This ${PERIOD_WORD[st.frequency]} is already closed by a recorded job.`)
    if (!a.required.includes(p)) return refuse('That week is before this schedule starts.')
    let weeks
    if (st.weeks.includes(n)) weeks = st.weeks.filter((w) => w !== n)
    else {
      const clash = (a.ticks.get(p) || [])[0]
      if (clash != null) {
        return refuse(`${FREQ_LABEL[st.frequency]}: only one service per ${PERIOD_WORD[st.frequency]} – ${periodLabel(data.fy, st.frequency, p)} already has week ${clash}. Untick it first.`)
      }
      weeks = [...st.weeks, n].sort((x, y) => x - y)
    }
    setDrafts((ds) => ({ ...ds, [row.key]: { ...(ds[row.key] || rowState(row, null)), weeks } }))
    setRowErrors((e) => { if (!e[row.key]) return e; const m = { ...e }; delete m[row.key]; return m })
  }, [data, notify])

  /** Fill every missing period with the same week position as the first ticked week. */
  const onRepeat = useCallback((row) => {
    setDrafts((ds) => {
      const st = ds[row.key] || rowState(row, null)
      const a = analyse(row, st, data)
      const f = st.frequency
      const first = st.weeks[0]
      const fp = periodOf(f, data.weeks[first - 1].start)
      const firstOf = (p) => data.weeks.find((w) => periodOf(f, w.start) === p)?.n
      const offset = first - firstOf(fp)
      const add = []
      a.missing.forEach((p) => {
        const base = firstOf(p)
        if (base == null) return
        let w = base + offset
        while (w > base && (w > data.weeks.length || periodOf(f, data.weeks[w - 1].start) !== p)) w -= 1
        add.push(w)
      })
      return { ...ds, [row.key]: { ...st, weeks: [...new Set([...st.weeks, ...add])].sort((x, y) => x - y) } }
    })
  }, [data])

  useEffect(() => {
    if (!editing) return
    api('/maintenance/ppm-plan', { params: { mall_id: mallId, fy: fy - 1 } }).then(setPrevPlan).catch(() => setPrevPlan(null))
  }, [editing, mallId, fy])
  const prevByAsset = useMemo(() => {
    const out = {}
    for (const r of prevPlan?.rows || []) {
      if (out[r.asset.id]) continue
      if (r.schedule?.planned) out[r.asset.id] = { frequency: r.schedule.frequency, weeks: r.plan_weeks }
      else if (r.schedule?.frequency === 'weekly') out[r.asset.id] = { frequency: 'weekly', weeks: [] }
      else if (r.asset.no_ppm) out[r.asset.id] = { frequency: 'none', weeks: [] }
    }
    return out
  }, [prevPlan])
  const onCopyRow = useCallback((row, prev) => {
    const max = data.weeks.length
    if (row.schedule?.has_history && prev.frequency !== row.schedule.frequency) {
      notify('This equipment has jobs on record with another frequency – change it on the schedule list first', 'error')
      return
    }
    setDraft(row, { frequency: prev.frequency, weeks: [...new Set(prev.weeks.map((w) => Math.min(w, max)))].sort((a, b) => a - b) })
  }, [data, notify, setDraft])

  const copyPrevious = async () => {
    try {
      const prev = await api('/maintenance/ppm-plan', { params: { mall_id: mallId, fy: fy - 1 } })
      const byKey = Object.fromEntries(prev.rows.filter((r) => r.schedule?.planned).map((r) => [r.key, r.plan_weeks]))
      let n = 0
      const next = { ...drafts }
      data.rows.forEach((r) => {
        const weeks = byKey[r.key]
        if (!weeks || !r.schedule || r.schedule.frequency === 'weekly') return
        const max = data.weeks.length
        next[r.key] = { ...rowState(r, drafts[r.key]), weeks: [...new Set(weeks.map((w) => Math.min(w, max)))] }
        n++
      })
      setDrafts(next)
      notify(n ? `Copied the FY ${fy - 1}-${String(fy).slice(-2)} weeks for ${n} schedule(s) – review and save` : 'Last year has no planned weeks to copy', n ? 'success' : 'error')
    } catch (e) {
      notify(e.message, 'error')
    }
  }

  const save = async (reason) => {
    if (data.needs_reason && !reason) { setReasonAsk({ text: '' }); return }
    setReasonAsk(null)
    setBusy(true)
    try {
      const rows = Object.entries(drafts).map(([key, d]) => {
        const r = data.rows.find((x) => x.key === key)
        return { key, asset_id: r.asset.id, schedule_id: r.schedule?.id || null, frequency: d.frequency || null,
                 weeks: d.weeks, assigned_user_id: d.assigned_user_id || null }
      })
      const res = await api('/maintenance/ppm-plan', { method: 'PUT', body: { mall_id: mallId, fy, rows, category_defaults: catDrafts, reason: reason || '' } })
      if (draftKey) draftStore.clear(draftKey)
      dirtyRef.current = 0
      setData(res)
      setDrafts({}); setCatDrafts({}); setRowErrors({}); setEditing(false)
      notify(`PPM plan saved – ${res.saved.created} new, ${res.saved.updated} updated, ${res.saved.removed} removed`)
      bump?.()
    } catch (e) {
      if (e.data?.row_errors) setRowErrors(e.data.row_errors)
      notify(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  const submitPlan = async () => {
    setSubmitting(true)
    try {
      const res = await api('/maintenance/ppm-plan/submit', { method: 'POST', body: { mall_id: mallId, fy } })
      setData(res)
      notify(`PPM plan for FY ${fy}-${String(fy + 1).slice(-2)} submitted`)
      bump?.()
    } catch (e) {
      notify(e.message, 'error')
      if (e.data?.missing) setShowMissing(true)
    } finally {
      setSubmitting(false)
    }
  }

  const cancelEdit = async () => {
    if (dirty && !(await confirmLeave())) return
    if (draftKey) draftStore.clear(draftKey)
    setDrafts({}); setCatDrafts({}); setRowErrors({}); setEditing(false); setSavedDraft(null)
  }

  const openCell = useCallback((row, c) => {
    const s = row.schedule
    setOpen(c.id ? { id: c.id } : {
      key: `s${s.id}-${c.d}`, id: null, schedule_id: s.id, kind: 'ppm', frequency: s.frequency, frequency_label: s.frequency_label,
      title: s.title, description: '', priority: 'normal', asset: row.asset, period_start: c.p, due_date: c.d, alert_date: c.a,
      status: c.s, assigned_user: s.assigned_user_id ? { id: s.assigned_user_id, name: s.assigned_name } : null,
      checklist: s.checklist, vendor: s.vendor, can_complete: c.c, photo_count: 0, photo_ids: [],
    })
  }, [])

  let seen = 0 // running row counter while rendering groups progressively
  const errCount = Object.keys(rowErrors).length
  const weekCols = data?.weeks.length || 53
  const lead = (compact ? 2 : 3) + (editing ? 1 : 0) // columns before the weeks

  return (
    <>
      <div className="filter-bar pp-toolbar">
        <div className="month-nav">
          <button className="icon-btn" onClick={() => changeFy(fy - 1)} aria-label="Previous financial year"><ChevronLeft size={18} /></button>
          <span className="month-title">FY {fy}-{String(fy + 1).slice(-2)}</span>
          <button className="icon-btn" onClick={() => changeFy(fy + 1)} aria-label="Next financial year"><ChevronRight size={18} /></button>
        </div>
        <label className="pp-search"><Search size={15} aria-hidden /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find equipment…" /></label>
        {!editing && data && (
          <div className="seg pp-filter" role="radiogroup" aria-label="Show jobs due">
            {WINDOWS.map(([k, label]) => {
              const off = !isCurrentFy && k !== 'all' && k !== 'year'
              return (
                <button key={k} type="button" role="radio" aria-checked={activeWin === k} className={activeWin === k ? 'active' : ''}
                  disabled={off} title={off ? 'Only for the current financial year' : ''} onClick={() => setWin(k)}>
                  {label}{k !== 'all' && !off && <span className="seg-count">{counts[k] || 0}</span>}
                </button>
              )
            })}
          </div>
        )}
        {!editing && range && counts.overdue > 0 && <span className="pp-overdue-chip">{counts.overdue} overdue</span>}
        {!editing ? (
          <div className="heat-legend">
            <span><i className="pp-box pp-done" /> Done</span>
            <span><i className="pp-box pp-overdue" /> Overdue / due</span>
            <span><i className="pp-box pp-upcoming" /> Scheduled</span>
            <span><i className="pp-box pp-cancelled" /> Skipped</span>
          </div>
        ) : (
          <div className="heat-legend">
            <span><i className="pp-tick is-on pp-legend" /> Planned week</span>
            <span><i className="pp-legend pp-missing-key" /> Period still needs a week</span>
            <span><i className="pp-legend pp-off-key" /> Not available</span>
          </div>
        )}
        <div className="toolbar-right pp-actions">
          {!editing && <button className="btn btn-sm" onClick={() => { setShown(Infinity); window.setTimeout(() => window.print(), 80) }}><Printer size={15} /> Print</button>}
          {data && !editing && (
            <PlanSheetFile mallId={mallId} fy={fy} canUpload={!!data.sheet_upload} uploadNote={has('maintenance.schedules') ? data.sheet_upload_note : ''} busyEditing={dirty > 0}
              onSaved={(res) => { setData(res); setDrafts({}); setCatDrafts({}); setRowErrors({}); bump?.() }} />
          )}
          {manage && !editing && (
            <button className="btn btn-sm btn-primary" onClick={() => setEditing(true)}>
              <Pencil size={15} /> {data?.window.state === 'locked' ? 'Change plan (after lock)' : `Plan FY ${fy}-${String(fy + 1).slice(-2)}`}
            </button>
          )}
          {editing && data && <PlanSheetFile mallId={mallId} fy={fy} downloadOnly />}
          {editing && (
            <>
              <button className="btn btn-sm" onClick={copyPrevious} title="Use last year's planned weeks as a starting point"><CopyPlus size={15} /> Copy FY {fy - 1}-{String(fy).slice(-2)}</button>
              <button className="btn btn-sm btn-ghost" onClick={cancelEdit}><X size={15} /> Cancel</button>
              <button className="btn btn-sm btn-primary" onClick={() => save()} disabled={busy || !dirty}>
                {busy ? <span className="spinner spinner-light" /> : <Save size={15} />} Save plan{dirty ? ` (${dirty})` : ''}
              </button>
            </>
          )}
        </div>
      </div>

      {savedDraft && !editing && manage && Object.keys(savedDraft.drafts || {}).length + Object.keys(savedDraft.catDrafts || {}).length > 0 && (
        <Alert type="warning">
          <span className="draft-bar">
            <History size={16} aria-hidden />
            <span>You have <strong>unsaved plan changes</strong> for FY {fy}-{String(fy + 1).slice(-2)} ({Object.keys(savedDraft.drafts || {}).length} row(s)) from {fmtDateTime(savedDraft.at)}.</span>
            <button className="btn btn-sm btn-primary" onClick={restoreDraft}>Restore</button>
            <button className="btn btn-sm btn-ghost" onClick={discardDraft}>Discard</button>
          </span>
        </Alert>
      )}
      {editing && (
        <Alert type="info" icon="info">
          <strong>Planning FY {fy}-{String(fy + 1).slice(-2)}.</strong> Pick a frequency for each equipment, then click one box in every period
          (Monthly: one per month · Quarterly: one per quarter · Half-yearly: one per half · Yearly: one in the year · Weekly runs every week).
          A second box in the same period is refused. Amber periods still need a week; the ↻ button next to the count repeats your first week in every missing period.
          The job is dated the week's Monday and turns red if not done by Sunday.
        </Alert>
      )}
      {data && <PlanStatusBar data={data} fy={fy} showMissing={showMissing} setShowMissing={setShowMissing}
        onSubmit={submitPlan} submitting={submitting} editing={editing} dirty={dirty} />}
      {reasonAsk && (
        <Modal title="Reason for changing a locked plan" onClose={() => setReasonAsk(null)}
          footer={<><button className="btn" onClick={() => setReasonAsk(null)}>Cancel</button>
            <button className="btn btn-primary" disabled={reasonAsk.text.trim().length < 5} onClick={() => save(reasonAsk.text.trim())}>Save with this reason</button></>}>
          <p className="muted">The FY {fy}-{String(fy + 1).slice(-2)} plan was locked on {fmtDate(data.window.locks)}. Your change and this reason are recorded in the audit log.</p>
          <Field label="Reason"><textarea rows={3} autoFocus value={reasonAsk.text} onChange={(e) => setReasonAsk({ text: e.target.value })} placeholder="e.g. New chiller installed in Block C" /></Field>
        </Modal>
      )}
      {errCount > 0 && <Alert type="error">{errCount} row(s) need attention – they are highlighted below. Nothing was saved.</Alert>}
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}

      {data && head && (
        <section className={`card pp-card print-sheet ${editing ? 'is-editing' : ''} ${compact ? '' : 'pp-full'}`}>
          {!editing && !data.rows.some((r) => r.schedule) && (
            <div className="pp-empty"><CalendarCog size={22} /> No PPM planned for this project yet.{manage ? ' Click “Plan FY …” to tick the weeks.' : ''}</div>
          )}
          <div className={`pp-scroll ${compact ? '' : 'pp-page'} ${hbar ? 'has-hbar' : ''}`} ref={scrollRef} onScroll={syncFromBox}>
            <table className={`pp-table ${compact ? 'pp-compact' : ''}`} style={{ '--weeks': weekCols }}>
              {compact ? (
                <thead>
                  <tr>
                    <th className="pp-c-eq" rowSpan={2}>Equipment</th>
                    <th className="pp-c-freq" rowSpan={2} title="Frequency: W weekly, M monthly, Q quarterly, H half-yearly, Y yearly">Fq</th>
                    {editing && <th className="pp-assign-h" rowSpan={2}>Assigned to</th>}
                    {head.months.map((m) => <th key={m.key} colSpan={m.span} className={`pp-month ${m.idx % 2 ? 'odd' : ''}`}>{m.label}</th>)}
                  </tr>
                  <tr>
                    {data.weeks.map((w) => (
                      <th key={w.n} data-w={w.n} className={`pp-wn ${w.n === data.current_week ? 'is-now' : ''} ${winWeeks?.has(w.n) ? 'in-window' : ''}`}
                        title={`Week ${w.n}: ${fmtDate(w.start, { day: 'numeric', month: 'short' })} – ${fmtDate(w.end, { day: 'numeric', month: 'short' })}`}>{w.n}</th>
                    ))}
                  </tr>
                </thead>
              ) : (
              <thead>
                <tr className="pp-title-row">
                  <th colSpan={lead + weekCols} className="pp-title">{data.title}<span className="pp-title-unit"> · {mallName}</span></th>
                </tr>
                <tr>
                  <th className="pp-logo" colSpan={2} rowSpan={7}>
                    <div className="pp-logo-inner">
                      <Wordmark height={26} />
                      <span className="pp-logo-unit">{mallName}</span>
                      <span className="pp-logo-sub">PPM calendar · {data.label}</span>
                    </div>
                  </th>
                  <th className="pp-axis">MONTH &amp; YEAR →</th>
                  {editing && <th className="pp-assign-h" rowSpan={9}>ASSIGNED TO</th>}
                  {head.months.map((m) => <th key={m.key} colSpan={m.span} className={`pp-month ${m.idx % 2 ? 'odd' : ''}`}>{m.label}</th>)}
                </tr>
                <tr>
                  <th className="pp-axis">WEEK →</th>
                  {data.weeks.map((w) => <th key={w.n} data-w={w.n} className={`pp-wn ${w.n === data.current_week ? 'is-now' : ''} ${winWeeks?.has(w.n) ? 'in-window' : ''}`}>{w.n}</th>)}
                </tr>
                {DOW.map((d, di) => (
                  <tr key={d} className="pp-dow-row">
                    {di === 5 && <th className="pp-h-sl" rowSpan={2}>SL No</th>}
                    {di === 5 && <th className="pp-h-eq" rowSpan={2}>EQUIPMENT DETAILS</th>}
                    <th className="pp-axis pp-dow">{d}</th>
                    {head.days[di].map((c, i) => (
                      <th key={i} className={`pp-day ${c ? (c.odd ? 'm1' : 'm0') : 'pp-day-none'} ${c?.today ? 'is-today' : ''}`}>{c?.day ?? ''}</th>
                    ))}
                  </tr>
                ))}
              </thead>
              )}
              <tbody>
                {sections.map((sec) => (
                  <Fragment key={sec.key}>
                    {sec.title && (
                      <tr className={`pp-section is-${sec.tone}`}>
                        <td colSpan={lead + weekCols}>
                          <div className="pp-pin">
                            <span className="pp-section-title">{sec.title}</span>
                            <span className="pp-section-count">{sec.count} job{sec.count === 1 ? '' : 's'} · {sec.groups.reduce((n, g) => n + g.rows.length, 0)} equipment</span>
                            {sec.sub && <span className="pp-section-sub">{sec.sub}</span>}
                          </div>
                        </td>
                      </tr>
                    )}
                    {sec.title && !sec.groups.length && (
                      <tr className="pp-section-empty"><td colSpan={lead + weekCols}><div className="pp-pin">{sec.tone === 'overdue' ? 'Nothing overdue.' : 'No PPM jobs in this period.'}</div></td></tr>
                    )}
                {sec.groups.map((g) => {
                  const defId = catDefault(g.id)
                  const from = seen
                  seen += g.rows.length
                  if (from >= shown) return null
                  const rows = g.rows.slice(0, shown - from)
                  return (
                    <Fragment key={`${sec.key}-${g.id}`}>
                      <tr className="pp-cat">
                        <td colSpan={compact ? 1 : 2} className="pp-cat-name">{g.name.toUpperCase()}{compact ? '' : ' SYSTEM'}</td>
                        <td className="pp-cat-freq">{compact ? '' : 'Frequency'}</td>
                        {editing && (
                          <td className="pp-assign pp-cat-assign">
                            <select value={defId || ''} onChange={(e) => setCatDrafts((c) => ({ ...c, [g.id]: e.target.value ? Number(e.target.value) : null }))}
                              aria-label={`Default assignee for ${g.name}`} title="Default person for new rows of this system">
                              <option value="">Default: none</option>
                              {(data.assignees || []).map((u) => <option key={u.id} value={u.id}>Default: {u.name}</option>)}
                            </select>
                          </td>
                        )}
                        <td colSpan={weekCols} className="pp-cat-fill" />
                      </tr>
                      {rows.map(({ row, sl, span }) => (
                        <Row key={`${sec.key}-${row.key}`} row={row} sl={sl} freqSpan={compact ? 1 : span} data={data} editing={editing} compact={compact}
                          focus={sec.key === 'overdue' ? focusOverdue : sec.key === 'due' ? focusDue : null} winWeeks={winWeeks}
                          draft={drafts[row.key]} error={rowErrors[row.key]} flash={flash && flash.startsWith(`${row.key}:`) ? flash : null}
                          onFreq={onFreq} onAssign={onAssign} onTick={onTick} onRepeat={onRepeat} onOpen={openCell}
                          onCopyRow={onCopyRow} prev={editing ? prevByAsset[row.asset.id] : null}
                          catDefaultName={defId ? userName[defId] : ''} assignees={data.assignees || []} />
                      ))}
                    </Fragment>
                  )
                })}
                  </Fragment>
                ))}
                {shown < totalRows && (
                  <tr className="pp-more"><td colSpan={lead + weekCols}><div className="pp-pin"><span className="spinner" /> Loading {totalRows - shown} more equipment…</div></td></tr>
                )}
              </tbody>
            </table>
          </div>
          {hbar > 0 && (
            <div className="pp-hbar no-print" ref={barRef} onScroll={syncFromBar} aria-hidden>
              <div style={{ width: hbar }} />
            </div>
          )}
        </section>
      )}
      {open && <TaskModal task={open} onClose={() => setOpen(null)} onChanged={() => { reload(); bump?.() }} />}
    </>
  )
}
