import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronDown, FileSpreadsheet, Upload, X } from 'lucide-react'
import { Alert, ErrorBox, Field, Modal, PageHeader, Spinner } from '../../components/ui'
import { api, apiDownload, apiForm } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtDateTime, todayISO } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

const WHO = [['both', 'Level 1 or Level 2'], ['l1', 'Level 1 only (unit)'], ['l2', 'Level 2 only (compliance team)']]
const HINT = {
  1: 'Unit head – gets the first reminders',
  3: 'Segment head – escalation',
  4: 'Business head – final escalation',
}

/** Chips of chosen people + a picker to add one. */
function People({ users, value, onChange, disabled, label }) {
  const byId = Object.fromEntries(users.map((u) => [u.id, u]))
  const left = users.filter((u) => !value.includes(u.id))
  return (
    <div className="cp-people">
      {value.map((id) => (
        <span key={id} className="cp-chip">{byId[id]?.name || `User ${id}`}{byId[id] && !byId[id].email ? <span className="muted small"> (no email)</span> : null}
          {!disabled && <button type="button" aria-label={`Remove ${byId[id]?.name || id}`} onClick={() => onChange(value.filter((x) => x !== id))}><X size={12} /></button>}
        </span>
      ))}
      {!value.length && disabled && <span className="muted small">Nobody</span>}
      {!disabled && left.length > 0 && (
        <select value="" onChange={(e) => e.target.value && onChange([...value, Number(e.target.value)])} aria-label={`Add to ${label}`}>
          <option value="">+ Add person…</option>
          {left.map((u) => <option key={u.id} value={u.id}>{u.name}{u.role ? ` · ${u.role}` : ''}</option>)}
        </select>
      )}
    </div>
  )
}

/** Escalation matrix per project (Level 1–4, Level 2 per category, who updates) and the reminder ladder. */
export default function Escalation() {
  const { notify } = useApp()
  const { data: opts, error: optErr } = useFetch('/compliance/options')
  const [mid, setMid] = useState('')
  useEffect(() => { if (opts && !mid && opts.malls.length) setMid(opts.malls[0].id) }, [opts, mid])
  const { data, error, loading, reload } = useFetch(mid ? `/compliance/matrix/${mid}` : null)
  const [m, setM] = useState(null)
  const [busy, setBusy] = useState(false)
  const [importing, setImporting] = useState(false)
  useEffect(() => { if (data) setM(JSON.parse(JSON.stringify(data))) }, [data])
  const template = (records, one) => {
    const code = one && m ? m.mall.code : 'All'
    apiDownload('/compliance/escalation.xlsx', { records: records ? 1 : '', mall_id: one ? mid : '' },
      `Escalation_matrix_${records ? code : 'template'}_${todayISO()}.xlsx`).catch((e) => notify(e.message, 'error'))
  }
  const dirty = m && data && JSON.stringify(m) !== JSON.stringify(data)
  const ro = !data?.can_edit

  const setLevel = (lv) => (ids) => setM({ ...m, levels: { ...m.levels, [lv]: ids } })
  const setCat = (id, patch) => setM({ ...m, categories: m.categories.map((c) => (c.id === id ? { ...c, ...patch } : c)) })
  const save = async () => {
    setBusy(true)
    try {
      const r = await api(`/compliance/matrix/${mid}`, {
        method: 'PUT', body: {
          levels: m.levels, default_updated_by: m.default_updated_by,
          categories: m.categories.map((c) => ({ id: c.id, level2: c.level2, updated_by: c.updated_by }))
        }
      })
      setM(JSON.parse(JSON.stringify(r)))
      notify(`Escalation matrix of ${r.mall.code} saved`)
      reload()
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader eyebrow="Legal compliance" title="Escalation matrix"
        subtitle="Who is told before a licence expires, who is escalated to, and who keeps each project's register up to date">
        {opts?.matrix && (
          <details className="dl-menu">
            <summary className="btn"><FileSpreadsheet size={15} /> Excel template <ChevronDown size={14} aria-hidden /></summary>
            <div className="dl-menu-list" onClick={(e) => e.currentTarget.parentElement.removeAttribute('open')}>
              <button type="button" onClick={() => template(true, false)}><strong>Current matrix – all projects</strong><span>Edit and upload back</span></button>
              {m && <button type="button" onClick={() => template(true, true)}><strong>Current matrix – {m.mall.code}</strong><span>Only this project</span></button>}
              <button type="button" onClick={() => template(false, false)}><strong>Blank template</strong><span>With the lists of projects, people and categories</span></button>
            </div>
          </details>
        )}
        {opts?.matrix && <button className="btn" onClick={() => setImporting(true)}><Upload size={15} /> Upload matrix</button>}
        <Link className="btn" to="/compliance">Compliance register</Link>
      </PageHeader>
      {importing && <MatrixImport notify={notify} onClose={() => setImporting(false)}
        onDone={() => { setImporting(false); reload() }} />}
      <ErrorBox error={optErr || error} onRetry={reload} />
      {opts && opts.malls.length > 1 && (
        <div className="filter-bar">
          <select value={mid} onChange={(e) => { if (!dirty || window.confirm('Discard the changes you have not saved?')) setMid(Number(e.target.value)) }} aria-label="Project">
            {opts.malls.map((x) => <option key={x.id} value={x.id}>{x.code} · {x.name}</option>)}
          </select>
        </div>
      )}
      {(loading && !m) && <Spinner />}
      {m && (
        <section className={`card ${loading ? 'is-loading' : ''}`}>
          <div className="card-head">
            <div><h3>{m.mall.code} · {m.mall.name}</h3><div className="card-sub">{m.mall.segment}{ro ? ' · view only (compliance managers change this)' : ''}</div></div>
            {!ro && <button className="btn btn-primary" onClick={save} disabled={busy || !dirty}>{busy ? 'Saving…' : 'Save'}</button>}
          </div>
          {!m.users.length && <Alert type="warning">Nobody has access to this project yet – give people the project on the Users page first.</Alert>}
          <div className="cp-levels">
            {[1, 3, 4].map((lv) => (
              <Field key={lv} label={m.level_names[lv]} hint={HINT[lv]}>
                <People users={m.users} value={m.levels[lv] || []} onChange={setLevel(lv)} disabled={ro} label={m.level_names[lv]} />
              </Field>
            ))}
            <Field label={`${m.level_names[2]} – all categories`} hint="Used for any category without its own Level 2 below">
              <People users={m.users} value={m.levels[2] || []} onChange={setLevel(2)} disabled={ro} label="Level 2" />
            </Field>
          </div>
          <Field label="Who keeps this project's register up to date" hint="Compliance managers can always update. Override it per category below.">
            <select value={m.default_updated_by} onChange={(e) => setM({ ...m, default_updated_by: e.target.value })} disabled={ro}>
              {WHO.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </Field>
          <h4 className="cp-sub">Per category</h4>
          {!m.categories.length ? <p className="muted small">No categories yet – add them under <Link to="/admin/compliance-requirements">Masters → Compliance requirements</Link>.</p> : (
            <div className="table-scroll">
              <table className="table no-stack">
                <thead><tr><th>Category</th><th>Level 2 – compliance team</th><th>Who updates</th></tr></thead>
                <tbody>
                  {m.categories.map((c) => (
                    <tr key={c.id} className={c.is_active ? '' : 'is-inactive'}>
                      <td><strong>{c.name}</strong></td>
                      <td><People users={m.users} value={c.level2} onChange={(ids) => setCat(c.id, { level2: ids })} disabled={ro} label={`Level 2 for ${c.name}`} />
                        {!c.level2.length && (m.levels[2] || []).length > 0 && <div className="muted small">Uses the all-categories Level 2</div>}</td>
                      <td>
                        <select value={c.updated_by} onChange={(e) => setCat(c.id, { updated_by: e.target.value })} disabled={ro}>
                          <option value="">As the project ({WHO.find(([v]) => v === m.default_updated_by)?.[1]})</option>
                          {WHO.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                        </select>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
      <Ladder canEdit={!!opts?.masters} notify={notify} />
    </>
  )
}

function Ladder({ canEdit, notify }) {
  const { data, error, reload } = useFetch('/compliance/settings')
  const [s, setS] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (data) setS({ due_window: data.due_window, levels: data.levels.map((l) => ({ ...l, days: l.days.join(', ') })) }) }, [data])
  const setLv = (i, patch) => setS({ ...s, levels: s.levels.map((l, j) => (j === i ? { ...l, ...patch } : l)) })
  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      await api('/compliance/settings', { method: 'PUT', body: s })
      notify('Reminder ladder saved')
      reload()
    } catch (ex) {
      notify(ex.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="card">
      <div className="card-head">
        <div><h3>Reminder ladder</h3><div className="card-sub">The same for every project{data?.updated_by ? ` · last changed by ${data.updated_by}, ${fmtDateTime(data.updated_at)}` : ''}</div></div>
        {canEdit && s && <button className="btn btn-primary" form="ladder-form" disabled={busy}>Save</button>}
      </div>
      <ErrorBox error={error} onRetry={reload} />
      {s && (
        <form id="ladder-form" onSubmit={save}>
          <table className="table no-stack">
            <thead><tr><th>Level</th><th>Days before the expiry date</th><th>After expiry, remind every … days</th></tr></thead>
            <tbody>
              {s.levels.map((l, i) => (
                <tr key={l.level}>
                  <td><strong>{l.name}</strong></td>
                  <td>{canEdit ? <input value={l.days} onChange={(e) => setLv(i, { days: e.target.value })} placeholder="e.g. 45, 30, 15, 0" aria-label={`${l.name} days`} /> : l.days || 'None'}</td>
                  <td>{canEdit ? <input type="number" min="0" value={l.after} onChange={(e) => setLv(i, { after: e.target.value })} aria-label={`${l.name} repeat`} /> : l.after ? `Every ${l.after} days` : 'Off'}
                    {l.level >= 3 && <div className="muted small">Not once a renewal is applied for</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <Field label="'Due for renewal' window (days)" hint="Records expiring within this many days are shown as Due for renewal">
            {canEdit ? <input type="number" min="1" max="365" value={s.due_window} onChange={(e) => setS({ ...s, due_window: e.target.value })} /> : <span>{s.due_window} days</span>}
          </Field>
          <p className="muted small">0 = on the expiry date. Reminders go by email and in the app (or in one daily email for people who chose that). Once a renewal is applied for, the reminders before expiry stop; if the licence then expires, Levels 1 and 2 keep getting the repeat reminders until the new licence is entered.</p>
        </form>
      )}
    </section>
  )
}

/** Upload the escalation matrix from Excel, project-wise: check first (nothing saved), then save every project in one go. */
function MatrixImport({ onClose, onDone, notify }) {
  const [file, setFile] = useState(null)
  const [res, setRes] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const send = async (fl, commit) => {
    setBusy(true)
    setErr('')
    try {
      const fd = new FormData()
      fd.append('file', fl)
      fd.append('commit', commit ? '1' : '0')
      const r = await apiForm('/compliance/escalation/import', fd)
      if (commit && r.saved) {
        notify(`Escalation matrix uploaded: ${r.summary.update} project${r.summary.update === 1 ? '' : 's'} changed`)
        onDone()
        return
      }
      setRes(r)
    } catch (e) {
      setErr(e.message)
      setRes(null)
    } finally {
      setBusy(false)
    }
  }
  const pick = (e) => { const fl = e.target.files?.[0]; e.target.value = ''; if (fl) { setFile(fl); send(fl, false) } }
  const s = res?.summary
  return (
    <Modal wide title="Upload the escalation matrix" onClose={onClose}
      footer={(
        <>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || !s || s.errors > 0 || !s.update} onClick={() => send(file, true)}
            title={s?.errors ? 'Fix the rows with errors and upload the file again' : !s?.update ? 'Nothing changes' : ''}>
            {busy && res ? <span className="spinner spinner-light" /> : <Upload size={15} />} {s?.update ? `Save ${s.update} project${s.update === 1 ? '' : 's'}` : 'Save'}
          </button>
        </>
      )}>
      <p className="muted small" style={{ marginTop: 0 }}>
        Use <strong>Excel template</strong> on this page – one row per person (Project code, Level, Category for Level 2, Username), and the
        <strong> Who updates</strong> sheet. Each sheet <strong>replaces</strong> its part of every project listed on it; projects not listed keep it.
        The file is checked first – nothing is saved until you press Save, and only if every row is correct.
      </p>
      <label className="btn">
        <FileSpreadsheet size={15} /> {file ? 'Choose another file' : 'Choose the Excel file'}
        <input type="file" accept=".xlsx" hidden onChange={pick} />
      </label>
      {file && <span className="muted small" style={{ marginLeft: 10 }}>{file.name}</span>}
      {busy && !res && <Spinner />}
      {err && <Alert type="error">{err}</Alert>}
      {s && (
        <>
          <div className="imp-summary">
            <span className="pill pill-warning">{s.update} will change</span>
            <span className="pill">{s.unchanged} unchanged</span>
            <span className={`pill ${s.errors ? 'pill-critical' : ''}`}>{s.errors} error{s.errors === 1 ? '' : 's'}</span>
            <span className="muted small">{s.projects} project{s.projects === 1 ? '' : 's'} in the file</span>
          </div>
          {res.errors.length > 0 && (
            <>
              <Alert type="error">Nothing will be saved until every row is correct – fix these rows in Excel and choose the file again.</Alert>
              <div className="table-scroll" style={{ maxHeight: 220 }}>
                <table className="table table-compact">
                  <thead><tr><th>Sheet</th><th className="num">Row</th><th>Project</th><th>Problem</th></tr></thead>
                  <tbody>{res.errors.map((e) => (
                    <tr key={`${e.sheet}-${e.row}-${e.message}`}><td>{e.sheet}</td><td className="num">{e.row}</td><td>{e.project || '—'}</td><td className="small text-critical">{e.message}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            </>
          )}
          <div className="table-scroll" style={{ maxHeight: 360 }}>
            <table className="table table-compact">
              <thead><tr><th>Project</th><th>Replaces</th><th>Result</th><th>Changes (before → after)</th></tr></thead>
              <tbody>
                {res.projects.map((p) => (
                  <tr key={p.project}>
                    <td><strong>{p.project}</strong><div className="muted small">{p.name}</div></td>
                    <td className="small">{p.replaces.join(', ')}</td>
                    <td><span className={`pill ${p.result === 'update' ? 'pill-warning' : ''}`}>{p.result === 'update' ? 'Will change' : 'Unchanged'}</span></td>
                    <td className="small">{p.changes.length ? p.changes.map((c) => (
                      <div key={c.what}><strong>{c.what}:</strong> {c.before} → {c.after}</div>
                    )) : <span className="muted">—</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Modal>
  )
}
