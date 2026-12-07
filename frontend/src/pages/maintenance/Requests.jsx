import { useState } from 'react'
import { Hammer, Wrench } from 'lucide-react'
import { Empty, ErrorBox, Spinner } from '../../components/ui'
import { useApp } from '../../lib/context'
import { fmtDate } from '../../lib/format'
import { KIND_LABEL } from '../../lib/maintenance'
import { useFetch } from '../../lib/useFetch'
import TaskModal, { StatusBadge } from './TaskModal'

const FILTERS = [['open', 'Open'], ['done', 'Done'], ['cancelled', 'Cancelled'], ['', 'All']]

/** Breakdowns and extra (outside-schedule) servicing. */
export default function Requests({ mallId, onNewJob, version, bump }) {
  const { has } = useApp()
  const [status, setStatus] = useState('open')
  const [open, setOpen] = useState(null)
  const { data, error, loading, reload } = useFetch('/maintenance/requests', { mall_id: mallId, status, v: version })

  return (
    <>
      <div className="filter-bar">
        <div className="seg seg-lg">{FILTERS.map(([v, l]) => <button key={l} className={status === v ? 'active' : ''} onClick={() => setStatus(v)}>{l}</button>)}</div>
        <span className="toolbar-right">
          {has('maintenance.request') && <button className="btn" onClick={() => onNewJob('adhoc')}><Wrench size={15} /> Schedule extra servicing</button>}
          {has('maintenance.request') && <button className="btn btn-primary" onClick={() => onNewJob('breakdown')}><Hammer size={15} /> Report breakdown</button>}
        </span>
      </div>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && !data.length && <Empty title={status === 'open' ? 'No open breakdowns or extra servicing' : 'Nothing here'}>Breakdowns and one-off servicing outside the PPM plan appear here.</Empty>}
      {data?.length > 0 && (
        <div className="card">
          <div className="table-scroll">
            <table className="table">
              <thead><tr><th>Type</th><th>Asset</th><th>Problem / service</th><th>Priority</th><th>Date</th><th>Assigned to</th><th>Status</th><th>Raised by</th></tr></thead>
              <tbody>
                {data.map((t) => (
                  <tr key={t.key} className="clickable" onClick={() => setOpen(t)}>
                    <td><span className={`mt-kind kind-${t.kind}`}>{KIND_LABEL[t.kind]}</span></td>
                    <td className="strong">{t.asset.name}<div className="muted small">{t.asset.category}</div></td>
                    <td>{t.title}{t.description && <div className="muted small clamp">{t.description}</div>}</td>
                    <td>{t.kind === 'breakdown' ? <span className={`prio prio-${t.priority}`}>{t.priority}</span> : <span className="muted">—</span>}</td>
                    <td className="nowrap">{fmtDate(t.due_date)}</td>
                    <td>{t.assigned_user?.name || <span className="muted">Unassigned</span>}</td>
                    <td><StatusBadge status={t.status} />{t.status === 'done' && <div className="muted small">{fmtDate(t.done_date)}</div>}</td>
                    <td className="muted small">{t.created_by}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {open && <TaskModal task={open} onClose={() => setOpen(null)} onChanged={() => { reload(); bump?.() }} />}
    </>
  )
}
