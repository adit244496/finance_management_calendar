import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Navigate, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Check, ChevronDown, ChevronLeft, ChevronRight, CircleAlert, Contrast, Wrench } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Empty, Spinner } from '../components/ui'
import { useApp } from '../lib/context'
import { confirmLeave, useLeaveGuard } from '../lib/leaveGuard'
import { FORMS, FORM_META, addDaysISO, fmtLongDate, fromISO, toISO, todayISO } from '../lib/format'
import { useFetch } from '../lib/useFetch'
import EquipmentSheet from './forms/EquipmentSheet'
import FootfallSheet from './forms/FootfallSheet'
import ManpowerSheet from './forms/ManpowerSheet'

const ISO_RE = /^\d{4}-\d{2}-\d{2}$/
// Daily-entry sheets: each shows the days ticked in the day wheel side by side
const MULTI = { footfall: FootfallSheet, manpower: ManpowerSheet, equipment: EquipmentSheet }
/** Sheets that open on a week (footfall opens on the month's filled dates; its ‹ › still step a week). */
const WEEKLY = { manpower: true, equipment: true }
const MAX_DAYS = 31
/** Monday .. Sunday of the week containing `iso`. */
function weekOf(iso) {
  const d = fromISO(iso)
  const mon = addDaysISO(iso, -((d.getDay() + 6) % 7))
  return Array.from({ length: 7 }, (_, i) => addDaysISO(mon, i))
}
/** 'YYYY-MM' shifted by k months. */
const shiftMonth = (ym, k) => { const [y, m] = ym.split('-').map(Number); return toISO(new Date(y, m - 1 + k, 1)).slice(0, 7) }
/** Every date of a 'YYYY-MM' month. */
function daysOf(ym) {
  const [y, m] = ym.split('-').map(Number)
  const n = new Date(y, m, 0).getDate()
  return Array.from({ length: n }, (_, i) => `${ym}-${String(i + 1).padStart(2, '0')}`)
}
const monthLabel = (ym) => { const [y, m] = ym.split('-').map(Number); return new Date(y, m - 1, 1).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }) }

/**
 * Horizontally scrolling day wheel for one month: mouse wheel / trackpad / swipe scroll it,
 * the edge arrows page through it, left/right keys move between days, and the chosen day (or today) is centred.
 */
function DayWheel({ days, date, today, statusOf, onPick, selected, focus }) {
  const ref = useRef(null)
  const first = useRef(true)
  // focus ({ iso }): a date to keep centred ("This week" / "Today only") until the page clears it
  const [edge, setEdge] = useState({ start: true, end: true })
  const update = useCallback(() => {
    const el = ref.current
    if (!el) return
    const start = el.scrollLeft <= 2
    const end = el.scrollLeft + el.clientWidth >= el.scrollWidth - 2
    setEdge((p) => (p.start === start && p.end === end ? p : { start, end }))
  }, [])
  useEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const onWheel = (e) => {
      if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return // trackpads already scroll sideways
      e.preventDefault()
      el.scrollBy({ left: e.deltaY })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    window.addEventListener('resize', update)
    return () => { el.removeEventListener('wheel', onWheel); window.removeEventListener('resize', update) }
  }, [update])
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const target = (focus && el.querySelector(`[data-iso="${focus.iso}"]`))
      || el.querySelector('.is-current') || el.querySelector('.is-selected') || el.querySelector('.is-today')
    const left = target ? target.offsetLeft - (el.clientWidth - target.offsetWidth) / 2 : 0
    el.scrollTo({ left: Math.max(0, left), behavior: first.current ? 'auto' : 'smooth' })
    first.current = false
    update()
  }, [days, date, selected ? [...selected].join() : '', focus?.n, update]) // eslint-disable-line react-hooks/exhaustive-deps
  const page = (dir) => ref.current?.scrollBy({ left: dir * ref.current.clientWidth * 0.8, behavior: 'smooth' })
  const onKey = (e) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
    const btns = [...ref.current.querySelectorAll('.entry-day')]
    const i = btns.indexOf(document.activeElement)
    const next = btns[i + (e.key === 'ArrowRight' ? 1 : -1)]
    if (next) { e.preventDefault(); next.focus(); next.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' }) }
  }

  return (
    <div className="day-wheel">
      <button type="button" className="icon-btn round dw-arrow" onClick={() => page(-1)} disabled={edge.start} aria-label="Earlier days"><ChevronLeft size={17} /></button>
      <div className={`dw-track${edge.start ? '' : ' fade-start'}${edge.end ? '' : ' fade-end'}`} ref={ref} onScroll={update} onKeyDown={onKey} role="list" aria-label="Days of the month">
        {days.map((iso) => {
          const wd = fromISO(iso)
          const ok = statusOf(iso)
          const future = iso > today
          const multi = !!selected
          const on = multi && selected.has(iso)
          const status = ok === null ? 'is-loading' : ok === 'partial' ? 'is-half' : ok ? 'is-done' : future ? 'is-future' : 'is-pending'
          const state = multi ? `${status}${on ? ' is-selected' : ''}` : iso === date ? 'is-current' : status
          const weekend = wd.getDay() === 0 || wd.getDay() === 6
          return (
            <button key={iso} type="button" data-iso={iso} role={multi ? 'checkbox' : 'listitem'} aria-checked={multi ? on : undefined}
              className={`entry-day ${state}${iso === today ? ' is-today' : ''}${weekend ? ' is-weekend' : ''}`}
              aria-current={!multi && iso === date ? 'date' : undefined}
              title={`${fmtLongDate(iso)}: ${ok === 'partial' ? 'half filled' : ok ? 'submitted' : future ? 'upcoming' : ok === null ? 'loading…' : 'pending'}${multi ? (on ? ' · click to untick' : ' · click to tick') : ''}`}
              onClick={() => (multi ? onPick(iso) : iso !== date && onPick(iso))}>
              {on && <span className="ed-tick" aria-hidden><Check size={10} strokeWidth={3} /></span>}
              <span className="ed-wd">
                {/* status shown by a symbol and the bottom bar too, not by the colour alone */}
                {status === 'is-done' ? <Check className="ed-mark" size={10} strokeWidth={3.2} aria-hidden />
                  : status === 'is-half' ? <Contrast className="ed-mark" size={10} strokeWidth={2.6} aria-hidden />
                    : status === 'is-pending' ? <CircleAlert className="ed-mark" size={10} strokeWidth={2.6} aria-hidden /> : null}
                {wd.toLocaleDateString('en-IN', { weekday: 'short' })}
              </span>
              <span className="ed-d">{wd.getDate()}</span>
              {iso === today && <span className="ed-today">Today</span>}
            </button>
          )
        })}
      </div>
      <button type="button" className="icon-btn round dw-arrow" onClick={() => page(1)} disabled={edge.end} aria-label="Later days"><ChevronRight size={17} /></button>
    </div>
  )
}

/**
 * Daily entry: /entry/:form?date=… (from the Daily entry menu and the Calendar). Every form works on
 * the days ticked in the day wheel, side by side.
 */
export default function DayPage() {
  const params = useParams()
  const [sp] = useSearchParams()
  const loc = useLocation()
  const nav = useNavigate()
  const { mallId, setMallId, malls, can, notify } = useApp()
  const today = todayISO()
  const tab = params.form

  // The open date and ticked days live in the page's history entry (so Back, Forward and Refresh keep
  // them) and not in the address bar, which stays a clean /entry/<form>. Links from the Calendar, reports
  // and alerts still arrive as ?date=…&days=…&mall=…: take those over, then tidy the address.
  const st = loc.state || {}
  const date = ISO_RE.test(sp.get('date') || '') ? sp.get('date') : ISO_RE.test(st.date || '') ? st.date : today
  const rawDays = sp.has('days') ? sp.get('days') : (typeof st.days === 'string' ? st.days : null)
  useEffect(() => {
    if (!sp.toString()) return
    const wantMall = Number(sp.get('mall')) || null // alert links: open that mall (if the user has it)
    if (wantMall && wantMall !== mallId && malls.some((m) => m.id === wantMall)) setMallId(wantMall)
    nav(loc.pathname, { replace: true, state: { date, ...(rawDays !== null ? { days: rawDays } : {}) } })
  }, [sp]) // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = useRef(false)

  const valid = ISO_RE.test(date || '')
  const [y, m] = valid ? date.split('-').map(Number) : [0, 0]
  const { data: cal, reload } = useFetch(valid && mallId ? '/calendar' : null, { mall_id: mallId, year: y, month: m })

  // A day wheel shows this form's status for a whole month; the month buttons browse
  // other months without leaving the chosen date (until a day is clicked).
  const dateMonth = valid ? date.slice(0, 7) : null
  const [view, setView] = useState(dateMonth)
  useEffect(() => { if (dateMonth) setView(dateMonth) }, [dateMonth, tab])
  const viewMonth = view || dateMonth
  const monthDays = useMemo(() => (viewMonth ? daysOf(viewMonth) : []), [viewMonth])
  const otherMonth = viewMonth && viewMonth !== dateMonth ? viewMonth : null
  const [oy, om] = otherMonth ? otherMonth.split('-').map(Number) : [0, 0]
  const { data: cal2, reload: reload2 } = useFetch(otherMonth && mallId ? '/calendar' : null, { mall_id: mallId, year: oy, month: om })

  const maint = cal?.maintenance?.[date]

  // Ticked days: ?days=a,b,c, or by default the days the sheet shows - manpower / equipment: the week
  // of the open date; footfall: the month's filled dates plus the open date.
  const multi = !!MULTI[tab]
  const defaultDays = useMemo(() => {
    if (!multi || !valid) return []
    if (WEEKLY[tab]) return weekOf(date)
    if (!cal) return null // wait for the month's status
    const filled = Object.entries(cal.days || {}).filter(([, v]) => v?.footfall).map(([d]) => d)
    return [...new Set([...filled, date])].sort()
  }, [multi, valid, tab, date, cal])
  const picked = useMemo(() => {
    if (!multi) return []
    if (rawDays !== null) return [...new Set(rawDays.split(',').filter((d) => ISO_RE.test(d)))].sort().slice(0, MAX_DAYS)
    return defaultDays
  }, [multi, rawDays, defaultDays])
  const pickedSet = useMemo(() => new Set(picked || []), [picked])

  // Menu clicks, Back, tab close and mall changes all ask first (see LeaveGuard).
  useLeaveGuard(() => dirty.current, () => `unsaved changes on the ${FORM_META[tab]?.short || ''} form`.replace('  ', ' '))

  const [focus, setFocus] = useState(null)
  const go = useCallback(async (to) => {
    if (!(await confirmLeave())) return
    dirty.current = false
    setFocus(null)
    nav(to.path, { state: to.state })
  }, [nav])
  const linkFor = (d) => ({ path: `/entry/${tab}`, state: { date: d } })
  // ‹ › : the date a week earlier / later, with its Monday–Sunday ticked (given explicitly, so footfall
  // does not fall back to "the month's filled dates")
  const goWeek = (k) => { const d = addDaysISO(date, k); go({ path: `/entry/${tab}`, state: { date: d, days: weekOf(d).join(',') } }) }
  const setPicked = useCallback(async (list) => {
    const next = [...new Set(list)].sort()
    if (next.length > MAX_DAYS) { notify(`Choose at most ${MAX_DAYS} days at a time`, 'error'); return false }
    if (!(await confirmLeave())) return false
    dirty.current = false
    nav(`/entry/${tab}`, { replace: true, state: { date, days: next.join(',') } })
    return true
  }, [nav, tab, date, notify])
  // "This week" / "Today only" also bring the wheel to that date (switching month if another month is
  // being browsed) and roll it there, so the ticked days are in view.
  const pickAndShow = async (list, center) => {
    if (!(await setPicked(list))) return
    setView(center.slice(0, 7))
    setFocus((f) => ({ iso: center, n: (f?.n || 0) + 1 }))
  }
  // the middle of the week, kept inside the open date's month (the wheel shows one month)
  const weekCenter = (iso) => { const mid = weekOf(iso)[3]; return mid.slice(0, 7) === iso.slice(0, 7) ? mid : iso }
  const toggleDay = (iso) => { setFocus(null); setPicked(pickedSet.has(iso) ? picked.filter((d) => d !== iso) : [...picked, iso]) }

  const setDirty = useCallback((v) => { dirty.current = v }, [])
  const onSaved = useCallback(() => { reload(); reload2() }, [reload, reload2])

  if (!FORMS.includes(tab) || !can(tab)) return <Navigate to="/" replace />
  if (!valid) return <Empty title="Invalid date" />
  if (!mallId) return <Empty title="No project assigned" />

  const statusOf = (iso) => {
    const src = iso.slice(0, 7) === dateMonth ? cal : cal2
    if (!src) return null // still loading
    return src.partial?.[iso]?.[tab] ? 'partial' : !!src.days?.[iso]?.[tab] // 'partial' = saved but half filled
  }

  return (
    <>
      <div className="entry-head">
          <div className="entry-head-top">
            <div className="entry-title">
              <span>
                <span className="ft-eyebrow">DSR</span>
                <span className="entry-name">{FORM_META[tab].title}</span>
              </span>
            </div>
            <div className="month-switch" role="group" aria-label="Month">
              <button type="button" className="icon-btn" onClick={() => setView(shiftMonth(viewMonth, -1))} aria-label="Previous month"><ChevronLeft size={17} /></button>
              <label className="mw-label" title="Choose a month">
                <span>{monthLabel(viewMonth)}</span>
                <ChevronDown size={14} aria-hidden />
                <input type="month" value={viewMonth} aria-label="Choose month"
                  onChange={(e) => /^\d{4}-\d{2}$/.test(e.target.value) && setView(e.target.value)} />
              </label>
              <button type="button" className="icon-btn" onClick={() => setView(shiftMonth(viewMonth, 1))} aria-label="Next month"><ChevronRight size={17} /></button>
            </div>
            {viewMonth !== dateMonth && (
              <button type="button" className="btn btn-sm mw-back" onClick={() => setView(dateMonth)}>Back to {monthLabel(dateMonth)}</button>
            )}
          </div>
          {multi && picked && (
            <div className="pick-bar" role="group" aria-label="Choose days">
              <span className="pick-count"><strong>{picked.length}</strong> day{picked.length === 1 ? '' : 's'} ticked</span>
              <span className={`day-progress entry-state ${picked.length && picked.every((d) => statusOf(d) === true) ? 'is-done' : ''}`}>
                {picked.filter((d) => statusOf(d)).length} of {picked.length} submitted
                {picked.some((d) => statusOf(d) === 'partial') && ` · ${picked.filter((d) => statusOf(d) === 'partial').length} half filled`}
              </span>
              <span className="pick-step">
                {/* every sheet (footfall too) steps a week at a time and ticks that whole week */}
                <button type="button" className="icon-btn" onClick={() => goWeek(-7)} aria-label="Previous week" title="Previous week"><ChevronLeft size={16} /></button>
                <button type="button" className="btn btn-sm" onClick={() => pickAndShow(weekOf(date), weekCenter(date))}>This week</button>
                <button type="button" className="icon-btn" onClick={() => goWeek(7)} aria-label="Next week" title="Next week"><ChevronRight size={16} /></button>
              </span>
              <button type="button" className="btn btn-sm" onClick={() => { setFocus(null); setPicked(monthDays.filter((d) => d <= today)) }}>Whole {monthLabel(viewMonth).split(' ')[0]}</button>
              <button type="button" className="btn btn-sm" onClick={() => pickAndShow([today], today)}>Today only</button>
              <button type="button" className="btn btn-sm btn-ghost" onClick={() => { setFocus(null); setPicked([]) }} disabled={!picked.length}>Clear</button>
              <span className="muted pick-hint">Click days to tick or untick them · up to {MAX_DAYS}</span>
            </div>
          )}
          <DayWheel days={monthDays} date={date} today={today} statusOf={statusOf} focus={focus}
            selected={multi ? pickedSet : null} onPick={(iso) => (multi ? toggleDay(iso) : go(linkFor(iso)))} />
          <div className="dw-legend" aria-hidden>
            <span className="is-done"><i><Check size={10} strokeWidth={3} /></i> Submitted</span>
            <span className="is-half"><i><Contrast size={10} strokeWidth={2.5} /></i> Half filled</span>
            <span className="is-pending"><i><CircleAlert size={10} strokeWidth={2.5} /></i> Pending</span>
            <span className="is-future"><i /> Upcoming</span>
            {multi && <span className="is-tick"><i><Check size={9} strokeWidth={3} /></i> Ticked</span>}
          </div>
      </div>
      {maint?.pending > 0 && (
        <Link to={`/calendar?m=${date.slice(0, 7)}&jobs=${date}`} className={`maint-banner ${date <= today ? 'is-due' : ''}`}>
          <Wrench size={18} />
          <span><strong>{maint.pending} maintenance job{maint.pending > 1 ? 's' : ''}</strong> {maint.overdue ? `(${maint.overdue} overdue)` : date <= today ? 'due' : 'scheduled'} on this date
            {maint.mine > 0 && <> · {maint.mine} assigned to you</>}</span>
          <span className="maint-cta">Open the jobs →</span>
        </Link>
      )}

      {picked === null ? <Spinner /> : (() => {
        const Sheet = MULTI[tab]
        return <Sheet key={`${mallId}-${tab}`} mallId={mallId} dates={picked} onDirty={setDirty} onSaved={onSaved} />
      })()}
    </>
  )
}
