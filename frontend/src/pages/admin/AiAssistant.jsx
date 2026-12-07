import { useEffect, useState } from 'react'
import { Bot, KeyRound, Lock, ShieldCheck } from 'lucide-react'
import { Alert, ErrorBox, Field, PageHeader, PasswordInput, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtLocalDateTime } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

const PRIVACY = [
  'Project names and codes never reach the AI – each project is shown as “Project A”, “Project B” …; the real names are put back on this server.',
  'The company name, e-mail addresses, phone numbers and the user’s own name are removed from questions.',
  'The AI reads figures only through the app, with the asking user’s rights and assigned projects – totals and grouped rows, never names of people, remarks, licence numbers or company names.',
  'Nothing of the conversation is stored here – the browser keeps it in memory until refresh or sign-out. The audit log records who asked and which tools ran, not the text.',
  'Keys are stored encrypted and never shown again. Each person has a daily question limit.',
]

/** Administration → AI assistant: the online AI (Claude or Gemini), keys and privacy. */
export default function AiAssistant() {
  const { notify } = useApp()
  const { data, error, reload } = useFetch('/admin/ai')
  const [f, setF] = useState(null)
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  useEffect(() => { if (data) setF({ ...data, claude_key: '', gemini_key: '' }) }, [data])
  if (error) return <ErrorBox error={error} onRetry={reload} />
  if (!f) return <Spinner />
  const set = (k, v) => setF((s) => ({ ...s, [k]: v }))
  const save = async (e) => {
    e?.preventDefault()
    setErr('')
    setBusy('save')
    try {
      const r = await api('/admin/ai', { method: 'PUT', body: f })
      notify(r.message)
      reload()
    } catch (ex) { setErr(ex.message) } finally { setBusy('') }
  }
  const test = async (provider) => {
    setErr('')
    setBusy(`test-${provider}`)
    try { notify((await api('/admin/ai/test', { method: 'POST', body: { provider } })).message) } catch (ex) { setErr(ex.message) } finally { setBusy('') }
  }
  const ro = !f.can_change
  const keyCard = (p, label, hint) => (
    <section className={`card ai-prov ${f.provider === p ? 'is-on' : ''}`}>
      <label className="check ai-prov-head"><input type="radio" name="provider" checked={f.provider === p} disabled={ro} onChange={() => set('provider', p)} /> <b>{label}</b>
        {f[`${p}_key_set`] ? <span className="pill pill-good">Key saved</span> : <span className="pill">No key</span>}</label>
      <Field label="API key" hint={f[`${p}_key_set`] ? 'Saved – leave blank to keep it' : hint}>
        <PasswordInput value={f[`${p}_key`]} onChange={(e) => set(`${p}_key`, e.target.value)} autoComplete="new-password" disabled={ro}
          placeholder={f[`${p}_key_set`] ? '••••••••  (unchanged)' : ''} />
      </Field>
      <Field label="Model" hint="Pick one or type the exact model name">
        <input list={`${p}-models`} value={f[`${p}_model`]} onChange={(e) => set(`${p}_model`, e.target.value)} disabled={ro} maxLength={64} />
        <datalist id={`${p}-models`}>{(f.models[p] || []).map((m) => <option key={m} value={m} />)}</datalist>
      </Field>
      <div className="ai-prov-actions">
        {f[`${p}_key_set`] && !ro && <label className="check small"><input type="checkbox" checked={!!f[`clear_${p}_key`]} onChange={(e) => set(`clear_${p}_key`, e.target.checked)} /> Remove the saved key</label>}
        <button type="button" className="btn btn-sm" disabled={!f[`${p}_key_set`] || !!busy} onClick={() => test(p)}>{busy === `test-${p}` ? 'Testing…' : 'Test connection'}</button>
      </div>
    </section>
  )
  return (
    <>
      <PageHeader eyebrow="Administration" title="AI assistant" subtitle="The assistant at the bottom-right corner: offline help and reports for everyone, and an optional online AI" />
      {ro && <Alert type="info">Only a user with access to every project can change these settings.</Alert>}
      <form onSubmit={save} className="form-stack">
        <section className="card">
          <div className="sched-top">
            <div>
              <h3 style={{ margin: 0 }}><Bot size={17} /> Online AI {f.ready ? <span className="pill pill-good">On</span> : <span className="pill">Off</span>}</h3>
              <div className="card-sub">Lets users ask in their own words (“PDF of manpower last month by project”). The Offline tab always works without it.</div>
              {f.updated_by && <div className="muted small">Last changed by {f.updated_by}{f.updated_at ? `, ${fmtLocalDateTime(f.updated_at)}` : ''}</div>}
            </div>
            <label className="check nr-switch"><input type="checkbox" checked={f.enabled} disabled={ro} onChange={(e) => set('enabled', e.target.checked)} /> {f.enabled ? 'On' : 'Off'}</label>
          </div>
          <div className="nr-grid">
            <Field label="AI may read report figures" hint="Off = it only explains the app and prepares downloads">
              <label className="check"><input type="checkbox" checked={f.allow_figures} disabled={ro} onChange={(e) => set('allow_figures', e.target.checked)} /> Allow (only the asking user’s projects and rights)</label>
            </Field>
            <Field label="Questions per person per day">
              <input type="number" min="1" max="1000" value={f.daily_limit} disabled={ro} onChange={(e) => set('daily_limit', e.target.value)} style={{ width: 110 }} />
            </Field>
          </div>
        </section>
        <div className="ai-provs">
          {keyCard('claude', 'Claude (Anthropic)', 'Create one at console.anthropic.com → API keys')}
          {keyCard('gemini', 'Gemini (Google)', 'Create one in Google AI Studio → API keys (use a paid / billing-enabled project)')}
        </div>
        <section className="card ai-privacy">
          <h3 style={{ marginTop: 0 }}><ShieldCheck size={17} /> How company data is protected</h3>
          <ul>{PRIVACY.map((p) => <li key={p}>{p}</li>)}</ul>
          <Alert type="warning"><div><Lock size={14} /> The AI provider still receives the masked question and the figures it reads. Use a business account:
            Anthropic does not train on API data by default; for Gemini use a paid (billing-enabled) key – Google may use free-tier data to improve its products.</div></Alert>
        </section>
        {err && <Alert type="error">{err}</Alert>}
        {!ro && <div className="nr-actions"><button className="btn btn-primary" disabled={!!busy}><KeyRound size={15} /> {busy === 'save' ? 'Saving…' : 'Save'}</button></div>}
      </form>
    </>
  )
}
