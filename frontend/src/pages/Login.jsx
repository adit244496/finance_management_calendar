import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { Footprints, LockKeyhole, ShieldCheck, UsersRound, Wrench } from 'lucide-react'
import { Wordmark } from '../components/Brand'
import { ThemeToggle } from '../components/ThemeToggle'
import { Alert, PasswordInput } from '../components/ui'
import { useApp } from '../lib/context'

const FEATURES = [
  { icon: Footprints, title: 'Footfall & parking', text: 'Mall and INOX footfall, 2W / 4W collection with automatic ratios' },
  { icon: UsersRound, title: 'Outsourced manpower', text: 'Shift-wise deployment against planned MP, per project' },
  { icon: Wrench, title: 'Equipment status', text: 'Serviceable / unserviceable inventory with target dates' },
]

// Decorative month grid for the hero panel (purely visual).
const CELLS = Array.from({ length: 35 }, (_, i) => (i < 3 ? 'blank' : i % 9 === 0 ? 'warn' : i < 26 ? 'done' : 'future'))

export function AuthShell({ children }) {
  return (
    <div className="auth">
      <section className="auth-hero" aria-hidden>
        <div className="brand-hero">
          <Wordmark height={30} className="hero-word" />
          <span className="hero-product">Facility DSR · Daily Status Reports</span>
        </div>
        <div className="hero-copy">
          <h1>Every project.<br />Every day.<br /><span>One calendar.</span></h1>
          <p>Capture, review and analyse daily status reports across all your projects.</p>
        </div>
        <div className="hero-grid">
          {CELLS.map((c, i) => <span key={i} className={`hg hg-${c}`} />)}
        </div>
        <ul className="hero-features">
          {FEATURES.map((f) => (
            <li key={f.title}>
              <span className="hf-icon"><f.icon size={18} /></span>
              <div><strong>{f.title}</strong><span>{f.text}</span></div>
            </li>
          ))}
        </ul>
        <div className="hero-foot"><ShieldCheck size={15} /> Role-based access · Audited activity · Encrypted sessions</div>
      </section>
      <section className="auth-panel">
        <ThemeToggle className="auth-theme" />
        <Wordmark height={24} className="auth-word" />
        {children}
      </section>
    </div>
  )
}

export default function Login() {
  const { login, user } = useApp()
  const nav = useNavigate()
  const loc = useLocation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(() => {
    const r = sessionStorage.getItem('fm_logout_reason')
    sessionStorage.removeItem('fm_logout_reason')
    return r || ''
  })
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to="/" replace />

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await login(username.trim(), password)
      nav(loc.state?.from || '/', { replace: true })
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthShell>
      <form className="login-card" onSubmit={submit}>
        <div className="login-head">
          <h2>Welcome back</h2>
          <p className="muted">Sign in to continue to your daily reports.</p>
        </div>
        <label className="field">
          <span className="field-label">Username</span>
          <input autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required placeholder="e.g. jsmith" />
        </label>
        <label className="field">
          <span className="field-label">Password</span>
          <PasswordInput autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required placeholder="••••••••" />
        </label>
        {error && <Alert type="error">{error}</Alert>}
        <button className="btn btn-primary btn-lg btn-block" disabled={busy}>
          {busy ? <><span className="spinner spinner-light" /> Signing in…</> : 'Sign in'}
        </button>
        <div className="login-help">
          <strong>Forgot your password or locked out?</strong> Ask your administrator – they can set a new one for you from the Users page.
        </div>
        <div className="login-note"><LockKeyhole size={14} /> Authorised users only. Sign-in activity is recorded.</div>
      </form>
    </AuthShell>
  )
}
