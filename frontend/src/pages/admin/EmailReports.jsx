import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bell, BellRing, Clock, Download, FileSpreadsheet, Mail, MailCheck, Pencil, Plus, Send, Trash2 } from 'lucide-react'
import { Alert, Empty, ErrorBox, Field, Modal, PageHeader, PasswordInput, Spinner } from '../../components/ui'
import { api, apiDownload } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtDate, fmtLocalDateTime } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

const FREQS = [['daily', 'Daily'], ['weekly', 'Weekly'], ['monthly', 'Monthly'], ['yearly', 'Yearly']]
const SEGMENTS = ['Malls', 'Business Parks', 'Residentials', 'Outsource']
const blank = () => ({
  name: '', frequency: 'daily', send_time: '09:00', weekday: 0, day_of_month: 1, month: 4, report_day: 'previous',
  reports: ['footfall', 'manpower', 'equipment'], all_malls: true, mall_ids: [], recipients: '', cc: '',
  subject: '', attach_excel: true, is_active: true,
})

const SECURITY = [['starttls', 'STARTTLS (port 587)'], ['ssl', 'SSL (port 465)'], ['none', 'None (port 25)']]
const serverForm = (st) => ({
  host: st.host || '', port: st.port || 587, security: st.security || 'starttls', user: st.user || '', password: '',
  from_address: st.from_address || '', from_name: st.from_name || 'Facility DSR', timeout: st.timeout || 30, app_url: st.app_url || '',
})

/** Mail server: kept in the app (Administration → Email reports); the password is stored encrypted and never shown. */
function MailServerCard({ status, reload }) {
  const { notify } = useApp()
  const [to, setTo] = useState('')
  const [busy, setBusy] = useState(false)
  const [edit, setEdit] = useState(null)
  const [err, setErr] = useState('')
  const set = (k) => (e) => setEdit((f) => ({ ...f, [k]: e.target.value }))
  const test = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const r = await api('/admin/email/test', { method: 'POST', body: { to } })
      notify(r.message)
    } catch (err2) {
      notify(err2.message, 'error')
    } finally {
      setBusy(false)
      reload()
    }
  }
  const save = async (e) => {
    e.preventDefault()
    setErr('')
    setBusy(true)
    try {
      const r = await api('/admin/email/server', { method: 'PUT', body: edit })
      notify(r.message)
      setEdit(null)
      reload()
    } catch (ex) {
      setErr(ex.message)
    } finally {
      setBusy(false)
    }
  }
  const importEnv = async () => {
    setBusy(true)
    try {
      const r = await api('/admin/email/server/import-env', { method: 'POST' })
      notify(r.message)
      reload()
    } catch (ex) {
      notify(ex.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="card smtp-card">
      <div className="smtp-head">
        <div>
          <h3 style={{ margin: 0 }}>Mail server</h3>
          <div className="card-sub">
            {status.configured
              ? <>{status.host}:{status.port} · {status.security.toUpperCase()} · sending as <b>{status.from_name} &lt;{status.from}&gt;</b></>
              : 'Not set up yet'}
          </div>
          <div className="muted small">Links in emails open <b>{status.link_base}</b>
            {status.updated_by && <> · last changed by {status.updated_by}{status.updated_at ? `, ${fmtLocalDateTime(status.updated_at)}` : ''}</>}</div>
        </div>
        <span className={`pill ${status.configured ? 'pill-good' : 'pill-critical'}`}>
          {status.configured ? 'Configured' : 'Not configured'}
        </span>
        <span className="muted small smtp-time"><Clock size={13} /> Server time {fmtLocalDateTime(status.server_time)}</span>
        {status.can_change && !edit && (
          <button type="button" className="btn btn-sm" onClick={() => { setErr(''); setEdit(serverForm(status)) }}><Pencil size={14} /> {status.configured ? 'Change' : 'Set up'}</button>
        )}
      </div>
      {!status.configured && !edit && (
        <Alert type="warning"><div>
          No email is sent until the mail server is set up here. {status.can_change ? <>Press <b>Set up</b> and enter the server, user name, password and sender address.</> : 'Ask a user with access to every project to set it up.'}
          {status.env_available && status.can_change && (
            <div className="nr-env">
              <span>The old settings are still in <code>backend/.env</code>:</span>
              <button type="button" className="btn btn-sm" onClick={importEnv} disabled={busy}>Copy them from .env</button>
              <span className="muted small">copied once, password included – .env itself is not used for sending</span>
            </div>
          )}
        </div></Alert>
      )}
      {edit && (
        <form className="form-stack" onSubmit={save} style={{ marginTop: 12 }}>
          <div className="form-grid">
            <Field label="Mail server (SMTP host)" hint="e.g. smtp.office365.com or smtp.gmail.com">
              <input value={edit.host} onChange={set('host')} placeholder="smtp.office365.com" maxLength={255} />
            </Field>
            <Field label="Security and port">
              <span className="ea-inline">
                <select value={edit.security} onChange={(e) => setEdit((f) => ({ ...f, security: e.target.value, port: { starttls: 587, ssl: 465, none: 25 }[e.target.value] }))} aria-label="Security">
                  {SECURITY.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                </select>
                <input type="number" min="1" max="65535" value={edit.port} onChange={set('port')} style={{ width: 90 }} aria-label="Port" />
              </span>
            </Field>
            <Field label="User name" hint="Usually the mailbox address">
              <input value={edit.user} onChange={set('user')} autoComplete="off" maxLength={255} />
            </Field>
            <Field label="Password" hint={status.password_set ? 'Saved – leave blank to keep it' : 'Office 365 / Gmail may need an app password'}>
              <PasswordInput value={edit.password} onChange={set('password')} autoComplete="new-password" placeholder={status.password_set ? '••••••••  (unchanged)' : ''} />
            </Field>
            <Field label="Sender address" hint="Emails come from this address">
              <input type="email" value={edit.from_address} onChange={set('from_address')} placeholder="dsr-reports@company.com" maxLength={255} />
            </Field>
            <Field label="Sender name">
              <input value={edit.from_name} onChange={set('from_name')} maxLength={128} />
            </Field>
            <Field label="App address for links in emails" hint={`Leave blank to use ${status.app_url_default}`}>
              <input value={edit.app_url} onChange={set('app_url')} placeholder={status.app_url_default} maxLength={255} />
            </Field>
            <Field label="Timeout" hint="Seconds to wait for the mail server">
              <input type="number" min="5" max="120" value={edit.timeout} onChange={set('timeout')} style={{ width: 90 }} />
            </Field>
          </div>
          {status.password_set && (
            <label className="check"><input type="checkbox" checked={!!edit.clear_password} onChange={(e) => setEdit((f) => ({ ...f, clear_password: e.target.checked }))} /> Remove the saved password (server without login)</label>
          )}
          {err && <Alert type="error">{err}</Alert>}
          <div className="nr-actions">
            <button type="button" className="btn" onClick={() => setEdit(null)}>Cancel</button>
            <button className="btn btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Save mail server'}</button>
          </div>
        </form>
      )}
      {!edit && (
        <form className="inline-form" onSubmit={test}>
          <input type="email" placeholder="Send a test email to…" value={to} onChange={(e) => setTo(e.target.value)} required />
          <button className="btn" disabled={busy || !to}><MailCheck size={15} /> {busy ? 'Sending…' : 'Send test email'}</button>
        </form>
      )}
    </section>
  )
}

const CHANNEL_LABEL = { both: 'Bell + email', email: 'Email only', app: 'Bell only' }

/** One automatic notification: on / off, bell / email / both, when, extra CC. */
function RuleCard({ rule, weekdays, canChange, mailReady, onSaved }) {
  const { notify } = useApp()
  const [f, setF] = useState(rule)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const dirty = ['enabled', 'channel', 'send_time', 'weekday', 'cc'].some((k) => (f[k] ?? '') !== (rule[k] ?? ''))
  const set = (k, v) => setF((s) => ({ ...s, [k]: v }))
  const save = async () => {
    setBusy(true)
    setErr('')
    try {
      const r = await api(`/admin/email/notifications/${rule.kind}`, { method: 'PUT', body: f })
      notify(r.message)
      setF(r)
      onSaved()
    } catch (ex) {
      setErr(ex.message)
    } finally {
      setBusy(false)
    }
  }
  const usesEmail = f.channel !== 'app'
  const when = rule.weekly ? `every ${weekdays[f.weekday ?? 0]} at ${f.send_time}` : `every day at ${f.send_time}`
  return (
    <section className={`card nr-card ${f.enabled ? '' : 'inactive'}`}>
      <div className="sched-top">
        <div>
          <h3 style={{ margin: 0 }}>{rule.title} {!f.enabled && <span className="pill">Off</span>}</h3>
          <div className="card-sub">{rule.about}</div>
          <div className="muted small">Goes to: {rule.who}{f.cc ? ` · copy to ${f.cc.split('\n').join(', ')}` : ''}</div>
        </div>
        <label className="check nr-switch" title={f.enabled ? 'Switch off' : 'Switch on'}>
          <input type="checkbox" checked={f.enabled} disabled={!canChange} onChange={(e) => set('enabled', e.target.checked)} /> {f.enabled ? 'On' : 'Off'}
        </label>
      </div>
      <div className="nr-grid">
        <Field label="Send by">
          {rule.channels.length > 1 ? (
            <div className="seg" role="group" aria-label="Send by">
              {['both', 'email', 'app'].filter((k) => rule.channels.includes(k)).map((k) => (
                <button type="button" key={k} disabled={!canChange} className={f.channel === k ? 'active' : ''} onClick={() => set('channel', k)}>{CHANNEL_LABEL[k]}</button>
              ))}
            </div>
          ) : <span className="muted">Email</span>}
        </Field>
        <Field label={rule.weekly ? 'Day and time' : 'Time (each day)'} hint={rule.kind === 'compliance_reminders' ? 'Reminders due that day go out from this time' : 'Server time, 24-hour'}>
          <span className="ea-inline">
            {rule.weekly && (
              <select value={f.weekday ?? 0} disabled={!canChange} onChange={(e) => set('weekday', Number(e.target.value))} aria-label="Weekday">
                {weekdays.map((d, i) => <option key={d} value={i}>{d}</option>)}
              </select>
            )}
            <input type="time" value={f.send_time} disabled={!canChange} onChange={(e) => set('send_time', e.target.value)} />
          </span>
        </Field>
        <Field label="Also copy (CC)" hint="Optional – commas or new lines">
          <textarea rows={2} value={f.cc} disabled={!canChange || !usesEmail} onChange={(e) => set('cc', e.target.value)} placeholder="facility.head@company.com" />
        </Field>
      </div>
      <div className="nr-foot">
        <span className="muted small"><Clock size={13} /> {f.enabled ? `${CHANNEL_LABEL[f.channel]}, ${when}${rule.weekly ? ' (and on the first day it is late)' : ''}` : 'Switched off – nothing is sent'}
          {rule.updated_by && <> · changed by {rule.updated_by}</>}</span>
        {rule.more && <Link className="btn btn-sm btn-ghost" to={rule.more.path}>{rule.more.label} →</Link>}
        {canChange && <button type="button" className="btn btn-sm btn-primary" disabled={!dirty || busy} onClick={save}>{busy ? 'Saving…' : 'Save'}</button>}
      </div>
      {f.enabled && usesEmail && !mailReady && <Alert type="warning">The mail server is not set up, so {f.channel === 'both' ? 'only the bell is used' : 'nothing is sent'} until it is.</Alert>}
      {err && <Alert type="error">{err}</Alert>}
    </section>
  )
}

function AutomaticNotifications() {
  const { data, error, reload } = useFetch('/admin/email/notifications')
  if (error) return <ErrorBox error={error} onRetry={reload} />
  if (!data) return null
  return (
    <div className="nr-section">
      <div className="nr-head">
        <h2 className="section-title"><BellRing size={18} /> Automatic notifications</h2>
        <p className="muted small" style={{ margin: 0 }}>
          The alerts the app sends by itself. Each email says what it is about and has a button that opens that page in the app.
          {!data.can_change && ' Only a user with access to every project can change these.'}
        </p>
      </div>
      <div className="sched-list">
        {data.rules.map((r) => (
          <RuleCard key={`${r.kind}-${r.updated_at}`} rule={r} weekdays={data.weekdays} canChange={data.can_change} mailReady={data.mail_ready} onSaved={reload} />
        ))}
        <section className="card nr-card">
          <div className="sched-top">
            <div>
              <h3 style={{ margin: 0 }}><Bell size={15} /> DSR report emails</h3>
              <div className="card-sub">The scheduled reports below. Each has its own on / off (Active), time and day, To and CC – use Edit on the report. The email has buttons that open each report for the same period.</div>
            </div>
          </div>
        </section>
      </div>
      <h2 className="section-title" style={{ marginTop: 22 }}><Mail size={18} /> Scheduled DSR reports</h2>
    </div>
  )
}

function ScheduleModal({ initial, options, onClose, onSaved }) {
  const { notify } = useApp()
  // 'All projects' needs every mall; otherwise start with the user's own projects ticked (just one: that one)
  const [f, setF] = useState(() => (initial.all_malls && options && !options.all_malls_allowed
    ? { ...initial, all_malls: false, mall_ids: initial.id ? initial.mall_ids : (options.malls || []).map((m) => m.id) } : initial))
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (k, v) => setF((s) => ({ ...s, [k]: v }))
  const toggle = (k, v) => set(k, f[k].includes(v) ? f[k].filter((x) => x !== v) : [...f[k], v])
  const groups = useMemo(() => {
    const g = {}
    ;(options?.malls || []).forEach((m) => { (g[m.segment || 'Malls'] ||= []).push(m) })
    const order = options?.segments?.length ? options.segments : SEGMENTS // order set in Masters → Segments
    return order.filter((s) => g[s]).map((s) => [s, g[s]]).concat(Object.entries(g).filter(([s]) => !order.includes(s)))
  }, [options])
  const weekdays = options?.weekdays || []
  const months = options?.months || []
  const when = {
    daily: `every day at ${f.send_time}, covering the ${f.report_day === 'same' ? 'same day' : 'previous day'}`,
    weekly: `every ${weekdays[f.weekday] || ''} at ${f.send_time}, covering the previous week (Mon–Sun)`,
    monthly: `on day ${f.day_of_month} of every month at ${f.send_time}, covering the previous month`,
    yearly: `every year on ${f.day_of_month} ${months[f.month - 1] || ''} at ${f.send_time}, covering the previous financial year (Apr–Mar)`,
  }[f.frequency]

  const save = async (e) => {
    e.preventDefault()
    setErr('')
    setBusy(true)
    try {
      if (f.id) await api(`/admin/email/schedules/${f.id}`, { method: 'PUT', body: f })
      else await api('/admin/email/schedules', { method: 'POST', body: f })
      notify('Email report saved')
      onSaved()
      onClose()
    } catch (ex) {
      setErr(ex.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={f.id ? `Edit email report – ${initial.name}` : 'New email report'} onClose={onClose} wide
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary" form="sched-form" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button></>}>
      <form id="sched-form" className="form-stack sched-form" onSubmit={save}>
        <Field label="Name" hint="Shown in the email and the history, e.g. “Daily DSR – Malls”">
          <input value={f.name} onChange={(e) => set('name', e.target.value)} required maxLength={128} />
        </Field>

        <div className="sched-section">
          <div className="field-label">When</div>
          <div className="sched-when">
            <div className="seg seg-lg">{FREQS.map(([v, l]) => <button type="button" key={v} className={f.frequency === v ? 'active' : ''} onClick={() => set('frequency', v)}>{l}</button>)}</div>
            <label className="filter">at <input type="time" value={f.send_time} onChange={(e) => set('send_time', e.target.value)} required /></label>
            {f.frequency === 'daily' && (
              <select value={f.report_day} onChange={(e) => set('report_day', e.target.value)} aria-label="Report day">
                <option value="previous">Report on the previous day</option>
                <option value="same">Report on the same day</option>
              </select>
            )}
            {f.frequency === 'weekly' && (
              <select value={f.weekday} onChange={(e) => set('weekday', Number(e.target.value))} aria-label="Weekday">
                {weekdays.map((d, i) => <option key={d} value={i}>on {d}</option>)}
              </select>
            )}
            {(f.frequency === 'monthly' || f.frequency === 'yearly') && (
              <label className="filter">day <input type="number" min="1" max="31" value={f.day_of_month} onChange={(e) => set('day_of_month', Number(e.target.value))} style={{ width: 72 }} /></label>
            )}
            {f.frequency === 'yearly' && (
              <select value={f.month} onChange={(e) => set('month', Number(e.target.value))} aria-label="Month">
                {months.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
              </select>
            )}
          </div>
          <div className="sched-preview"><Clock size={14} /> Sends {when}.</div>
        </div>

        <div className="sched-section">
          <div className="field-label">Reports to include</div>
          <div className="report-picks">
            {(options?.reports || []).map((r) => (
              <label key={r.key} className={`report-pick ${f.reports.includes(r.key) ? 'on' : ''}`}>
                <input type="checkbox" checked={f.reports.includes(r.key)} onChange={() => toggle('reports', r.key)} />
                <FileSpreadsheet size={16} /> {r.label}
              </label>
            ))}
          </div>
        </div>

        <div className="sched-section">
          <div className="field-label">Projects</div>
          {options?.all_malls_allowed && (
            <label className="check"><input type="checkbox" checked={f.all_malls} onChange={(e) => set('all_malls', e.target.checked)} /> All projects (including ones added later)</label>
          )}
          {!f.all_malls && (
            <div className="project-groups">
              {groups.map(([seg, list]) => {
                const ids = list.map((m) => m.id)
                const allOn = ids.every((id) => f.mall_ids.includes(id))
                return (
                  <div key={seg} className="project-group">
                    <div className="pg-head">
                      <span>{seg}</span>
                      <button type="button" className="btn btn-sm btn-ghost" onClick={() => set('mall_ids', allOn ? f.mall_ids.filter((x) => !ids.includes(x)) : [...new Set([...f.mall_ids, ...ids])])}>{allOn ? 'None' : 'All'}</button>
                    </div>
                    <div className="check-grid">
                      {list.map((m) => (
                        <label key={m.id} className="check"><input type="checkbox" checked={f.mall_ids.includes(m.id)} onChange={() => toggle('mall_ids', m.id)} /> {m.name} <span className="muted small">{m.code}</span></label>
                      ))}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>

        <div className="form-grid">
          <Field label="To" hint="Separate addresses with commas or new lines"><textarea rows={3} value={f.recipients} onChange={(e) => set('recipients', e.target.value)} placeholder="gm@company.com, facility.head@company.com" required /></Field>
          <Field label="CC (optional)"><textarea rows={3} value={f.cc} onChange={(e) => set('cc', e.target.value)} /></Field>
          <Field label="Subject (optional)" hint="The period is added automatically" className="span-2"><input value={f.subject} onChange={(e) => set('subject', e.target.value)} placeholder="Daily DSR report" maxLength={200} /></Field>
        </div>
        <div className="sched-flags">
          <label className="check"><input type="checkbox" checked={f.attach_excel} onChange={(e) => set('attach_excel', e.target.checked)} /> Attach the consolidated Excel report</label>
          <label className="check"><input type="checkbox" checked={f.is_active} onChange={(e) => set('is_active', e.target.checked)} /> Active</label>
        </div>
        {err && <Alert type="error">{err}</Alert>}
      </form>
    </Modal>
  )
}

function SendNowModal({ schedule, onClose, onSent }) {
  const { notify } = useApp()
  const [mode, setMode] = useState('all')
  const [to, setTo] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const send = async (e) => {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      const r = await api(`/admin/email/schedules/${schedule.id}/send-now`, { method: 'POST', body: mode === 'me' ? { to } : {} })
      notify(r.message)
      onSent()
      onClose()
    } catch (ex) {
      setErr(ex.message)
      onSent()
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title={`Send now – ${schedule.name}`} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary" form="send-form" disabled={busy}><Send size={15} /> {busy ? 'Sending…' : 'Send'}</button></>}>
      <form id="send-form" className="form-stack" onSubmit={send}>
        <p className="muted" style={{ margin: 0 }}>Sends the report for <b>{schedule.next_period || 'the current period'}</b> immediately. The schedule itself is not changed.</p>
        <label className="check"><input type="radio" checked={mode === 'all'} onChange={() => setMode('all')} /> To all recipients ({schedule.recipient_count})</label>
        <label className="check"><input type="radio" checked={mode === 'me'} onChange={() => setMode('me')} /> Only to this address (test)</label>
        {mode === 'me' && <input type="email" value={to} onChange={(e) => setTo(e.target.value)} placeholder="you@company.com" required />}
        {err && <Alert type="error">{err}</Alert>}
      </form>
    </Modal>
  )
}

export default function EmailReports() {
  const { notify } = useApp()
  const { data: status, reload: reloadStatus } = useFetch('/admin/email/status')
  const { data: options } = useFetch('/admin/email/options')
  const { data: schedules, error, loading, reload } = useFetch('/admin/email/schedules')
  const { data: history, reload: reloadHistory } = useFetch('/admin/email/dispatches')
  const [edit, setEdit] = useState(null)
  const [sendFor, setSendFor] = useState(null)
  const refresh = () => { reload(); reloadHistory() }

  const remove = async (s) => {
    if (!window.confirm(`Delete the email report “${s.name}”? Its delivery history is kept.`)) return
    try {
      await api(`/admin/email/schedules/${s.id}`, { method: 'DELETE' })
      notify('Email report deleted')
      refresh()
    } catch (ex) {
      notify(ex.message, 'error')
    }
  }
  const download = (s) => apiDownload(`/admin/email/schedules/${s.id}/excel`, {}, `${s.name.replace(/[^\w-]+/g, '_')}.xlsx`).catch((e) => notify(e.message, 'error'))
  const reportLabel = Object.fromEntries((options?.reports || []).map((r) => [r.key, r.label]))

  return (
    <>
      <PageHeader eyebrow="Administration" title="Email reports" subtitle="Send DSR reports automatically to the people who need them">
        <button className="btn btn-primary" onClick={() => setEdit(blank())}><Plus size={16} /> New email report</button>
      </PageHeader>
      {status && <MailServerCard status={status} reload={reloadStatus} />}
      <AutomaticNotifications />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !schedules && <Spinner />}
      {schedules && !schedules.length && (
        <Empty icon={Mail} title="No email reports yet">Create one to send daily, weekly, monthly or yearly DSR reports with an Excel attachment.</Empty>
      )}
      {schedules?.length > 0 && (
        <div className="sched-list">
          {schedules.map((s) => (
            <section key={s.id} className={`card sched-card ${s.is_active ? '' : 'inactive'}`}>
              <div className="sched-top">
                <div>
                  <h3 style={{ margin: 0 }}>{s.name} {!s.is_active && <span className="pill">Paused</span>}</h3>
                  <div className="card-sub"><Clock size={13} /> {s.description}</div>
                </div>
                <div className="sched-actions">
                  <button className="btn btn-sm" onClick={() => setSendFor(s)} title="Send now"><Send size={15} /> Send now</button>
                  <button className="btn btn-sm" onClick={() => download(s)} title="Download the Excel report"><Download size={15} /> Excel</button>
                  <button className="icon-btn" title="Edit" onClick={() => setEdit({ ...blank(), ...s })}><Pencil size={15} /></button>
                  <button className="icon-btn danger" title="Delete" onClick={() => remove(s)}><Trash2 size={15} /></button>
                </div>
              </div>
              <div className="sched-facts">
                <div><span>Reports</span><b>{s.reports.map((r) => reportLabel[r] || r).join(' · ')}</b></div>
                <div><span>Projects</span><b>{s.all_malls ? 'All projects' : s.mall_codes.join(', ')}</b></div>
                <div><span>Recipients</span><b title={`${s.recipients}\n${s.cc}`}>{s.recipients.split('\n').slice(0, 2).join(', ')}{s.recipient_count > 2 ? ` +${s.recipient_count - 2}` : ''}</b></div>
                <div><span>Next email</span><b>{s.next_run_at ? `${fmtLocalDateTime(s.next_run_at)}` : '—'}</b>{s.next_period && <em>covers {s.next_period}</em>}</div>
                <div><span>Last sent</span>
                  {s.last_run_at
                    ? <b className={s.last_status === 'sent' ? 'text-good' : 'text-critical'} title={s.last_error}>
                        {fmtLocalDateTime(s.last_run_at)}</b>
                    : <b className="muted">Never</b>}
                </div>
              </div>
              {s.last_status === 'failed' && <Alert type="error">Last attempt failed: {s.last_error}</Alert>}
            </section>
          ))}
        </div>
      )}

      {history?.length > 0 && (
        <section className="card">
          <h3>Delivery history</h3>
          <div className="table-scroll">
            <table className="table table-compact">
              <thead><tr><th>Time</th><th>Report</th><th>Type</th><th>Period</th><th>Recipients</th><th>Size</th><th>Status</th></tr></thead>
              <tbody>
                {history.slice(0, 60).map((h) => (
                  <tr key={h.id}>
                    <td className="nowrap">{fmtLocalDateTime(h.ran_at)}</td>
                    <td>{h.schedule_name}<div className="muted small">{h.subject}</div></td>
                    <td><span className="pill">{h.trigger === 'schedule' ? 'Automatic' : h.trigger === 'manual' ? 'Send now' : 'Test'}</span></td>
                    <td className="nowrap">{h.period_from === h.period_to ? fmtDate(h.period_from) : `${fmtDate(h.period_from)} – ${fmtDate(h.period_to)}`}</td>
                    <td className="small">{h.recipients}</td>
                    <td className="nowrap small">{h.attachment_bytes ? `${Math.round(h.attachment_bytes / 1024)} KB` : '—'}</td>
                    <td>{h.status === 'sent'
                      ? <span className="pill pill-good">Sent</span>
                      : <span className="pill pill-critical" title={h.error}>Failed</span>}
                      {h.error && <div className="text-critical small clamp">{h.error}</div>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {edit && <ScheduleModal initial={edit} options={options} onClose={() => setEdit(null)} onSaved={refresh} />}
      {sendFor && <SendNowModal schedule={sendFor} onClose={() => setSendFor(null)} onSent={refresh} />}
    </>
  )
}
