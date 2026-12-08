import { useState } from 'react'
import { Camera, ChevronLeft, ChevronRight, ClipboardPen, FileSpreadsheet, Printer } from 'lucide-react'
import { Wordmark } from '../../components/Brand'
import { ErrorBox, Kpi, Spinner } from '../../components/ui'
import { apiDownload } from '../../lib/api'
import { fmtDate, todayISO } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'
import TaskModal, { AuthImage, StatusBadge } from './TaskModal'

const DAY = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const dayLabel = (s) => { const [y, m, d] = s.split('-').map(Number); return `${d} (${DAY[new Date(y, m - 1, d).getDay()]})` }

const SHOW = { done: (t) => t.status === 'done', open: (t) => t.status !== 'done' && t.status !== 'cancelled', overdue: (t) => t.status === 'overdue' }
const SHOW_LABEL = { done: 'done jobs', open: 'open jobs', overdue: 'overdue jobs' }

function WeekBlock({ title, week, onOpen, show }) {
  const items = show ? week.items.filter(SHOW[show]) : week.items
  return (
    <section className="ms-block">
      <div className="ms-block-title">{title}</div>
      <div className="ms-block-week">
        {week.label}<span className="ms-block-range">{fmtDate(week.start, { day: 'numeric', month: 'short' })} – {fmtDate(week.end, { day: 'numeric', month: 'short' })}</span>
      </div>
      <table className="ms-table">
        <thead>
          <tr><th className="ms-sno">S.no</th><th className="ms-date">Date (day)</th><th>Equipment Details</th><th className="ms-status">Status</th><th className="ms-pic">Picture</th></tr>
        </thead>
        <tbody>
          {items.length === 0 && <tr><td colSpan={5} className="ms-none">{show && week.items.length ? `No ${SHOW_LABEL[show]} this week` : 'No PPM this week'}</td></tr>}
          {items.map((t, i) => (
            <tr key={t.key} className={`ms-row st-${t.status}`} onClick={() => onOpen(t)} tabIndex={0}
              onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), onOpen(t))}>
              <td className="ms-sno">{i + 1}</td>
              <td className="ms-date nowrap">{dayLabel(t.alert_date)}</td>
              <td className="ms-eq">
                <span className="strong">{t.asset.name}</span>
                <span className="muted small">{t.frequency_label}{t.assigned_user ? ` · ${t.assigned_user.name}` : ''}</span>
              </td>
              <td className="ms-status">
                <StatusBadge status={t.status} />
                {t.status === 'done' && t.done_date && <span className="muted small nowrap">{fmtDate(t.done_date, { day: 'numeric', month: 'short' })}</span>}
                {t.status !== 'done' && t.status !== 'cancelled' && t.can_complete && (
                  <button type="button" className="ms-fill" onClick={(e) => { e.stopPropagation(); onOpen(t) }}><ClipboardPen size={13} /> Fill form</button>
                )}
              </td>
              <td className="ms-pic">
                {t.photo_ids?.length
                  ? <span className="ms-thumbs">{t.photo_ids.slice(0, 2).map((p) => <AuthImage key={p} photoId={p} alt={`${t.asset.name} PPM`} />)}{t.photo_ids.length > 2 && <span className="ms-more">+{t.photo_ids.length - 2}</span>}</span>
                  : <span className="ms-nopic" title="No photo"><Camera size={14} /></span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

/** Monthly PPM sheet: the month's jobs in week blocks, like the "April 2026" PPM form. */
export default function MonthSheet({ mallId, mallName, version, bump }) {
  const t = todayISO()
  const [ym, setYm] = useState({ y: Number(t.slice(0, 4)), m: Number(t.slice(5, 7)) })
  const [v, setV] = useState(0)
  const { data, error, loading, reload } = useFetch('/maintenance/month-sheet', { mall_id: mallId, year: ym.y, month: ym.m, v: `${version}-${v}` })
  const [open, setOpen] = useState(null)
  // the KPI cards filter the sheet (done / open / overdue); ?show= comes from the dashboard's cards
  const [show, setShow] = useState(() => (SHOW[new URLSearchParams(window.location.search).get('show')] ? new URLSearchParams(window.location.search).get('show') : ''))
  const toggle = (k) => setShow((cur) => (cur === k ? '' : k))
  const shift = (k) => setYm(({ y, m }) => { const i = y * 12 + (m - 1) + k; return { y: Math.floor(i / 12), m: (i % 12) + 1 } })
  const monthName = new Date(ym.y, ym.m - 1, 1).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })
  const pct = data?.total ? Math.round((data.done / data.total) * 100) : null
  const [xl, setXl] = useState('')
  const excel = async () => {
    setXl('busy')
    try {
      await apiDownload('/maintenance/month-sheet.xlsx', { mall_id: mallId, year: ym.y, month: ym.m },
        `PPM_${data?.mall?.code || mallId}_${ym.y}-${String(ym.m).padStart(2, '0')}.xlsx`)
      setXl('')
    } catch (e) {
      setXl(e.message)
    }
  }

  return (
    <>
      <div className="filter-bar">
        <div className="month-nav">
          <button className="icon-btn" onClick={() => shift(-1)} aria-label="Previous month"><ChevronLeft size={18} /></button>
          <span className="month-title">{monthName}</span>
          <button className="icon-btn" onClick={() => shift(1)} aria-label="Next month"><ChevronRight size={18} /></button>
        </div>
        <span className="muted small">Click a row to open its PPM form. A job turns green once the form is filled; photos are optional.</span>
        <span className="toolbar-right">
          <button className="btn btn-sm" onClick={excel} disabled={!data || xl === 'busy'} title="The month's jobs in week blocks; each photo in its own cell (Photo 1, Photo 2 …)">
            <FileSpreadsheet size={15} /> {xl === 'busy' ? 'Preparing…' : 'Excel'}
          </button>
          <button className="btn btn-sm" onClick={() => window.print()}><Printer size={15} /> Print</button>
        </span>
      </div>
      {xl && xl !== 'busy' && <ErrorBox error={{ message: xl }} />}
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && (
        <>
          <div className="kpi-row no-print">
            <Kpi label="PPM jobs this month" value={data.total} onClick={() => setShow('')} active={!show} />
            <Kpi label="Done" value={data.done} status={data.total && data.done === data.total ? 'good' : null} onClick={() => toggle('done')} active={show === 'done'} />
            <Kpi label="Complete" value={pct != null ? `${pct}%` : '—'} onClick={() => toggle('done')} active={show === 'done'} />
            <Kpi label="Open" value={data.total - data.done} onClick={() => toggle('open')} active={show === 'open'} />
            <Kpi label="Overdue" value={data.overdue} status={data.overdue ? 'critical' : 'good'} onClick={() => toggle('overdue')} active={show === 'overdue'} />
          </div>
          {show && (
            <div className="kpi-filter-note no-print">Showing only {SHOW_LABEL[show]}.
              <button type="button" className="btn btn-sm btn-ghost" onClick={() => setShow('')}>Show all</button></div>
          )}
          <section className="card ms-card print-sheet">
            <div className="ms-head">
              <Wordmark height={22} />
              <div className="ms-head-title">{data.title}</div>
              <div className="ms-head-unit">{mallName}</div>
            </div>
            <div className="ms-grid">
              {data.weeks.map((w) => <WeekBlock key={w.start} title={data.title} week={w} onOpen={setOpen} show={show} />)}
            </div>
          </section>
        </>
      )}
      {open && <TaskModal task={open} onClose={() => setOpen(null)} onChanged={() => { setV((x) => x + 1); bump?.() }} />}
    </>
  )
}
