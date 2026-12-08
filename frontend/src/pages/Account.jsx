import { useState } from 'react'
import { Mail } from 'lucide-react'
import { KeyRound, UserRound } from 'lucide-react'
import { AuthShell } from './Login'
import { Alert, Field, PageHeader, PasswordInput } from '../components/ui'
import { api, tokenStore } from '../lib/api'
import { useApp } from '../lib/context'
import { FORMS, FORM_META, fmtDateTime } from '../lib/format'

const POLICY = 'At least 8 characters, with letters and numbers, not containing your username.'

/** Change password. needCurrent=false on the first-login page: the temporary password was just checked at sign-in. */
function PasswordForm({ onDone, title = 'Change password', needCurrent = true, submitLabel = 'Update password' }) {
  const { notify } = useApp()
  const [form, setForm] = useState({ current_password: '', new_password: '', confirm: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const submit = async (e) => {
    e.preventDefault()
    setError('')
    if (form.new_password !== form.confirm) return setError('New passwords do not match')
    setBusy(true)
    try {
      const body = needCurrent ? form : { new_password: form.new_password, confirm: form.confirm }
      const r = await api('/auth/change-password', { method: 'POST', body })
      tokenStore.set(r.token)
      setForm({ current_password: '', new_password: '', confirm: '' })
      notify('Password changed')
      onDone?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="form-stack" onSubmit={submit}>
      {title && <h3>{title}</h3>}
      {needCurrent && <Field label="Current password"><PasswordInput autoComplete="current-password" value={form.current_password} onChange={set('current_password')} required /></Field>}
      <Field label="New password" hint={POLICY}><PasswordInput autoComplete="new-password" value={form.new_password} onChange={set('new_password')} required minLength={8} autoFocus={!needCurrent} /></Field>
      <Field label="Confirm new password"><PasswordInput autoComplete="new-password" value={form.confirm} onChange={set('confirm')} required /></Field>
      {error && <Alert type="error">{error}</Alert>}
      <div><button className="btn btn-primary" disabled={busy}>{busy ? 'Saving…' : submitLabel}</button></div>
    </form>
  )
}

/** Shown instead of the app until a temporary / default password is replaced. */
export function ForcePasswordChange() {
  const { user, reloadSession, logout } = useApp()
  return (
    <AuthShell>
      <div className="login-card">
        <div className="login-head">
          <h2>Set a new password</h2>
          <p className="muted">Signed in as <strong>{user.username}</strong></p>
        </div>
        <Alert type="warning">Your password was checked. For security, choose your own password before continuing.</Alert>
        <PasswordForm title="" onDone={reloadSession} needCurrent={false} submitLabel="Set password & continue" />
        <button className="btn btn-ghost btn-sm" onClick={() => logout()}>Sign out</button>
      </div>
    </AuthShell>
  )
}

/** Own email address (compliance reminders, scheduled reports) and how reminders are emailed. */
function EmailForm() {
  const { user, notify, reloadSession } = useApp()
  const [email, setEmail] = useState(user.email || '')
  const [digest, setDigest] = useState(!!user.reminder_digest)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api('/auth/profile', { method: 'PUT', body: { email, reminder_digest: digest } })
      notify('Email settings saved')
      reloadSession()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form className="form-stack" onSubmit={submit}>
      <h3><Mail size={16} /> Email &amp; reminders</h3>
      <Field label="Email address" hint="Compliance reminders and scheduled reports are sent here. Leave empty to get reminders only in the app.">
        <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@ambujaneotia.com" autoComplete="email" />
      </Field>
      <Field label="Compliance reminder emails">
        <select value={digest ? 'digest' : 'each'} onChange={(e) => setDigest(e.target.value === 'digest')} disabled={!email}>
          <option value="each">Each reminder as it happens</option>
          <option value="digest">One email a day (summary)</option>
        </select>
      </Field>
      {error && <Alert type="error">{error}</Alert>}
      <div><button className="btn btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button></div>
    </form>
  )
}

export default function Account() {
  const { user } = useApp()
  return (
    <>
      <PageHeader eyebrow="Account" title="My account" subtitle={`${user.username} · ${user.role_name}`} />
      <div className="grid-2">
        <section className="card">
          <h3>Access</h3>
          <table className="table">
            <tbody>
              <tr><th>Projects</th><td>{user.mall_names.join(', ') || '—'}</td></tr>
              {FORMS.map((f) => (
                <tr key={f}>
                  <th>{FORM_META[f].short}</th>
                  <td>{user.permissions[f].edit ? 'View & edit' : user.permissions[f].view ? 'View only' : 'No access'}</td>
                </tr>
              ))}
              <tr><th>Maintenance</th><td>{user.permissions.maintenance?.manage ? 'Manage' : user.permissions.maintenance?.edit ? 'Do jobs' : user.permissions.maintenance?.view ? 'View only' : 'No access'}</td></tr>
              <tr><th>Dashboard</th><td>{user.permissions.dashboard ? 'Yes' : 'No'}</td></tr>
              <tr><th>Back-dated entry</th><td>{user.backdate_days == null ? 'Unlimited' : `Up to ${user.backdate_days} day(s)`}</td></tr>
              <tr><th>Last sign-in</th><td>{fmtDateTime(user.last_login)}</td></tr>
              <tr><th>Password changed</th><td>{fmtDateTime(user.password_changed_at)}</td></tr>
            </tbody>
          </table>
        </section>
        <div className="stack-col">
          <section className="card"><EmailForm /></section>
          <section className="card">
            <h3><KeyRound size={16} /> Password</h3>
            <p className="muted small" style={{ margin: 0 }}>
              Passwords are set and reset only by a user manager (someone with the Users right, under Administration → Users).
              Ask them if you need a new password. After a reset you choose your own password once, at the next sign-in.
            </p>
          </section>
        </div>
      </div>
    </>
  )
}
