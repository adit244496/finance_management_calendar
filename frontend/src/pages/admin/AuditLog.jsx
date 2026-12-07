import { Fragment, useState } from 'react'
import { ErrorBox, PageHeader, Spinner } from '../../components/ui'
import { apiDownload } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtDateTime } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

const ACTION_STYLE = {
  login_failed: 'pill-warning', login_blocked: 'pill-critical', account_locked: 'pill-critical',
  system_reset: 'pill-critical', data_cleared: 'pill-critical', mall_deleted: 'pill-critical',
  user_deleted: 'pill-critical', role_deleted: 'pill-critical',
  report_created: 'pill-good', report_updated: 'pill-accent',
}
const label = (a) => a.replace(/_/g, ' ')
const rest = ({ date, changes, ...others }) => others

function Details({ details }) {
  if (!details) return <span className="muted">—</span>
  const changes = details.changes
  return (
    <div className="audit-details">
      {details.date && <div><span className="muted">Date:</span> {details.date}</div>}
      {changes && Object.keys(changes).length > 0 && (
        <table className="table table-compact">
          <thead><tr><th>Field</th><th>Before</th><th>After</th></tr></thead>
          <tbody>
            {Object.entries(changes).map(([k, [a, b]]) => (
              <tr key={k}><td>{k}</td><td className="muted">{fmtVal(a)}</td><td>{fmtVal(b)}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      {!changes && Object.keys(rest(details)).length > 0 && <pre>{JSON.stringify(rest(details), null, 2)}</pre>}
    </div>
  )
}
const fmtVal = (v) => (v == null || v === '' ? '—' : Array.isArray(v) ? v.map((x) => (x == null || x === '' ? '–' : x)).join(' | ') : String(v))

export default function AuditLog() {
  const { notify, malls } = useApp()
  const [f, setF] = useState({ q: '', action: '', user: '', mall_id: '', from: '', to: '' })
  const [page, setPage] = useState(1)
  const [open, setOpen] = useState(null)
  const params = { ...f, page, per_page: 50 }
  const { data, error, loading, reload } = useFetch('/admin/audit', params)
  const set = (k) => (e) => { setF((s) => ({ ...s, [k]: e.target.value })); setPage(1) }

  const exportCsv = () => apiDownload('/admin/audit', { ...f, format: 'csv' }, 'audit_log.csv').catch((e) => notify(e.message, 'error'))

  return (
    <>
      <PageHeader eyebrow="Administration" title="Audit log" subtitle="Sign-ins, report submissions and edits, and administrative changes">
        <button className="btn" onClick={reload}>Refresh</button>
        <button className="btn" onClick={exportCsv}>Export CSV</button>
      </PageHeader>
      <div className="card filter-grid">
        <input type="search" placeholder="Search summary / details…" value={f.q} onChange={set('q')} aria-label="Search" />
        <select value={f.action} onChange={set('action')} aria-label="Action">
          <option value="">All actions</option>
          {(data?.actions || []).map((a) => <option key={a} value={a}>{label(a)}</option>)}
        </select>
        <input placeholder="User" value={f.user} onChange={set('user')} aria-label="User" />
        {malls.length > 1 && (
          <select value={f.mall_id} onChange={set('mall_id')} aria-label="Project">
            <option value="">All my projects</option>
            {malls.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        )}
        <input type="date" value={f.from} onChange={set('from')} aria-label="From" />
        <input type="date" value={f.to} onChange={set('to')} aria-label="To" />
      </div>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && (
        <div className="card">
          <div className="table-scroll">
            <table className="table table-compact audit-table">
              <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Project</th><th>Summary</th><th>IP</th><th></th></tr></thead>
              <tbody>
                {data.items.map((i) => (
                  <Fragment key={i.id}>
                    <tr className={open === i.id ? 'row-selected' : ''}>
                      <td className="nowrap">{fmtDateTime(i.ts)}</td>
                      <td>{i.username || <span className="muted">—</span>}</td>
                      <td><span className={`pill ${ACTION_STYLE[i.action] || ''}`}>{label(i.action)}</span></td>
                      <td>{i.mall_name || <span className="muted">—</span>}</td>
                      <td>{i.summary}</td>
                      <td className="muted small">{i.ip}</td>
                      <td className="actions">
                        {i.details && <button className="btn btn-sm btn-ghost" onClick={() => setOpen(open === i.id ? null : i.id)}>{open === i.id ? 'Hide' : 'Details'}</button>}
                      </td>
                    </tr>
                    {open === i.id && <tr className="row-detail"><td colSpan={7}><Details details={i.details} /></td></tr>}
                  </Fragment>
                ))}
                {!data.items.length && <tr><td colSpan={7} className="center muted">No matching entries</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="pager">
            <span className="muted small">{data.total} entr{data.total === 1 ? 'y' : 'ies'} · page {data.page} of {data.pages}</span>
            <span>
              <button className="btn btn-sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹ Newer</button>
              <button className="btn btn-sm" disabled={page >= data.pages} onClick={() => setPage(page + 1)}>Older ›</button>
            </span>
          </div>
        </div>
      )}
    </>
  )
}
