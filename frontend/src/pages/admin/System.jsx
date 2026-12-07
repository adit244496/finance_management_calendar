import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Alert, ErrorBox, Field, Kpi, Modal, PageHeader, Spinner } from '../../components/ui'
import { api, apiDownload, apiForm, tokenStore } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtNum } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

const COUNT_LABELS = {
  malls: 'Projects', users: 'Users', roles: 'Roles', footfall_reports: 'Footfall reports',
  manpower_reports: 'Manpower reports', equipment_reports: 'Equipment reports',
  manpower_posts: 'Manpower posts (master)', equipment_items: 'Equipment items (master)', audit_entries: 'Audit entries',
}

const ACTIONS = {
  clear: {
    title: 'Clear report entries', phrase: 'DELETE', endpoint: '/admin/system/clear-reports', button: 'Delete report entries',
    text: 'Permanently deletes saved Footfall, Manpower and Equipment entries. Projects, masters, project configuration, users and roles are kept.',
  },
  reset: {
    title: 'Full reset', phrase: 'RESET', endpoint: '/admin/system/reset', button: 'Reset everything',
    text: 'Permanently deletes ALL report entries, ALL projects and their configuration, the manpower and equipment masters, and every user except you. Default masters are then re-created. Roles and the audit log are kept.',
  },
}

export default function SystemPage() {
  const { malls, notify, reloadSession } = useApp()
  const nav = useNavigate()
  const { data, error, loading, reload } = useFetch('/admin/system')
  const [action, setAction] = useState(null)
  const [form, setForm] = useState({ confirm: '', password: '', mall_id: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const openAction = (key) => { setAction(key); setForm({ confirm: '', password: '', mall_id: '' }); setErr('') }

  const run = async (e) => {
    e.preventDefault()
    const a = ACTIONS[action]
    setBusy(true)
    setErr('')
    try {
      const body = { confirm: form.confirm, password: form.password }
      if (action === 'clear' && form.mall_id) body.mall_id = Number(form.mall_id)
      const r = await api(a.endpoint, { method: 'POST', body })
      notify(r.message)
      setAction(null)
      reload()
      await reloadSession()
      if (action === 'reset') nav('/admin/malls')
    } catch (ex) {
      setErr(ex.message)
    } finally {
      setBusy(false)
    }
  }

  const a = action && ACTIONS[action]
  return (
    <>
      <PageHeader eyebrow="Administration" title="System & data" subtitle="Environment, data volumes and administrative data operations" />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && (
        <>
          {!data.secure_secret && (
            <Alert type="warning">The server is using the default SECRET_KEY. Set a long random <code>SECRET_KEY</code> and <code>APP_ENV=production</code> before going live.</Alert>
          )}
          <div className="kpi-row">
            <Kpi label="Version" value={data.version} />
            <Kpi label="Environment" value={data.env} />
            <Kpi label="Database" value={data.database} />
            <Kpi label="Session length" value={`${data.session_hours} h`} hint="Then users sign in again" />
            <Kpi label="Lockout after" value={`${data.lockout.max_failed} attempts`} />
            <Kpi label="Lockout period" value={`${data.lockout.minutes} min`} />
          </div>
          <section className="card">
            <h3>Records</h3>
            <div className="count-grid">
              {Object.entries(data.counts).map(([k, v]) => (
                <div key={k} className="count-item"><span className="muted small">{COUNT_LABELS[k] || k}</span><strong>{fmtNum(v)}</strong></div>
              ))}
            </div>
          </section>

          <BackupSection notify={notify} reloadSession={reloadSession} onRestored={reload} />

          <section className="card danger-zone">
            <h3>Danger zone</h3>
            <p className="muted small">These actions cannot be undone. Take a backup first: <strong>Download full backup</strong> above (or copy <code>backend/instance/facility.db</code>, or back up your database server). Every action is recorded in the audit log.</p>
            {Object.entries(ACTIONS).map(([key, x]) => (
              <div key={key} className="danger-row">
                <div><strong>{x.title}</strong><div className="muted small">{x.text}</div></div>
                <button className="btn btn-danger" onClick={() => openAction(key)}>{x.title}…</button>
              </div>
            ))}
          </section>
        </>
      )}

      {a && (
        <Modal title={a.title} onClose={() => !busy && setAction(null)}
          footer={<><button className="btn" onClick={() => setAction(null)} disabled={busy}>Cancel</button>
            <button className="btn btn-danger" form="danger-form" disabled={busy || form.confirm.trim().toUpperCase() !== a.phrase || !form.password}>{busy ? 'Working…' : a.button}</button></>}>
          <form id="danger-form" className="form-stack" onSubmit={run}>
            <Alert type="error">{a.text}</Alert>
            {action === 'clear' && (malls.length === 1 ? (
              <Field label="Scope"><div className="rn-unit-fixed">{malls[0].name} only</div></Field>
            ) : (
              <Field label="Scope" hint="“All projects” needs access to every project">
                <select value={form.mall_id} onChange={(e) => setForm({ ...form, mall_id: e.target.value })}>
                  <option value="">All projects</option>
                  {malls.map((m) => <option key={m.id} value={m.id}>{m.name} only</option>)}
                </select>
              </Field>
            ))}
            <Field label={`Type ${a.phrase} to confirm`}>
              <input value={form.confirm} onChange={(e) => setForm({ ...form, confirm: e.target.value })} autoComplete="off" />
            </Field>
            <Field label="Your password">
              <input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="current-password" />
            </Field>
            {err && <Alert type="error">{err}</Alert>}
          </form>
        </Modal>
      )}
    </>
  )
}

const fmtSize = (b) => (b >= 1 << 30 ? `${(b / (1 << 30)).toFixed(1)} GB` : b >= 1 << 20 ? `${(b / (1 << 20)).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`)
const stamp = () => { const d = new Date(); const p = (n) => String(n).padStart(2, '0'); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}` }

/** Full backup (every table as a sheet of one Excel workbook + the uploaded files, in a ZIP) and restore. */
function BackupSection({ notify, reloadSession, onRestored }) {
  const copies = useFetch('/admin/system/backups')
  const [downloading, setDownloading] = useState(false)
  const [open, setOpen] = useState(false)

  const download = async () => {
    setDownloading(true)
    try {
      await apiDownload('/admin/system/backup', null, `facility-backup-${stamp()}.zip`)
      notify('Full backup downloaded – keep it somewhere safe')
    } catch (ex) {
      notify(ex.message, 'error')
    } finally {
      setDownloading(false)
    }
  }

  return (
    <section className="card">
      <h3>Backup &amp; restore</h3>
      <p className="muted small">
        <strong>Download full backup</strong> saves everything in the app – every project, master, user (with password hashes), report entry,
        PPM, compliance record, setting and the audit log – as one Excel workbook (a sheet per table) together with the uploaded documents
        and photos, in a .zip. <strong>Restore from backup</strong> checks such a file and then <strong>replaces all current data</strong> with it.
        Keep backups safe: they hold all company data.
      </p>
      <div className="danger-row">
        <div><strong>Download full backup</strong><div className="muted small">A .zip with the workbook and a files/ folder. Large photo collections make it bigger.</div></div>
        <button className="btn btn-primary" onClick={download} disabled={downloading}>{downloading ? 'Preparing…' : 'Download full backup'}</button>
      </div>
      <div className="danger-row">
        <div><strong>Restore from backup</strong><div className="muted small">Upload a backup .zip (or its .xlsx – then the current documents and photos are kept). The file is checked first; a safety copy of the current data is saved automatically before anything is replaced.</div></div>
        <button className="btn btn-danger" onClick={() => setOpen(true)}>Restore from backup…</button>
      </div>
      {copies.data?.length > 0 && (
        <>
          <h4 className="small" style={{ margin: '12px 0 6px' }}>Safety copies made before a restore</h4>
          <div className="table-scroll">
            <table className="table">
              <thead><tr><th>Taken</th><th>Size</th><th /></tr></thead>
              <tbody>
                {copies.data.map((x) => (
                  <tr key={x.name}>
                    <td>{x.created}</td><td>{fmtSize(x.size)}</td>
                    <td style={{ textAlign: 'right' }}>
                      <button className="btn btn-sm" onClick={() => apiDownload(`/admin/system/backups/${x.name}`, null, x.name).catch((ex) => notify(ex.message, 'error'))}>Download</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {open && <RestoreModal onClose={() => setOpen(false)}
        onDone={async (r) => {
          setOpen(false)
          notify(r.message)
          if (!r.signed_in) { tokenStore.clear(); window.location.assign('/login'); return }
          copies.reload(); onRestored(); await reloadSession()
        }} />}
    </section>
  )
}

function RestoreModal({ onClose, onDone }) {
  const [file, setFile] = useState(null)
  const [check, setCheck] = useState(null)
  const [form, setForm] = useState({ confirm: '', password: '' })
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [showAll, setShowAll] = useState(false)

  const send = (mode) => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('mode', mode)
    if (mode === 'restore') { fd.append('confirm', form.confirm); fd.append('password', form.password) }
    return apiForm('/admin/system/restore', fd)
  }
  const runCheck = async () => {
    setBusy('check'); setErr(''); setCheck(null)
    try { setCheck(await send('check')) } catch (ex) { setErr(ex.message) } finally { setBusy('') }
  }
  const runRestore = async (e) => {
    e.preventDefault()
    setBusy('restore'); setErr('')
    try { await onDone(await send('restore')) } catch (ex) { setErr(ex.message); setBusy('') }
  }
  const rows = check ? check.tables.filter((t) => showAll || t.rows || t.current) : []
  const ready = check?.ok && form.confirm.trim().toUpperCase() === 'RESTORE' && form.password

  return (
    <Modal wide title="Restore from backup" onClose={() => !busy && onClose()}
      footer={<><button className="btn" onClick={onClose} disabled={!!busy}>Cancel</button>
        {check?.ok
          ? <button className="btn btn-danger" form="restore-form" disabled={!!busy || !ready}>{busy === 'restore' ? 'Restoring… do not close' : 'Replace all data'}</button>
          : <button className="btn btn-primary" onClick={runCheck} disabled={!file || !!busy}>{busy === 'check' ? 'Checking…' : 'Check file'}</button>}</>}>
      <div className="form-stack">
        <Field label="Backup file" hint="The .zip from Download full backup (or the .xlsx inside it)">
          <input type="file" accept=".zip,.xlsx" disabled={!!busy}
            onChange={(e) => { setFile(e.target.files[0] || null); setCheck(null); setErr('') }} />
        </Field>
        {check && (
          <>
            <div className="count-grid">
              {['Created', 'Created by', 'App', 'Database'].filter((k) => check.about[k]).map((k) => (
                <div key={k} className="count-item"><span className="muted small">{k}</span><strong>{String(check.about[k])}</strong></div>
              ))}
              <div className="count-item"><span className="muted small">Rows</span><strong>{fmtNum(check.total_rows)}</strong></div>
              <div className="count-item"><span className="muted small">Documents &amp; photos</span><strong>{check.files == null ? 'not included' : fmtNum(check.files)}</strong></div>
            </div>
            {check.errors.length > 0 && (
              <Alert type="error">
                <div>
                  <strong>This file cannot be restored – nothing will be changed.</strong>
                  <ul className="small">{check.errors.map((x, i) => <li key={i}>{x}</li>)}</ul>
                  {check.more_errors > 0 && <div className="small">…and {check.more_errors} more</div>}
                </div>
              </Alert>
            )}
            {check.warnings.length > 0 && <Alert type="warning"><ul className="small">{check.warnings.map((x, i) => <li key={i}>{x}</li>)}</ul></Alert>}
            <div className="table-scroll" style={{ maxHeight: 260 }}>
              <table className="table">
                <thead><tr><th>Table</th><th style={{ textAlign: 'right' }}>In the backup</th><th style={{ textAlign: 'right' }}>In the app now</th></tr></thead>
                <tbody>{rows.map((t) => (
                  <tr key={t.table}><td>{t.table}</td><td style={{ textAlign: 'right' }}>{fmtNum(t.rows)}</td><td style={{ textAlign: 'right' }}>{fmtNum(t.current)}</td></tr>
                ))}</tbody>
              </table>
            </div>
            <label className="check small"><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Show empty tables too</label>
            {check.ok && (
              <form id="restore-form" className="form-stack" onSubmit={runRestore}>
                <Alert type="error">
                  <div>
                    Every table in the app will be <strong>emptied and refilled</strong> from this backup{check.files != null && ', and the documents and photos replaced by the ones in the file'}.
                    Anything added after {check.about.Created || 'the backup was taken'} is lost (a safety copy of the current data is saved first).
                    Users sign in with the passwords they had at the time of the backup.
                  </div>
                </Alert>
                <Field label="Type RESTORE to confirm">
                  <input value={form.confirm} onChange={(e) => setForm({ ...form, confirm: e.target.value })} autoComplete="off" disabled={!!busy} />
                </Field>
                <Field label="Your password">
                  <input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="current-password" disabled={!!busy} />
                </Field>
              </form>
            )}
          </>
        )}
        {err && <Alert type="error">{err}</Alert>}
      </div>
    </Modal>
  )
}
