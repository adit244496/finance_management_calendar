import { fmtDate } from '../../lib/format'
import { KIND_LABEL } from '../../lib/maintenance'
import { StatusBadge } from './TaskModal'

/** One maintenance job in a list (day jobs, overdue jobs): click to open it and fill its PPM form. */
export default function JobRow({ t, onOpen, showDate, mallCode }) {
  return (
    <button type="button" className={`job-row st-${t.status}`} onClick={() => onOpen(t)}>
      <span className="job-dot" aria-hidden />
      <span className="job-main">
        <span className="job-title">{mallCode && <span className="job-mall">{mallCode}</span>}{t.asset.name}<span className="muted"> · {t.title}</span></span>
        <span className="job-sub">
          {KIND_LABEL[t.kind]}{t.frequency_label ? ` · ${t.frequency_label}` : ''}
          {showDate && ` · due ${fmtDate(t.due_date, { day: 'numeric', month: 'short' })}`}
          {t.assigned_user && ` · ${t.assigned_user.name}`}
        </span>
      </span>
      <StatusBadge status={t.status} />
    </button>
  )
}
