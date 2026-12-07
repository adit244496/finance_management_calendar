import { Suspense, lazy, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowRight, Building2, CalendarDays, ChevronLeft, ChevronRight, List, Wrench } from 'lucide-react'
import { Empty, ErrorBox, Meter, PageHeader, Spinner } from '../components/ui'
import { useApp } from '../lib/context'
import { FORM_ICON } from '../lib/formIcons'
import { FORM_META, fmtDate, fmtLongDate, toISO, todayISO } from '../lib/format'
import { useFetch } from '../lib/useFetch'
import { pageZoom } from '../lib/fitScreen'
import { usePhone } from '../lib/usePhone'
import DayJobsModal from './maintenance/DayJobsModal'

// loaded only on phones
const PhoneMonths = lazy(() => import('./CalendarPhone').then((m) => ({ default: m.PhoneMonths })))
const PhoneList = lazy(() => import('./CalendarPhone').then((m) => ({ default: m.PhoneList })))

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const entryLink = (form, iso) => `/entry/${form}?date=${iso}`

// Phones get a roomier calendar (CalendarPhone.jsx): a month grid with status dots, or a day-by-day list
// (Month / List switch, remembered on the phone). Tablets and laptops keep the full grid with chips.
// On both, the first and last weeks show the neighbouring months' days faded – clicking one goes to that month.
const VIEW_KEY = 'fm_cal_view'
/** Small menu shown where a day was clicked: its forms (with status) and its maintenance jobs. */
function DayMenu({ menu, forms, status, half, maint, today, onPick, onJobs, onClose }) {
  const ref = useRef(null)
  useEffect(() => {
    const away = (e) => ref.current && !ref.current.contains(e.target) && onClose()
    const esc = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    ref.current?.querySelector('button')?.focus()
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) }
  }, [onClose])
  // keep the menu on screen
  const z = pageZoom()
  const left = Math.min(menu.x, window.innerWidth / z - 270)
  const top = Math.min(menu.y, window.innerHeight / z - 70 - 46 * (forms.length + (maint ? 1 : 0)))
  const future = menu.iso > today
  return (
    <div className="day-menu" ref={ref} role="menu" style={{ left, top }} aria-label={`Open ${menu.iso}`}>
      <div className="day-menu-title">{fmtLongDate(menu.iso)}</div>
      {forms.map((f) => {
        const ok = !!status[f]
        return (
          <button key={f} type="button" role="menuitem" className="day-menu-item" onClick={() => onPick(f)}>
            <span className="dm-label">{FORM_META[f].title}</span>
            <span className={`dm-state ${ok ? (half[f] ? 'is-half' : 'is-done') : future ? '' : 'is-pending'}`}>{ok ? (half[f] ? 'Half filled' : 'Submitted') : future ? 'Upcoming' : 'Pending'}</span>
          </button>
        )
      })}
      {maint && (
        <button type="button" role="menuitem" className="day-menu-item" onClick={onJobs}>
          <span className="dm-label">Maintenance jobs</span>
          <span className={`dm-state ${maint.pending ? 'is-pending' : 'is-done'}`}>{maint.pending ? `${maint.pending} not done` : 'All done'}</span>
        </button>
      )}
    </div>
  )
}

export default function CalendarPage() {
  const { mall, mallId, can } = useApp()
  const nav = useNavigate()
  const [sp, setSp] = useSearchParams()
  const ym = sp.get('m') || todayISO().slice(0, 7)
  const [year, month] = ym.split('-').map(Number)

  const { data, error, loading, reload } = useFetch(mallId ? '/calendar' : null, { mall_id: mallId, year, month })
  const [menu, setMenu] = useState(null) // {iso, x, y, data}
  const jobsDate = sp.get('jobs')         // ?jobs=YYYY-MM-DD opens that day's maintenance jobs
  // keep the month in view as it is (the phone views may show a day from another month)
  const openJobs = (iso) => setSp({ ...(sp.get('m') ? { m: sp.get('m') } : {}), jobs: iso })
  const closeJobs = () => setSp(ym === todayISO().slice(0, 7) ? {} : { m: ym })
  const openMenu = (iso, e, monthData) => {
    const r = e.currentTarget.getBoundingClientRect()
    const z = pageZoom() // fit to screen: the rectangle is on screen, the menu is placed in page px
    setMenu({ iso, x: r.left / z + 8, y: (r.top + Math.min(r.height, 60)) / z, data: monthData })
  }

  const shift = (delta) => setSp({ m: toISO(new Date(year, month - 1 + delta, 1)).slice(0, 7) })
  /** Show another month (a faded day of the next / previous month was clicked, or a month button). */
  const goMonth = (m) => { setMenu(null); setSp(m === todayISO().slice(0, 7) ? {} : { m }) }
  // Phones: switching month must not make the calendar jump (the cards above it change with the month), so the
  // element `pin.sel` is kept where it was on screen – or, with pin.top = 0, brought to the top (List view).
  const pin = useRef(null) // {sel, top}
  const goMonthPinned = (m, sel, top) => {
    const el = document.querySelector(sel)
    pin.current = { sel, top: top ?? (el ? el.getBoundingClientRect().top : 0) }
    goMonth(m)
  }

  const cells = useMemo(() => {
    const first = new Date(year, month - 1, 1)
    const offset = (first.getDay() + 6) % 7
    const days = new Date(year, month, 0).getDate()
    const out = Array.from({ length: offset }, () => null)
    for (let d = 1; d <= days; d++) out.push(toISO(new Date(year, month - 1, d)))
    while (out.length % 7) out.push(null)
    return out
  }, [year, month])
  // the same weeks with the neighbouring months' days in place of the blanks (shown faded)
  const grid = useMemo(() => {
    const lead = cells.findIndex(Boolean)
    const last = cells.length - 1 - [...cells].reverse().findIndex(Boolean)
    return cells.map((iso, i) => (iso ? { iso, other: false }
      : { iso: toISO(new Date(year, month - 1, i < lead ? i - lead + 1 : i - last + new Date(year, month, 0).getDate())), other: true }))
  }, [cells, year, month])

  const today = data?.today || todayISO()
  const forms = data?.forms || []
  const summary = useMemo(() => {
    if (!data) return []
    const elapsed = cells.filter((c) => c && c <= today).length
    return data.forms.map((f) => {
      const done = Object.entries(data.days).filter(([d, s]) => s[f] && d <= today).length
      const half = Object.entries(data.partial || {}).filter(([d, s]) => s[f] && d <= today).length
      return { form: f, done, half, elapsed, pct: elapsed ? (done / elapsed) * 100 : 0 }
    })
  }, [data, cells, today])
  const inMonth = today.slice(0, 7) === ym
  useLayoutEffect(() => {
    if (!pin.current) return
    const el = document.querySelector(pin.current.sel)
    if (el) {
      const diff = el.getBoundingClientRect().top - pin.current.top
      if (Math.abs(diff) > 1) {
        document.documentElement.style.overflowAnchor = 'none' // the browser must not move the page as well
        window.scrollBy({ top: diff, behavior: 'instant' })
        requestAnimationFrame(() => { document.documentElement.style.overflowAnchor = '' })
      }
    }
    if (!loading) pin.current = null // the new month has arrived: done
  }, [ym, data, loading])
  const todayStatus = data?.days[today] || {}
  const halfOf = (iso) => data?.partial?.[iso] || {}
  const phone = usePhone()
  const [phoneView, setPhoneView] = useState(() => (localStorage.getItem(VIEW_KEY) === 'list' ? 'list' : 'month'))
  const pickView = (v) => { setPhoneView(v); localStorage.setItem(VIEW_KEY, v) }
  if (!mallId) return <Empty icon={Building2} title="No project assigned">Ask an administrator to assign you to a project.</Empty>

  const title = new Date(year, month - 1, 1).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })

  return (
    <>
      <PageHeader eyebrow="Daily status calendar" title={mall?.name || 'Calendar'}
        subtitle={[mall?.city, 'Pick a date to fill or review its reports'].filter(Boolean).join(' · ')}>
        <div className="month-nav">
          <button className="icon-btn" onClick={() => shift(-1)} aria-label="Previous month"><ChevronLeft size={18} /></button>
          <span className="month-title">{title}</span>
          <button className="icon-btn" onClick={() => shift(1)} aria-label="Next month"><ChevronRight size={18} /></button>
        </div>
        {!inMonth && <button className="btn" onClick={() => setSp({})}>Today</button>}
      </PageHeader>

      <ErrorBox error={error} onRetry={reload} />

      {summary.length > 0 && (
        <div className="summary-row">
          {summary.map((s) => {
            const missing = s.elapsed - s.done
            return (
              <div key={s.form} className="summary-card">
                <div className="summary-top">
                  <span className="summary-label">{FORM_META[s.form].title}</span>
                </div>
                <div className="summary-value">
                  {Math.round(s.pct)}<small>%</small>
                  <span className="summary-count">{s.done} of {s.elapsed} days</span>
                </div>
                <Meter value={s.pct} tone={s.pct >= 90 ? 'good' : s.pct >= 60 ? '' : 'warning'} />
                <div className={`summary-foot ${missing ? 'text-warning-ink' : 'text-good'}`}>
                  {missing ? `${missing} day${missing > 1 ? 's' : ''} pending` : 'Up to date'}
                  {s.half > 0 && <span className="summary-half"> · {s.half} half filled</span>}
                </div>
              </div>
            )
          })}
          {inMonth && (
            <button className="summary-card today-card" onClick={(e) => openMenu(today, e)}>
              <div className="summary-top">
                <span className="summary-label">Today’s reports</span>
              </div>
              <div className="today-forms">
                {forms.map((f) => {
                  const Icon = FORM_ICON[f]
                  return (
                    <span key={f} className={`today-form ${todayStatus[f] ? (halfOf(today)[f] ? 'is-half' : 'is-done') : ''}`}>
                      <Icon size={14} /> {FORM_META[f].short}
                    </span>
                  )
                })}
              </div>
              <span className="today-cta">Open today <ArrowRight size={15} /></span>
            </button>
          )}
        </div>
      )}

      {phone && (
        <div className="view-switch cal-view-switch" role="tablist" aria-label="Calendar view">
          {[['month', 'Month', CalendarDays], ['list', 'List', List]].map(([v, label, Icon]) => (
            <button key={v} type="button" role="tab" aria-selected={phoneView === v} className={phoneView === v ? 'active' : ''} onClick={() => pickView(v)}>
              <Icon size={16} aria-hidden /> {label}
            </button>
          ))}
        </div>
      )}

      {phone && <Suspense fallback={<Spinner />}>
      {phoneView === 'month' && (
        <PhoneMonths ym={ym} grid={grid} data={data} today={today} onDay={openMenu} onMonth={(m) => goMonthPinned(m, '.cc-card')} loading={loading} />
      )}

      {phoneView === 'list' && (
        <PhoneList ym={ym} data={data} today={today} onForm={(f, iso) => nav(entryLink(f, iso))} onJobs={openJobs} loading={loading}
          onMonth={(m) => goMonthPinned(m, '.cal-view-switch', 8)} />
      )}
      </Suspense>}

      {!phone && (
      <section className={`card calendar-card ${loading ? 'is-loading' : ''}`}>
        <div className="calendar">
          {WEEKDAYS.map((w, i) => <div key={w} className={`cal-head ${i > 4 ? 'is-weekend' : ''}`}>{w}</div>)}
          {cells.map((iso, i) => {
            if (!iso) {
              // a day of the previous / next month, faded; click it to go to that month
              const o = grid[i].iso
              const firstOfRun = !grid[i - 1]?.other || i % 7 === 0
              const monthName = fmtDate(o, { month: 'short' })
              return (
                <button key={o} type="button" className={`cal-cell cal-other ${i % 7 > 4 ? 'is-weekend' : ''}`} onClick={() => goMonth(o.slice(0, 7))}
                  title={`Go to ${fmtDate(o, { month: 'long', year: 'numeric' })}`} aria-label={`${fmtLongDate(o)} – go to ${fmtDate(o, { month: 'long', year: 'numeric' })}`}>
                  <div className="cal-daynum">
                    <span className="dnum">{Number(o.slice(8))}</span>
                    {firstOfRun && <span className="cal-other-m">{monthName}</span>}
                  </div>
                </button>
              )
            }
            const status = data?.days[iso] || {}
            const future = iso > today
            const isToday = iso === today
            const half = halfOf(iso)
            const done = forms.filter((f) => status[f]).length
            const full = forms.filter((f) => status[f] && !half[f]).length
            const weekend = i % 7 > 4
            const state = future ? '' : full === forms.length && forms.length ? 'is-complete' : done ? 'is-partial' : 'is-missing'
            return (
              <div
                key={iso}
                className={`cal-cell ${state} ${future ? 'cal-future' : ''} ${isToday ? 'cal-today' : ''} ${weekend ? 'is-weekend' : ''}`}
                onClick={(e) => openMenu(iso, e)}
                role="button" tabIndex={0} aria-haspopup="menu"
                onKeyDown={(e) => e.key === 'Enter' && openMenu(iso, e)}
                aria-label={`${iso}: ${done} of ${forms.length} submitted – open a form`}
              >
                <div className="cal-daynum">
                  <span className="dnum">{Number(iso.slice(8))}</span>
                  {isToday ? <span className="today-tag">Today</span>
                    : !future && forms.length > 0 && <span className="cal-count">{done}/{forms.length}</span>}
                </div>
                <div className="cal-chips">
                  {forms.map((f) => {
                    const ok = !!status[f]
                    const Icon = FORM_ICON[f]
                    const cls = ok ? (half[f] ? 'chip-half' : 'chip-done') : future ? 'chip-future' : 'chip-pending'
                    return (
                      <button
                        key={f} className={`chip ${cls}`}
                        title={`${FORM_META[f].title}: ${ok ? (half[f] ? 'half filled – some posts / equipment have no figures' : 'submitted') : future ? 'upcoming' : 'pending'}`}
                        onClick={(e) => { e.stopPropagation(); nav(entryLink(f, iso)) }}
                      >
                        <Icon size={13} aria-hidden />
                        <span className="chip-label">{FORM_META[f].short}</span>
                      </button>
                    )
                  })}
                  {data?.maintenance?.[iso]?.pending > 0 && (() => {
                    const mt = data.maintenance[iso]
                    const late = iso <= today
                    return (
                      <button className={`chip chip-maint ${late ? 'is-due' : 'is-planned'}`}
                        title={`${mt.pending} maintenance job(s) not done${mt.mine ? ` – ${mt.mine} for you` : ''}`}
                        onClick={(e) => { e.stopPropagation(); openJobs(iso) }}>
                        <Wrench size={13} aria-hidden />
                        <span className="chip-label">{mt.pending} maintenance</span>
                      </button>
                    )
                  })()}
                </div>
              </div>
            )
          })}
        </div>
        <div className="legend-inline">
          <span className="chip chip-done">Submitted</span>
          <span className="chip chip-half">Half filled</span>
          <span className="chip chip-pending">Pending</span>
          <span className="chip chip-future">Upcoming</span>
          {data?.maintenance && <span className="chip chip-maint is-due"><Wrench size={13} /> Maintenance due (red until the PPM form is filled)</span>}
          <span className="muted small">Click a day for a menu of its forms, a form chip to open that form, or the maintenance chip for its jobs.</span>
        </div>
      </section>
      )}
      {loading && !data && <Spinner />}
      {menu && (() => {
        const md = menu.data || data // the clicked month's data (phone months load their own)
        return (
          <DayMenu menu={menu} forms={md?.forms || []} status={md?.days?.[menu.iso] || {}} half={md?.partial?.[menu.iso] || {}} today={today}
            maint={can('maintenance') ? md?.maintenance?.[menu.iso] || { pending: 0 } : null}
            onPick={(f) => nav(entryLink(f, menu.iso))} onJobs={() => { openJobs(menu.iso); setMenu(null) }} onClose={() => setMenu(null)} />
        )
      })()}
      {jobsDate && /^\d{4}-\d{2}-\d{2}$/.test(jobsDate) && can('maintenance') && (
        <DayJobsModal mallId={mallId} date={jobsDate} onClose={closeJobs} onChanged={reload} />
      )}
    </>
  )
}
