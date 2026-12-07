import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Save, Send } from 'lucide-react'
import { Alert, ErrorBox, Field, Kpi, PageHeader, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtDate, fmtDateTime } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

const CHANNELS = [['both', 'Bell + email'], ['app', 'Bell only'], ['email', 'Email only']]
const day = (iso) => fmtDate(iso, { weekday: 'short', day: 'numeric', month: 'short' })

/**
 * Alert control centre: daily alerts to each mall's entry staff (users assigned to the mall who may enter
 * the form) about days still not filled or only half filled a few days after the date.
 */
export default function EntryAlerts() {
  const { notify } = useApp()
  const { data, error, loading, reload } = useFetch('/admin/entry-alerts')
  const [f, setF] = useState(null)
  const [busy, setBusy] = useState('')
  const [pv, setPv] = useState(null)
  const [pvError, setPvError] = useState(null)

  useEffect(() => { if (data) setF(data.settings) }, [data])
  const loadPreview = () => api('/admin/entry-alerts/preview').then((r) => { setPv(r); setPvError(null) }).catch(setPvError)
  useEffect(() => { loadPreview() }, [])

  if (error) return <ErrorBox error={error} onRetry={reload} />
  if (!data || !f) return <Spinner />
  const set = (k) => (e) => setF({ ...f, [k]: e?.target ? (e.target.type === 'checkbox' ? e.target.checked : e.target.value) : e })
  const toggleForm = (k) => setF({ ...f, forms: f.forms.includes(k) ? f.forms.filter((x) => x !== k) : [...f.forms, k] })
  const changed = JSON.stringify(f) !== JSON.stringify(data.settings)

  const save = async (e) => {
    e?.preventDefault()
    setBusy('save')
    try {
      const r = await api('/admin/entry-alerts', { method: 'PUT', body: f })
      notify(r.message)
      reload()
      loadPreview()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setBusy('')
    }
  }
  const sendNow = async () => {
    if (changed) { notify('Save the settings first', 'error'); return }
    if (!window.confirm('Send today\'s alerts now? Today\'s scheduled run will then be skipped.')) return
    setBusy('send')
    try {
      const r = await api('/admin/entry-alerts/run', { method: 'POST' })
      notify(r.message)
      reload()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setBusy('')
    }
  }

  const s = data.settings
  const emailOff = f.channel !== 'app' && !data.email_configured
  const rows = pv?.rows || []
  return (
    <>
      <PageHeader eyebrow="Administration" title="Alert control centre"
        subtitle="Daily alerts to each project's staff about Daily entry days that are still not filled or only half filled" />

      <div className="kpi-row">
        <Kpi label="Alerts" value={s.enabled ? 'On' : 'Off'} status={s.enabled ? 'good' : 'warning'} />
        <Kpi label="Sent by" value={CHANNELS.find(([k]) => k === s.channel)?.[1]} />
        <Kpi label="Daily at" value={s.send_time} />
        <Kpi label="Due today" value={pv ? rows.length : '…'} hint="Project & form alerts today's run would send" />
        <Kpi label="People alerted" value={pv ? pv.people : '…'} />
        <Kpi label="Last sent" value={s.last_run_at ? fmtDateTime(s.last_run_at) : 'Never'} hint={s.last_result || undefined} />
      </div>
      {s.last_result && <Alert type="info">Last run{s.last_run_at ? ` (${fmtDateTime(s.last_run_at)})` : ''}: {s.last_result}</Alert>}

      {!data.can_change && <Alert type="info">These alerts cover every project, so only a user with access to every project can change or send them. Below you see what is due for your projects.</Alert>}
      <form className="card form-stack ea-form" onSubmit={save}>
        <fieldset className="form-stack" disabled={!data.can_change}>
        <div className="card-head">
          <div><h3>Settings</h3><div className="card-sub">{s.updated_by ? `Last changed by ${s.updated_by} on ${fmtDateTime(s.updated_at)}` : 'Default settings – nothing changed yet'}</div></div>
          <label className="check ea-switch"><input type="checkbox" checked={f.enabled} onChange={set('enabled')} /> <strong>Send alerts every day</strong></label>
        </div>

        <div className="ea-grid">
          <Field label="Send alerts by">
            <div className="seg" role="group" aria-label="Send alerts by">
              {CHANNELS.map(([k, l]) => <button type="button" key={k} className={f.channel === k ? 'active' : ''} onClick={() => set('channel')(k)}>{l}</button>)}
            </div>
          </Field>
          <Field label="Send every day at" hint="Server time, 24-hour">
            <input type="time" value={f.send_time} onChange={set('send_time')} required />
          </Field>
          <Field label="Alert when a day is still not complete after" hint="e.g. 2 → the 12th is alerted from the 14th">
            <span className="ea-inline"><input type="number" min="1" max="14" value={f.grace_days} onChange={set('grace_days')} required /> day(s)</span>
          </Field>
          <Field label="Also copy (CC) on the alert emails" hint="Optional – separate addresses with commas or new lines">
            <textarea rows={2} value={f.cc || ''} onChange={set('cc')} placeholder="facility.head@company.com" />
          </Field>
          <Field label="Look back over">
            <div className="check-stack">
              <label className="check"><input type="radio" name="lookback" checked={f.lookback === 'days'} onChange={() => set('lookback')('days')} />
                the last <input type="number" className="ea-days" min="1" max="90" value={f.lookback_days} onChange={set('lookback_days')} disabled={f.lookback !== 'days'} /> days</label>
              <label className="check"><input type="radio" name="lookback" checked={f.lookback === 'window'} onChange={() => set('lookback')('window')} />
                only days each person can still enter (their role's back-dating window, up to 90 days)</label>
            </div>
          </Field>
        </div>

        <Field label="Forms to watch">
          <div className="check-grid">
            {Object.entries(data.forms).map(([k, l]) => (
              <label key={k} className="check"><input type="checkbox" checked={f.forms.includes(k)} onChange={() => toggleForm(k)} /> {l}</label>
            ))}
          </div>
        </Field>
        <div className="check-stack">
          <label className="check"><input type="checkbox" checked={f.include_partial} onChange={set('include_partial')} /> Also alert half-filled days (saved, but some manpower posts or equipment have no figures)</label>
          <label className="check"><input type="checkbox" checked={f.include_admins} onChange={set('include_admins')} /> Also alert administrators (they would get alerts for every project)</label>
        </div>
        <div className="muted small">
          Who gets an alert: active users assigned to the project whose role can enter / edit that form (e.g. a user with “Enter / edit footfall &amp; parking” for CCHD gets CCHD's footfall alert).
          One alert per project and form lists every missed and half-filled date; it repeats each day until the dates are filled. Clicking it opens Daily entry with those dates ticked.
        </div>
        {emailOff && <Alert type="warning">Email is not set up yet, so only the bell can be used. Set up the mail server in <Link to="/admin/email-reports">Email reports</Link>.</Alert>}
        <div className="ea-actions">
          <button type="button" className="btn" onClick={sendNow} disabled={!!busy || !rows.length} title={rows.length ? 'Send today\'s alerts now' : 'Nothing is due today'}>
            {busy === 'send' ? <span className="spinner" /> : <Send size={15} />} Send today's alerts now
          </button>
          <button className="btn btn-primary" disabled={!!busy || !changed}>
            {busy === 'save' ? <span className="spinner spinner-light" /> : <Save size={15} />} Save settings
          </button>
        </div>
        </fieldset>
      </form>

      <section className="card">
        <div className="card-head">
          <div><h3>Due today</h3><div className="card-sub">What today's run would send with the saved settings{pv ? ` (${fmtDate(pv.today)})` : ''}</div></div>
          <button type="button" className="btn btn-sm" onClick={loadPreview}>Refresh</button>
        </div>
        <ErrorBox error={pvError} onRetry={loadPreview} />
        {!pv && !pvError && <Spinner />}
        {pv && (rows.length === 0 ? <div className="muted">Nothing to alert – every watched day is filled.</div> : (
          <div className="table-scroll">
            <table className="table table-compact ea-table">
              <thead><tr><th>Project</th><th>Form</th><th>Not filled</th><th>Half filled</th><th>Alert goes to</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.mall.id}-${r.form}`}>
                    <td className="nowrap"><strong>{r.mall.code}</strong> <span className="muted">{r.mall.name}</span></td>
                    <td className="nowrap"><Link to={r.link}>{r.form_title}</Link></td>
                    <td>{r.missing.length ? <span className="ea-days-list">{r.missing.map(day).join(', ')}</span> : <span className="muted">—</span>}</td>
                    <td>{r.partial.length ? <span className="ea-days-list ea-half">{r.partial.map(day).join(', ')}</span> : <span className="muted">—</span>}</td>
                    <td>{r.recipients.map((p) => (
                      <span key={p.id} className={`pill ${p.email || f.channel === 'app' ? '' : 'pill-warning'}`} title={p.email || 'No email address – bell only'}>{p.name}</span>
                    ))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
        {loading && <span className="spinner" />}
      </section>
    </>
  )
}
