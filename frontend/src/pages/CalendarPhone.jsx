import { CheckCircle2, ChevronLeft, ChevronRight, Wrench } from 'lucide-react'
import { FORM_ICON } from '../lib/formIcons'
import { FORM_META, fmtDate, fmtLongDate, toISO } from '../lib/format'

/**
 * Calendar on phones, one month at a time: Month (a grid with status dots) or List (a card per day).
 * Like a calendar app, the first and last weeks are filled with the neighbouring months' days, faded;
 * tapping one switches to that month. Loaded only on phones (CalendarPage lazy-loads this file).
 */
const WEEKDAYS = ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su']

export const stateText = (ok, half, future) => (ok ? (half ? 'Half filled' : 'Submitted') : future ? 'Upcoming' : 'Pending')
export const stateCls = (ok, half, future) => (ok ? (half ? 'is-half' : 'is-done') : future ? 'is-future' : 'is-pending')
const parts = (ym) => ym.split('-').map(Number)
export const addMonths = (ym, n) => { const [y, m] = parts(ym); return toISO(new Date(y, m - 1 + n, 1)).slice(0, 7) }
export const monthTitle = (ym) => { const [y, m] = parts(ym); return new Date(y, m - 1, 1).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' }) }
const daysOf = (ym) => {
  const [y, m] = parts(ym)
  return Array.from({ length: new Date(y, m, 0).getDate() }, (_, i) => `${ym}-${String(i + 1).padStart(2, '0')}`)
}

/** Everything the calendar shows about one day of the month on screen. */
function dayInfo(data, iso, today) {
  const forms = data?.forms || []
  const status = data?.days?.[iso] || {}
  const half = data?.partial?.[iso] || {}
  const future = iso > today
  const done = forms.filter((f) => status[f]).length
  const full = forms.filter((f) => status[f] && !half[f]).length
  const state = !data || future ? '' : full === forms.length && forms.length ? 'is-complete' : done ? 'is-partial' : 'is-missing'
  return { iso, status, half, future, done, full, state, isToday: iso === today, maint: data?.maintenance?.[iso], forms }
}

/** Phone Month view. `grid` = the month's weeks: {iso, other} with other = true for the neighbouring months' days. */
export function PhoneMonths({ ym, grid, data, today, onDay, onMonth, loading }) {
  const forms = data?.forms || []
  const hasMaint = !!data?.maintenance
  return (
    <section className={`card calendar-card cc-card ${loading ? 'is-loading' : ''}`}>
      <div className="cc-monthbar">
        <button type="button" className="icon-btn" onClick={() => onMonth(addMonths(ym, -1))} aria-label={`Previous month – ${monthTitle(addMonths(ym, -1))}`}><ChevronLeft size={18} /></button>
        <span className="cc-month-h">{monthTitle(ym)}</span>
        <button type="button" className="icon-btn" onClick={() => onMonth(addMonths(ym, 1))} aria-label={`Next month – ${monthTitle(addMonths(ym, 1))}`}><ChevronRight size={18} /></button>
      </div>
      <div className="cc-grid">
        {WEEKDAYS.map((w, i) => <div key={w} className={`cc-head ${i > 4 ? 'is-weekend' : ''}`}>{w}</div>)}
        {grid.map(({ iso, other }) => {
          if (other) {
            return (
              <button key={iso} type="button" className="cc-cell is-other" onClick={() => onMonth(iso.slice(0, 7))}
                aria-label={`${fmtLongDate(iso)} – go to ${monthTitle(iso.slice(0, 7))}`}>
                <span className="cc-num">{Number(iso.slice(8))}</span>
              </button>
            )
          }
          const d = dayInfo(data, iso, today)
          return (
            <button key={iso} type="button" className={`cc-cell ${d.state} ${d.future ? 'is-future' : ''} ${d.isToday ? 'is-today' : ''}`}
              onClick={(e) => onDay(iso, e)} aria-haspopup="menu"
              aria-label={`${fmtLongDate(iso)}: ${d.done} of ${forms.length} submitted${d.maint?.pending ? `, ${d.maint.pending} maintenance job(s)` : ''}`}>
              <span className="cc-num">{Number(iso.slice(8))}</span>
              <span className="cc-dots" aria-hidden>
                {forms.map((f) => <i key={f} className={`cc-dot ${stateCls(!!d.status[f], d.half[f], d.future)}`} />)}
                {d.maint?.pending > 0 && <i className={`cc-dot cc-dot-maint ${d.future ? 'is-planned' : 'is-due'}`} />}
              </span>
            </button>
          )
        })}
      </div>
      <div className="cc-legend">
        <span><i className="cc-dot is-done" /> Submitted</span>
        <span><i className="cc-dot is-half" /> Half filled</span>
        <span><i className="cc-dot is-pending" /> Pending</span>
        <span><i className="cc-dot is-future" /> Upcoming</span>
        {hasMaint && <span><i className="cc-dot cc-dot-maint is-due" /> Maintenance due</span>}
        {hasMaint && <span><i className="cc-dot cc-dot-maint is-planned" /> Maintenance planned</span>}
      </div>
      <p className="muted small cc-hint">
        One dot per report ({forms.map((f) => FORM_META[f].short).join(', ')}){hasMaint ? ', then a red square for maintenance jobs' : ''}.
        Tap a day to open its reports and jobs; tap a faded day to go to that month.
      </p>
    </section>
  )
}

/** One day in the phone list: each report with its state (tap to open it) and the maintenance jobs. */
function ListDay({ d, onForm, onJobs }) {
  const { forms } = d
  const allDone = forms.length > 0 && d.full === forms.length
  return (
    <article className={`cl-day ${d.isToday ? 'is-today' : ''} ${d.state}`}>
      <header className="cl-head">
        <span className="cl-date">{fmtDate(d.iso, { weekday: 'short', day: 'numeric', month: 'short' })}</span>
        {d.isToday && <span className="today-tag">Today</span>}
        {forms.length > 0 && <span className="cl-count">{allDone ? 'All submitted' : `${d.done} of ${forms.length} submitted`}</span>}
      </header>
      {allDone ? (
        <div className="cl-alldone">
          <CheckCircle2 size={16} aria-hidden />
          <span className="cl-name">All {forms.length} reports submitted</span>
          <span className="cl-mini">
            {forms.map((f) => {
              const Icon = FORM_ICON[f]
              return <button key={f} type="button" className="chip chip-done" onClick={() => onForm(f, d.iso)} aria-label={`Open ${FORM_META[f].title}`}><Icon size={13} aria-hidden /> {FORM_META[f].short}</button>
            })}
          </span>
        </div>
      ) : (
        forms.map((f) => {
          const ok = !!d.status[f]
          const Icon = FORM_ICON[f]
          return (
            <button key={f} type="button" className="cl-row" onClick={() => onForm(f, d.iso)}>
              <Icon size={16} aria-hidden />
              <span className="cl-name">{FORM_META[f].title}</span>
              <span className={`cl-state ${stateCls(ok, d.half[f], false)}`}>{stateText(ok, d.half[f], false)}</span>
              <ChevronRight size={16} aria-hidden />
            </button>
          )
        })
      )}
      {d.maint?.pending > 0 && (
        <button type="button" className="cl-row cl-maint is-due" onClick={() => onJobs(d.iso)}>
          <Wrench size={16} aria-hidden />
          <span className="cl-name">{d.maint.pending} maintenance job{d.maint.pending === 1 ? '' : 's'} due{d.maint.mine ? ` · ${d.maint.mine} for you` : ''}</span>
          <ChevronRight size={16} aria-hidden />
        </button>
      )}
    </article>
  )
}

/** Phone List view: the chosen month, today (or the month's last day) first, going back to the 1st. */
export function PhoneList({ ym, data, today, onForm, onJobs, onMonth, loading }) {
  const thisYm = today.slice(0, 7)
  const all = daysOf(ym)
  const days = all.filter((iso) => iso <= today).reverse()
  const jobs = all.filter((iso) => iso > today && data?.maintenance?.[iso]?.pending > 0)
  const next = addMonths(ym, 1)
  const prev = addMonths(ym, -1)
  return (
    <section className={`cal-list ${loading ? 'is-loading' : ''}`}>
      {ym < thisYm && (
        <button type="button" className="cl-month-nav" onClick={() => onMonth(next)}>Next month: {monthTitle(next)} <ChevronRight size={16} aria-hidden /></button>
      )}
      <h3 className="cl-month-h">{monthTitle(ym)}</h3>
      {data && jobs.length > 0 && (
        <article className="cl-day cl-coming">
          <header className="cl-head"><span className="cl-date">Coming up</span></header>
          {jobs.map((iso) => {
            const mt = data.maintenance[iso]
            return (
              <button key={iso} type="button" className="cl-row cl-maint is-planned" onClick={() => onJobs(iso)}>
                <Wrench size={16} aria-hidden />
                <span className="cl-name">{fmtDate(iso, { weekday: 'short', day: 'numeric', month: 'short' })} · {mt.pending} maintenance job{mt.pending === 1 ? '' : 's'}{mt.mine ? ` · ${mt.mine} for you` : ''}</span>
                <ChevronRight size={16} aria-hidden />
              </button>
            )
          })}
        </article>
      )}
      {data && days.map((iso) => <ListDay key={iso} d={dayInfo(data, iso, today)} onForm={onForm} onJobs={onJobs} />)}
      {data && !days.length && !jobs.length && <div className="cl-day muted">These days have not come yet.</div>}
      <button type="button" className="cl-month-nav" onClick={() => onMonth(prev)}><ChevronLeft size={16} aria-hidden /> Previous month: {monthTitle(prev)}</button>
    </section>
  )
}
