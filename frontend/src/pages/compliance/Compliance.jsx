import { Fragment, useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { CheckSquare, ChevronDown, Download, Eye, FileCheck2, FileDown, FileSpreadsheet, Hourglass, Paperclip, Plus, RefreshCw, Search, Trash2, Upload } from 'lucide-react'
import { Alert, Empty, ErrorBox, Field, Kpi, Modal, PageHeader, Spinner } from '../../components/ui'
import { api, apiBlobUrl, apiDownload, apiForm } from '../../lib/api'
import { useApp } from '../../lib/context'
import { downloadCSV, fmtDate, fmtDateTime, todayISO, toISO, fromISO, addDays } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

export const STATE_TONE = { valid: 'pill-good', due: 'pill-warning', expired: 'pill-critical', applied: 'pill-accent', missing: 'pill-critical', na: '' }
const FILTERS = [['', 'All'], ['attention', 'Needs attention'], ['expired', 'Expired'], ['due', 'Due for renewal'], ['applied', 'Renewal applied'],
['missing', 'Not obtained'], ['valid', 'Valid'], ['na', 'Not applicable']]
const VALIDITY = [['', 'Not set'], ['one_time', 'One time'], ['years', 'Years'], ['months', 'Months']]
// same limits as the server (routes/compliance.py: DOC_TYPES, MAX_DOC_BYTES, MAX_DOCS)
const DOC_ACCEPT = '.pdf,.doc,.docx,.xls,.xlsx,.jpg,.jpeg,.png,.webp'
const DOC_EXT = /\.(pdf|docx?|xlsx?|jpe?g|png|webp)$/i
const MAX_DOC_MB = 20
const MAX_DOCS = 20
/** PDFs and photos open in a browser tab; Word / Excel files can only be downloaded. */
const canPreview = (d) => /^(application\/pdf|image\/)/.test(d.content_type || '')
const LEVEL = { 1: 'Level 1 – Unit head', 2: 'Level 2 – Compliance team', 3: 'Level 3 – Segment head', 4: 'Level 4 – Business head' }
const daysText = (n) => (n == null ? '' : n > 1 ? `${n} days left` : n === 1 ? '1 day left' : n === 0 ? 'expires today' : `expired ${-n} day${n === -1 ? '' : 's'} ago`)
/** Expiry from the issue date and validity: issue + N years / months − 1 day. */
export function expiryFrom(issue, kind, n) {
  if (!issue || !n || !['years', 'months'].includes(kind)) return ''
  const d = fromISO(issue)
  const months = kind === 'years' ? Number(n) * 12 : Number(n)
  return toISO(addDays(new Date(d.getFullYear(), d.getMonth() + months, d.getDate()), -1))
}
/** Same day, same step -> one line ("Levels 1, 2, 3 · 45 days before expiry"). */
const groupReminders = (rows) => {
  const out = []
  for (const r of rows) {
    const last = out[out.length - 1]
    if (last && last.date === r.date && last.label === r.label) last.levels.push(r.level)
    else out.push({ key: r.key, date: r.date, label: r.label, levels: [r.level] })
  }
  return out
}
export const statusPill = (r) => <span className={`pill ${STATE_TONE[r.expired && r.state === 'applied' ? 'expired' : r.state] || ''}`}>{r.state_label}</span>

/** Legal compliance register: licences, approvals, NOCs and insurance of each project, with the escalation ladder. */
export default function Compliance() {
  const { notify } = useApp()
  const [sp, setSp] = useSearchParams()
  const { data: opts, error: optErr, reload: reloadOpts } = useFetch('/compliance/options')
  const [f, setF] = useState({ mall_id: sp.get('mall') || '', category_id: '', company_id: '', state: sp.get('state') || '', q: '' })
  const { data, error, loading, reload } = useFetch(opts ? '/compliance/items' : null, f)
  const [form, setForm] = useState(null)
  const [checklist, setChecklist] = useState(false)
  const [importing, setImporting] = useState(false)
  const openId = Number(sp.get('open')) || null
  const setOpen = (id) => { const n = new URLSearchParams(sp); if (id) n.set('open', String(id)); else n.delete('open'); setSp(n) }
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  const k = data?.kpis
  // a KPI card shows only its records (same as the status buttons); clicking it again shows everything
  const pickState = (state) => ({ active: f.state === state, onClick: () => setF((x) => ({ ...x, state: x.state === state ? '' : state })) })
  const single = opts?.malls.length === 1
  const canAdd = !!opts?.malls.some((m) => m.edit_categories.length)
  const mallName = (id) => opts?.malls.find((m) => m.id === Number(id))

  const groups = useMemo(() => {  // project -> category -> rows (rows come sorted that way)
    const out = []
    for (const r of data?.rows || []) {
      let g = out[out.length - 1]
      if (!g || g.mall.id !== r.mall.id) { g = { mall: r.mall, cats: [] }; out.push(g) }
      let c = g.cats[g.cats.length - 1]
      if (!c || c.id !== r.category_id) { c = { id: r.category_id, name: r.category, rows: [] }; g.cats.push(c) }
      c.rows.push(r)
    }
    return out
  }, [data])

  const exportCsv = () => downloadCSV('legal_compliance_register.csv',
    ['Record ID', 'Project', 'Category', 'Particulars', 'Location', 'No.', 'Licence / Registration No.', 'Issuing authority', 'Rules / Act', 'Validity',
      'Issue date', 'Expiry date', 'Status', 'Applied on', 'Application ref.', 'Company', 'Remarks'],
    data.rows.map((r) => [r.id, r.mall.code, r.category, r.particulars, r.location, r.quantity ?? '', r.licence_no, r.authority, r.act, r.validity_label,
    r.issue_date || '', r.expiry_date || '', r.state_label, r.applied_on || '', r.application_ref, r.company, r.remarks]))
  const excel = () => {
    const m = mallName(f.mall_id)
    apiDownload('/compliance/matrix.xlsx', { mall_id: f.mall_id }, `Legal_Requirement_Matrix_${m ? m.code : 'All'}_${todayISO()}.xlsx`)
      .catch((e) => notify(e.message, 'error'))
  }

  const template = (records) => {
    const m = mallName(f.mall_id)
    apiDownload('/compliance/register.xlsx', records ? { records: 1, mall_id: f.mall_id } : {},
      records ? `Legal_Compliance_Register_${m ? m.code : 'All'}_${todayISO()}.xlsx` : 'Legal_Compliance_Register_Template.xlsx')
      .catch((e) => notify(e.message, 'error'))
  }

  if (optErr) return <><PageHeader eyebrow="Legal compliance" title="Legal compliance register" /><ErrorBox error={optErr} onRetry={reloadOpts} /></>
  return (
    <>
      <PageHeader eyebrow="Legal compliance" title="Legal compliance register"
        subtitle="Statutory licences, approvals, NOCs and insurance of each project – status worked out from the expiry dates, reminders up the escalation ladder">
        {opts?.masters && <Link className="btn" to="/compliance/escalation">Escalation matrix</Link>}
        {canAdd && <button className="btn" onClick={() => setChecklist(true)} disabled={!opts.requirements.length}
          title={opts.requirements.length ? 'Add several licences from the requirements master' : 'Add requirements under Masters → Compliance requirements first'}><CheckSquare size={15} /> Add from checklist</button>}
        {canAdd && <button className="btn btn-primary" onClick={() => setForm({ mall_id: f.mall_id ? Number(f.mall_id) : '' })} disabled={!opts.categories.length}><Plus size={15} /> New record</button>}
      </PageHeader>
      {opts && !opts.categories.length && (
        <Alert type="info">No compliance categories yet. {opts.masters ? <>Add them (Fire, Lifts, Insurance, Building clearances …) and their licences under <Link to="/admin/compliance-requirements">Masters → Compliance requirements</Link>.</> : 'Ask a compliance manager to set up the categories and requirements.'}</Alert>
      )}
      {k && (
        <div className="kpi-row">
          <Kpi label="Compliance" value={k.pct == null ? '—' : `${k.pct}%`} status={k.pct == null ? null : k.pct >= 95 ? 'good' : k.pct >= 80 ? 'warning' : 'critical'} hint={`${k.compliant} of ${k.applicable} applicable`} {...pickState('')} />
          <Kpi label="Expired" value={k.expired + k.expired_applied} status={k.expired + k.expired_applied ? 'critical' : null} hint={k.expired_applied ? `${k.expired_applied} with renewal applied` : 'Renew or apply now'} {...pickState('expired')} />
          <Kpi label={`Due in ${data.due_window} days`} value={k.due} status={k.due ? 'warning' : null} {...pickState('due')} />
          <Kpi label="Renewal applied" value={k.applied} hint="Waiting for the authority" {...pickState('applied')} />
          <Kpi label="Not obtained" value={k.missing} status={k.missing ? 'critical' : null} {...pickState('missing')} />
          <Kpi label="Valid" value={k.valid} {...pickState('valid')} />
          <Kpi label="Not applicable" value={k.na} {...pickState('na')} />
        </div>
      )}
      <div className="filter-bar">
        <label className="pp-search"><Search size={15} aria-hidden /><input value={f.q} onChange={set('q')} placeholder="Find licence, number, authority…" /></label>
        {opts && !single && (
          <select value={f.mall_id} onChange={set('mall_id')} aria-label="Project">
            <option value="">All projects</option>
            {opts.malls.map((m) => <option key={m.id} value={m.id}>{m.code} · {m.name}</option>)}
          </select>
        )}
        <select value={f.category_id} onChange={set('category_id')} aria-label="Category">
          <option value="">All categories</option>
          {(opts?.categories || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        {(opts?.companies.length || 0) > 0 && (
          <select value={f.company_id} onChange={set('company_id')} aria-label="Company">
            <option value="">All companies</option>
            {opts.companies.map((c) => <option key={c.id} value={c.id}>{c.code ? `${c.code} · ` : ''}{c.name}</option>)}
          </select>
        )}
        <span className="toolbar-right">
          {opts?.manage && (
            <details className="dl-menu">
              <summary className="btn btn-sm"><FileSpreadsheet size={15} /> Excel template <ChevronDown size={14} aria-hidden /></summary>
              <div className="dl-menu-list" onClick={(e) => e.currentTarget.parentElement.removeAttribute('open')}>
                <button type="button" onClick={() => template(true)}><strong>With existing records</strong><span>{f.mall_id ? mallName(f.mall_id)?.code : 'All your projects'} – edit and upload back (keeps each Record ID)</span></button>
                <button type="button" onClick={() => template(false)}><strong>Blank template</strong><span>To add new records</span></button>
              </div>
            </details>
          )}
          {opts?.manage && <button className="btn btn-sm" onClick={() => setImporting(true)}><Upload size={15} /> Upload register</button>}
          <button className="btn btn-sm" onClick={excel} disabled={!data}><FileDown size={15} /> Legal requirement matrix</button>
          <button className="btn btn-sm" onClick={exportCsv} disabled={!data?.rows.length}><Download size={15} /> CSV</button>
        </span>
      </div>
      <div className="seg seg-wrap" role="group" aria-label="Status">
        {FILTERS.map(([v, l]) => <button key={v} className={f.state === v ? 'active' : ''} onClick={() => setF((x) => ({ ...x, state: v }))}>{l}</button>)}
      </div>
      <ErrorBox error={error} onRetry={reload} />
      {(loading && !data) || !opts ? <Spinner /> : null}
      {data && (
        <div className={`card ${loading ? 'is-loading' : ''}`}>
          {!data.rows.length ? (
            <Empty icon={FileCheck2} title="No records match">
              {canAdd ? 'Use “Add from checklist” to add the licences each project needs, or “New record” for one.' : 'Nothing to show for these filters.'}
            </Empty>
          ) : (
            <div className="table-scroll">
              <table className="table rn-table cp-table">
                <thead><tr><th className="num" title="Record ID – use it in the Excel upload to update this record">ID</th><th>Particulars</th><th className="num">No.</th><th>Licence / Reg. no.</th><th>Issuing authority</th><th>Validity</th><th>Expiry</th><th>Status</th><th>Company</th></tr></thead>
                <tbody>
                  {groups.map((g) => (
                    <Fragment key={g.mall.id}>
                      {!single && <tr className="cp-mall-row"><td colSpan={9}>{g.mall.code} · {g.mall.name}</td></tr>}
                      {g.cats.map((c) => (
                        <Fragment key={c.id}>
                          <tr className="cp-cat-row"><td colSpan={9}>{c.name} <span className="muted small">({c.rows.length})</span></td></tr>
                          {c.rows.map((r) => (
                            <tr key={r.id} className={`rn-row ${r.state === 'na' ? 'is-inactive' : ''}`} onClick={() => setOpen(r.id)}>
                              <td className="num muted small cp-id">{r.id}</td>
                              <td><strong>{r.particulars}</strong>{r.location && <div className="muted small">{r.location}</div>}</td>
                              <td className="num">{r.quantity ?? ''}</td>
                              <td>{r.licence_no || <span className="muted">—</span>}</td>
                              <td>{r.authority || <span className="muted">—</span>}</td>
                              <td className="nowrap">{r.validity_label || <span className="muted">—</span>}</td>
                              <td className="nowrap">{r.expiry_date ? fmtDate(r.expiry_date) : <span className="muted">{r.validity === 'one_time' ? 'One time' : '—'}</span>}
                                {r.expiry_date && ['valid', 'due', 'expired', 'applied'].includes(r.state) && <div className={`small ${r.days_left <= data.due_window ? 'text-critical' : 'muted'}`}>{daysText(r.days_left)}</div>}</td>
                              <td>{statusPill(r)}{r.state === 'applied' && r.applied_on && <div className="muted small"><Hourglass size={12} /> since {fmtDate(r.applied_on)}</div>}</td>
                              <td>{r.company_code || r.company || <span className="muted">—</span>}</td>
                            </tr>
                          ))}
                        </Fragment>
                      ))}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
      {openId && opts && <ItemDetail id={openId} opts={opts} onClose={() => setOpen(null)} notify={notify}
        onEdit={(it) => { setOpen(null); setForm(it) }} onChanged={reload} />}
      {form && opts && <ItemForm initial={form} opts={opts} onClose={() => setForm(null)} notify={notify}
        onSaved={(it) => { setForm(null); reload(); setOpen(it.id) }} />}
      {importing && <ImportModal onClose={() => setImporting(false)} notify={notify} onDone={() => { setImporting(false); reload() }} />}
      {checklist && opts && <ChecklistModal opts={opts} mallId={f.mall_id || (single ? opts.malls[0].id : '')} onClose={() => setChecklist(false)}
        onDone={(msg) => { setChecklist(false); notify(msg); reload() }} />}
    </>
  )
}

// --------------------------------------------------------------------------- create / edit
function ItemForm({ initial, opts, onClose, onSaved, notify }) {
  const editing = !!initial.id
  const editable = opts.malls.filter((m) => m.edit_categories.length || m.id === initial.mall_id)
  const [c, setC] = useState(() => ({
    mall_id: initial.mall_id || (editable.length === 1 ? editable[0].id : ''), category_id: initial.category_id || '',
    requirement_id: initial.requirement_id || '', particulars: initial.particulars || '', location: initial.location || '',
    quantity: initial.quantity ?? '', company_id: initial.company_id || '', licence_no: initial.licence_no || '',
    authority: initial.authority || '', act: initial.act || '', validity: initial.validity || '', validity_n: initial.validity_n ?? '',
    issue_date: initial.issue_date || '', expiry_date: initial.expiry_date || '', stage: initial.stage || 'obtained',
    applied_on: initial.applied_on || '', application_ref: initial.application_ref || '', remarks: initial.remarks || '',
  }))
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [files, setFiles] = useState([])   // licence copy & documents, uploaded right after the record is saved
  const haveDocs = initial.documents?.length || 0
  const set = (key) => (e) => setC({ ...c, [key]: e.target.value })
  const mall = opts.malls.find((m) => m.id === Number(c.mall_id))
  const cats = opts.categories.filter((x) => (x.is_active || x.id === Number(c.category_id)) && (!mall || mall.edit_categories.includes(x.id) || x.id === initial.category_id))
  const reqs = opts.requirements.filter((r) => r.category_id === Number(c.category_id) && (r.is_active || r.id === Number(c.requirement_id)))
  const pickReq = (e) => {
    const r = opts.requirements.find((x) => x.id === Number(e.target.value))
    setC({
      ...c, requirement_id: e.target.value, ...(r ? {
        particulars: r.name, authority: c.authority || r.authority, act: c.act || r.act,
        validity: r.validity || c.validity, validity_n: r.validity_n ?? c.validity_n
      } : {})
    })
  }
  const suggested = expiryFrom(c.issue_date, c.validity, c.validity_n)
  const needsExpiry = ['obtained', 'applied'].includes(c.stage) && c.validity !== 'one_time'

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      const body = { ...c, requirement_id: c.requirement_id || null, company_id: c.company_id || null }
      let r = editing ? await api(`/compliance/items/${initial.id}`, { method: 'PUT', body }) : await api('/compliance/items', { method: 'POST', body })
      const done = editing ? 'Record updated' : 'Record added'
      if (files.length) {
        const fd = new FormData()
        files.forEach((f) => fd.append('files', f))
        try {
          r = (await apiForm(`/compliance/items/${r.id}/documents`, fd)).item || r
          notify(`${done} · ${files.length} document${files.length > 1 ? 's' : ''} uploaded`)
        } catch (ex) {
          notify(`${done}, but the documents were not uploaded: ${ex.message} – upload them from the record`, 'error')
        }
      } else {
        notify(done)
      }
      onSaved(r)
    } catch (ex) {
      setErr(ex.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal wide title={editing ? `Edit – ${initial.particulars}` : 'New compliance record'} onClose={onClose}
      footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary" form="cp-form" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button></>}>
      <form id="cp-form" className="rn-form" onSubmit={save}>
        {err && <Alert type="error">{err}</Alert>}
        <fieldset>
          <legend>Licence / approval</legend>
          <div className="grid-2">
            <Field label="Project">
              {editing || editable.length === 1 ? <div className="rn-unit-fixed">{(mall || editable[0])?.code} · {(mall || editable[0])?.name}</div> : (
                <select value={c.mall_id} onChange={(e) => setC({ ...c, mall_id: Number(e.target.value) || '', category_id: '' })} required>
                  <option value="">Choose the project…</option>
                  {editable.map((m) => <option key={m.id} value={m.id}>{m.code} · {m.name}</option>)}
                </select>
              )}
            </Field>
            <Field label="Company" hint="Masters → Companies">
              <select value={c.company_id} onChange={set('company_id')}>
                <option value="">Not set</option>
                {opts.companies.filter((x) => x.is_active || x.id === Number(c.company_id)).map((x) => <option key={x.id} value={x.id}>{x.code ? `${x.code} · ` : ''}{x.name}</option>)}
              </select>
            </Field>
            <Field label="Category" hint={mall && !mall.edit_categories.length ? 'You cannot add records for this project' : undefined}>
              <select value={c.category_id} onChange={(e) => setC({ ...c, category_id: e.target.value, requirement_id: '' })} required>
                <option value="">Choose…</option>
                {cats.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </select>
            </Field>
            <Field label="From the requirements master" hint="Fills in the name, authority, act and validity">
              <select value={c.requirement_id} onChange={pickReq} disabled={!c.category_id}>
                <option value="">— none (type it below) —</option>
                {reqs.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            </Field>
            <Field label="Particulars"><input value={c.particulars} onChange={set('particulars')} required maxLength={200} placeholder="e.g. Fire licence, Lift licence, Public liability insurance" /></Field>
            <div className="grid-2">
              <Field label="Location / block"><input value={c.location} onChange={set('location')} maxLength={160} placeholder="e.g. Block A, Lift 3" /></Field>
              <Field label="No."><input type="number" min="0" value={c.quantity} onChange={set('quantity')} placeholder="e.g. 3" /></Field>
            </div>
            <Field label="Licence / registration no."><input value={c.licence_no} onChange={set('licence_no')} maxLength={120} /></Field>
            <Field label="Issuing authority"><input value={c.authority} onChange={set('authority')} maxLength={160} /></Field>
            <Field label="Rules / Act"><input value={c.act} onChange={set('act')} maxLength={255} /></Field>
            <Field label="Validity">
              <div className="cp-validity">
                <select value={c.validity} onChange={set('validity')}>{VALIDITY.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                {['years', 'months'].includes(c.validity) && <input type="number" min="1" value={c.validity_n} onChange={set('validity_n')} aria-label="Number of years / months" required />}
              </div>
            </Field>
          </div>
        </fieldset>
        <fieldset>
          <legend>Dates &amp; status</legend>
          <div className="grid-4">
            <Field label="Status">
              <select value={c.stage} onChange={set('stage')}>
                {opts.stages.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
              </select>
            </Field>
            <Field label="Issue date"><input type="date" value={c.issue_date} onChange={set('issue_date')} /></Field>
            <Field label="Expiry date" hint={suggested && suggested !== c.expiry_date ? <button type="button" className="link-btn" onClick={() => setC({ ...c, expiry_date: suggested })}>Use {fmtDate(suggested)} (from validity)</button> : needsExpiry ? 'Needed for reminders' : undefined}>
              <input type="date" value={c.expiry_date} onChange={set('expiry_date')} required={needsExpiry} />
            </Field>
            {c.stage === 'applied' && <Field label="Renewal applied on"><input type="date" value={c.applied_on} onChange={set('applied_on')} max={todayISO()} /></Field>}
          </div>
          {c.stage === 'applied' && <Field label="Application / reference no."><input value={c.application_ref} onChange={set('application_ref')} maxLength={120} /></Field>}
          <Field label="Remarks" hint={c.stage === 'not_applicable' ? 'Say why it is not applicable' : undefined}>
            <textarea rows={2} value={c.remarks} onChange={set('remarks')} required={c.stage === 'not_applicable'} />
          </Field>
          <p className="muted small">The status shown in the register is worked out from these: Valid, Due for renewal (within {opts.due_window} days), Expired, Renewal applied, Not obtained or Not applicable.</p>
        </fieldset>
        <fieldset className="rn-docs">
          <legend><Paperclip size={14} /> Licence copy &amp; documents</legend>
          {editing && haveDocs > 0 && <p className="muted small">{haveDocs} document{haveDocs > 1 ? 's' : ''} already kept with this record (open the record to see or delete them).</p>}
          <DocPicker files={files} setFiles={setFiles} existing={haveDocs} busy={busy} onError={setErr} />
        </fieldset>
      </form>
    </Modal>
  )
}

/** Files chosen in a form, uploaded after it is saved: list (with remove) + "Choose files". Same checks as the server.
 *  `existing` = documents the record already keeps (counted against the 20-per-record limit). */
function DocPicker({ files, setFiles, existing = 0, busy, onError }) {
  const pick = (e) => {
    const picked = [...(e.target.files || [])]
    e.target.value = ''
    const bad = []
    const next = [...files]
    for (const f of picked) {
      if (!DOC_EXT.test(f.name)) bad.push(`${f.name}: only PDF, Word, Excel or image (JPEG / PNG / WEBP) files`)
      else if (f.size > MAX_DOC_MB * 1048576) bad.push(`${f.name}: larger than ${MAX_DOC_MB} MB`)
      else if (!next.some((x) => x.name === f.name && x.size === f.size)) next.push(f)
    }
    if (existing + next.length > MAX_DOCS) bad.push(`A record can have at most ${MAX_DOCS} documents${existing ? ` (it has ${existing})` : ''}`)
    onError(bad.join(' · '))
    setFiles(next.slice(0, Math.max(0, MAX_DOCS - existing)))
  }
  // a chosen file is still on this computer: open it straight in a new tab (nothing is uploaded)
  const previewable = (f) => /^(application\/pdf|image\/)/.test(f.type || '') || /\.(pdf|jpe?g|png|webp)$/i.test(f.name)
  const preview = (f) => {
    const type = f.type || (/\.pdf$/i.test(f.name) ? 'application/pdf' : /\.png$/i.test(f.name) ? 'image/png' : /\.webp$/i.test(f.name) ? 'image/webp' : 'image/jpeg')
    const url = URL.createObjectURL(f.type ? f : new Blob([f], { type }))
    window.open(url, '_blank')
    setTimeout(() => URL.revokeObjectURL(url), 10 * 60 * 1000)
  }
  return (
    <>
      {files.length > 0 && (
        <ul className="rn-list">
          {files.map((f, i) => (
            <li key={`${f.name}-${f.size}`}>
              {previewable(f) ? <button type="button" className="proj-link" onClick={() => preview(f)} title="Preview in a new tab">{f.name}</button> : <span>{f.name}</span>}
              <span className="muted small"> · {f.size >= 1048576 ? `${(f.size / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(f.size / 1024))} KB`}</span>
              {previewable(f) && <span className="rn-doc-actions"><button type="button" className="btn btn-sm" onClick={() => preview(f)}><Eye size={14} /> Preview</button></span>}
              <button type="button" className="icon-btn rn-doc-del" aria-label={`Remove ${f.name}`} disabled={busy}
                onClick={() => setFiles(files.filter((_, j) => j !== i))}><Trash2 size={14} /></button>
            </li>
          ))}
        </ul>
      )}
      <label className="btn btn-sm rn-upload" style={{ alignSelf: 'flex-start', width: 'fit-content' }}>
        <Upload size={14} /> {files.length ? 'Add more files' : 'Choose files'}
        <input type="file" multiple accept={DOC_ACCEPT} onChange={pick} hidden disabled={busy} />
      </label>
      <span className="muted small"> PDF, Word, Excel or photos · up to {MAX_DOC_MB} MB each · uploaded when you press Save</span>
    </>
  )
}

// --------------------------------------------------------------------------- detail
function ItemDetail({ id, onClose, onEdit, onChanged, notify }) {
  const [v, setV] = useState(0)
  const { data: it, error } = useFetch(`/compliance/items/${id}`, { v })
  const [modal, setModal] = useState(null)   // renew | applied
  const [busy, setBusy] = useState(false)
  const refresh = () => { setV((x) => x + 1); onChanged() }
  const act = async (fn, after) => {
    setBusy(true)
    try {
      const r = await fn()
      notify(r.message)
      after?.()
      refresh()
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  const remove = () => window.confirm(`Delete "${it.particulars}" and its history? Use status "Not applicable" instead to keep the record.`)
    && act(() => api(`/compliance/items/${id}`, { method: 'DELETE' }), onClose)
  const upload = (e) => {
    const files = [...(e.target.files || [])]
    e.target.value = ''
    if (!files.length) return
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    act(() => apiForm(`/compliance/items/${id}/documents`, fd))
  }
  const download = (d) => apiDownload(`/compliance/documents/${d.id}`, {}, d.name).catch((err) => notify(err.message, 'error'))
  // PDF / photo in a new browser tab. The tab is opened at the click (so pop-up blockers allow it), then shown the file.
  const preview = async (d) => {
    const w = window.open('', '_blank')
    try { w.document.title = d.name; w.document.body.style.font = '15px system-ui, sans-serif'; w.document.body.textContent = `Opening ${d.name}…` } catch { /* tab not reachable */ }
    try {
      const url = await apiBlobUrl(`/compliance/documents/${d.id}?inline=1`)
      if (w && !w.closed) w.location.href = url
      else window.open(url, '_blank')
      setTimeout(() => URL.revokeObjectURL(url), 10 * 60 * 1000)
    } catch (err) {
      if (w && !w.closed) w.close()
      notify(err.message, 'error')
    }
  }

  if (modal === 'renew' && it) return <RenewModal it={it} onClose={() => setModal(null)} onDone={() => { setModal(null); refresh() }} notify={notify} />
  if (modal === 'applied' && it) return <AppliedModal it={it} onClose={() => setModal(null)} onDone={() => { setModal(null); refresh() }} notify={notify} />
  const edit = it?.can_edit
  return (
    <Modal wide title={it ? `${it.particulars}${it.location ? ` – ${it.location}` : ''} · Record ID ${it.id}` : 'Record'} onClose={onClose}
      footer={it && (
        <>
          {it.can_delete && <button className="btn btn-danger-ghost" onClick={remove} disabled={busy}>Delete</button>}
          {edit && <button className="btn" onClick={() => onEdit(it)}>Edit</button>}
          {edit && ['obtained', 'not_obtained'].includes(it.stage) && <button className="btn" onClick={() => setModal('applied')}><Hourglass size={15} /> Renewal applied</button>}
          {edit && it.stage !== 'not_applicable' && <button className="btn btn-primary" onClick={() => setModal('renew')}><RefreshCw size={15} /> {it.stage === 'not_obtained' ? 'Licence obtained' : 'Renewed'}</button>}
        </>
      )}>
      <ErrorBox error={error} />
      {!it && !error && <Spinner />}
      {it && (
        <div className="rn-detail">
          <div className="rn-head">
            {statusPill(it)}
            <span className="muted">{it.category} · {it.mall.code} · {it.mall.name}</span>
            {it.expiry_date && ['valid', 'due', 'expired', 'applied'].includes(it.state) && <strong className={it.days_left <= 45 ? 'text-critical' : ''}>{daysText(it.days_left)}</strong>}
          </div>
          {it.state === 'applied' && <Alert type="info">Renewal applied{it.applied_on ? ` on ${fmtDate(it.applied_on)}` : ''}{it.application_ref ? ` (ref. ${it.application_ref})` : ''}. Press “Renewed” once the new licence is issued.</Alert>}
          {!edit && <p className="muted small">Updated by {{ l1: 'Level 1 (unit head)', l2: 'Level 2 (compliance team)', both: 'Level 1 or Level 2' }[it.updated_by_rule]} of this project, or a compliance manager.</p>}
          <dl className="rn-facts">
            <div><dt>Licence / reg. no.</dt><dd>{it.licence_no || '—'}</dd></div>
            <div><dt>Issuing authority</dt><dd>{it.authority || '—'}</dd></div>
            <div><dt>Rules / Act</dt><dd>{it.act || '—'}</dd></div>
            <div><dt>Validity</dt><dd>{it.validity_label || '—'}</dd></div>
            <div><dt>Issued</dt><dd>{it.issue_date ? fmtDate(it.issue_date) : '—'}</dd></div>
            <div><dt>Expiry</dt><dd>{it.expiry_date ? <strong>{fmtDate(it.expiry_date)}</strong> : it.validity === 'one_time' ? 'One time' : '—'}</dd></div>
            <div><dt>No.</dt><dd>{it.quantity ?? '—'}</dd></div>
            <div><dt>Company</dt><dd>{it.company || '—'}</dd></div>
          </dl>
          {it.remarks && <div className="rn-terms"><h4>Remarks</h4><p style={{ whiteSpace: 'pre-line' }}>{it.remarks}</p></div>}
          <section className="rn-docs">
            <h4><Paperclip size={14} /> Licence copy &amp; documents ({it.documents.length})</h4>
            {it.documents.length > 0 && (
              <ul className="rn-list">
                {it.documents.map((d) => (
                  <li key={d.id}>
                    <button type="button" className="proj-link" onClick={() => (canPreview(d) ? preview(d) : download(d))}
                      title={canPreview(d) ? 'Preview in a new tab' : 'Download'}>{d.name}</button>
                    <span className="muted small"> · {d.size >= 1048576 ? `${(d.size / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(d.size / 1024))} KB`} · {d.uploaded_by} · {fmtDateTime(d.uploaded_at)}{d.note ? ` · ${d.note}` : ''}</span>
                    <span className="rn-doc-actions">
                      {canPreview(d) && <button type="button" className="btn btn-sm" onClick={() => preview(d)}><Eye size={14} /> Preview</button>}
                      <button type="button" className="btn btn-sm" onClick={() => download(d)}><Download size={14} /> Download</button>
                    </span>
                    {edit && <button type="button" className="icon-btn rn-doc-del" aria-label={`Delete ${d.name}`} disabled={busy}
                      onClick={() => window.confirm(`Delete ${d.name}?`) && act(() => api(`/compliance/documents/${d.id}`, { method: 'DELETE' }))}><Trash2 size={14} /></button>}
                  </li>
                ))}
              </ul>
            )}
            {edit && (
              <label className="btn btn-sm rn-upload">
                <Upload size={14} /> Upload documents
                <input type="file" multiple accept=".pdf,.doc,.docx,.xls,.xlsx,.jpg,.jpeg,.png,.webp" onChange={upload} hidden />
              </label>
            )}
            {!it.documents.length && !edit && <p className="muted small">No documents.</p>}
            {edit && <span className="muted small"> PDF, Word, Excel or photos · up to 20 MB each</span>}
          </section>
          <section>
            <h4>Escalation ladder</h4>
            <ul className="rn-list cp-ladder">
              {[1, 2, 3, 4].map((lv) => <li key={lv}><span className="muted small">{LEVEL[lv]}:</span> {it.people[lv]?.length ? it.people[lv].join(', ') : <span className="muted">nobody set{lv <= 2 ? ' (goes to the compliance managers)' : ''}</span>}</li>)}
            </ul>
          </section>
          <div className="grid-2 rn-cols">
            <section>
              <h4>Next reminders</h4>
              {!it.upcoming_reminders.length ? <p className="muted small">None planned{it.state === 'applied' ? ' – a renewal has been applied for' : !it.expiry_date ? ' – no expiry date' : ''}.</p> : (
                <ul className="rn-list">{groupReminders(it.upcoming_reminders).map((r) => <li key={r.key}><strong>{fmtDate(r.date)}</strong> · Level{r.levels.length > 1 ? 's' : ''} {r.levels.join(', ')} · {r.label}</li>)}</ul>
              )}
            </section>
            <section>
              <h4>Sent reminders</h4>
              {!it.sent_reminders.length ? <p className="muted small">None yet.</p> : (
                <ul className="rn-list">{it.sent_reminders.map((s, i) => (
                  <li key={i} className={`rn-sent is-${s.status}`}><strong>{fmtDate(s.date)}</strong> · Level {s.level} · {s.status === 'skipped' ? 'skipped (already past when the record was entered)' : s.status === 'nobody' ? s.error : s.subject}
                    {s.recipients && <div className="muted small">To {s.recipients}{s.error ? ` · ${s.error}` : ''}</div>}</li>
                ))}</ul>
              )}
            </section>
          </div>
          {it.history.length > 0 && (
            <section>
              <h4>Earlier licences</h4>
              <ul className="rn-list">
                {it.history.map((h, i) => <li key={i}>{h.licence_no || 'No number'} · {h.issue_date ? fmtDate(h.issue_date) : '—'} → {h.expiry_date ? fmtDate(h.expiry_date) : '—'}<span className="muted small"> · renewed {fmtDateTime(h.renewed_at)}{h.renewed_by ? ` by ${h.renewed_by}` : ''}{h.note ? ` · ${h.note}` : ''}</span></li>)}
              </ul>
            </section>
          )}
          <p className="muted small">Added by {it.created_by || '—'} · {fmtDateTime(it.created_at)} · last updated by {it.updated_by || '—'} · {fmtDateTime(it.updated_at)}</p>
        </div>
      )}
    </Modal>
  )
}

function RenewModal({ it, onClose, onDone, notify }) {
  const [r, setR] = useState({ licence_no: it.licence_no, issue_date: todayISO(), expiry_date: '', note: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [files, setFiles] = useState([])   // the new licence copy: replaces the record's current documents
  const current = it.documents?.length || 0
  const suggested = expiryFrom(r.issue_date, it.validity, it.validity_n)
  useEffect(() => { if (suggested && !r.expiry_date) setR((x) => ({ ...x, expiry_date: suggested })) }, [suggested]) // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k) => (e) => setR({ ...r, [k]: e.target.value })
  const save = async (e) => {
    e.preventDefault()
    if (files.length && current && !window.confirm(`The ${current} document${current > 1 ? 's' : ''} now on this record will be deleted permanently and replaced by the ${files.length} new one${files.length > 1 ? 's' : ''}. Continue?`)) return
    setBusy(true)
    setErr('')
    try {
      const msg = (await api(`/compliance/items/${it.id}/renew`, { method: 'POST', body: r })).message
      if (files.length) {
        const fd = new FormData()
        files.forEach((f) => fd.append('files', f))
        fd.append('replace', '1')
        try {
          const up = await apiForm(`/compliance/items/${it.id}/documents`, fd)
          notify(`${msg} · ${files.length} document${files.length > 1 ? 's' : ''} uploaded${up.replaced ? `, ${up.replaced} earlier deleted` : ''}`)
        } catch (ex) {
          notify(`${msg}, but the new documents were not uploaded (the earlier ones are kept): ${ex.message} – upload them from the record`, 'error')
        }
      } else {
        notify(msg)
      }
      onDone()
    } catch (ex) {
      setErr(ex.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title={`${it.stage === 'not_obtained' ? 'Licence obtained' : 'Renewed'} – ${it.particulars}`} onClose={onClose}
      footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary" form="renew-form" disabled={busy}>Save</button></>}>
      <form id="renew-form" className="form-stack" onSubmit={save}>
        {err && <Alert type="error">{err}</Alert>}
        {it.expiry_date && <p className="muted small">The current licence (expiry {fmtDate(it.expiry_date)}) is kept under “Earlier licences”; reminders restart for the new expiry date.</p>}
        <div className="grid-2">
          <Field label="Licence / registration no."><input value={r.licence_no} onChange={set('licence_no')} /></Field>
          <Field label="Issue date"><input type="date" value={r.issue_date} onChange={set('issue_date')} /></Field>
          <Field label="New expiry date" hint={it.validity_label ? `Validity: ${it.validity_label}` : undefined}>
            <input type="date" value={r.expiry_date} onChange={set('expiry_date')} required={it.validity !== 'one_time'} />
          </Field>
          <Field label="Note"><input value={r.note} onChange={set('note')} placeholder="optional" /></Field>
        </div>
        <fieldset className="rn-docs">
          <legend><Paperclip size={14} /> New licence copy &amp; documents</legend>
          {current > 0 && (files.length
            ? <Alert type="warning">These replace the {current} document{current > 1 ? 's' : ''} now on the record ({it.documents.map((d) => d.name).join(', ')}) – those will be deleted permanently.</Alert>
            : <p className="muted small">The record has {current} document{current > 1 ? 's' : ''}. Attach the new licence copy here and they are replaced by it; attach nothing and they stay.</p>)}
          <DocPicker files={files} setFiles={setFiles} busy={busy} onError={setErr} />
        </fieldset>
      </form>
    </Modal>
  )
}

function AppliedModal({ it, onClose, onDone, notify }) {
  const [r, setR] = useState({ applied_on: todayISO(), application_ref: '', note: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const set = (k) => (e) => setR({ ...r, [k]: e.target.value })
  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      notify((await api(`/compliance/items/${it.id}/applied`, { method: 'POST', body: r })).message)
      onDone()
    } catch (ex) {
      setErr(ex.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title={`Renewal applied – ${it.particulars}`} onClose={onClose}
      footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary" form="applied-form" disabled={busy}>Save</button></>}>
      <form id="applied-form" className="form-stack" onSubmit={save}>
        {err && <Alert type="error">{err}</Alert>}
        <p className="muted small">The reminders before the expiry date stop. If the licence expires before the new one arrives, Levels 1 and 2 keep getting reminders until you press “Renewed”.</p>
        <div className="grid-2">
          <Field label="Applied on"><input type="date" value={r.applied_on} onChange={set('applied_on')} max={todayISO()} required /></Field>
          <Field label="Application / reference no."><input value={r.application_ref} onChange={set('application_ref')} maxLength={120} /></Field>
        </div>
        <Field label="Note (added to the remarks)"><input value={r.note} onChange={set('note')} placeholder="e.g. Inspection due next week" /></Field>
      </form>
    </Modal>
  )
}

// --------------------------------------------------------------------------- add from checklist
function ChecklistModal({ opts, mallId, onClose, onDone }) {
  const editable = opts.malls.filter((m) => m.edit_categories.length)
  const [mid, setMid] = useState(mallId && editable.some((m) => m.id === Number(mallId)) ? Number(mallId) : editable.length === 1 ? editable[0].id : '')
  const [company, setCompany] = useState('')
  const [pick, setPick] = useState({})   // requirement id -> { count, location }
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const { data: have } = useFetch(mid ? '/compliance/items' : null, { mall_id: mid })
  const mall = opts.malls.find((m) => m.id === Number(mid))
  const count = useMemo(() => {
    const out = {}
    for (const r of have?.rows || []) if (r.requirement_id) out[r.requirement_id] = (out[r.requirement_id] || 0) + 1
    return out
  }, [have])
  const cats = opts.categories.filter((c) => c.is_active && mall?.edit_categories.includes(c.id))
    .map((c) => [c, opts.requirements.filter((r) => r.category_id === c.id && r.is_active)]).filter(([, rs]) => rs.length)
  const toggle = (id) => setPick((p) => { const n = { ...p }; if (n[id]) delete n[id]; else n[id] = { count: 1, location: '' }; return n })
  const setLine = (id, patch) => setPick((p) => ({ ...p, [id]: { ...p[id], ...patch } }))
  const chosen = Object.keys(pick).length
  const save = async () => {
    setBusy(true)
    setErr('')
    try {
      const r = await api('/compliance/items/from-checklist', {
        method: 'POST', body: {
          mall_id: mid, company_id: company || null,
          items: Object.entries(pick).map(([id, x]) => ({ requirement_id: Number(id), count: Number(x.count) || 1, location: x.location }))
        }
      })
      onDone(r.message)
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal wide title="Add licences from the checklist" onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary" onClick={save} disabled={busy || !chosen || !mid}>Add {chosen || ''} licence{chosen === 1 ? '' : 's'}</button></>}>
      {err && <Alert type="error">{err}</Alert>}
      <div className="grid-2">
        <Field label="Project">
          {editable.length === 1 ? <div className="rn-unit-fixed">{editable[0].code} · {editable[0].name}</div> : (
            <select value={mid} onChange={(e) => { setMid(Number(e.target.value) || ''); setPick({}) }}>
              <option value="">Choose the project…</option>
              {editable.map((m) => <option key={m.id} value={m.id}>{m.code} · {m.name}</option>)}
            </select>
          )}
        </Field>
        <Field label="Company">
          <select value={company} onChange={(e) => setCompany(e.target.value)}>
            <option value="">Not set</option>
            {opts.companies.filter((x) => x.is_active).map((x) => <option key={x.id} value={x.id}>{x.code ? `${x.code} · ` : ''}{x.name}</option>)}
          </select>
        </Field>
      </div>
      <p className="muted small">Tick what this project needs. Each one is added as “Not obtained” – open it to fill in the licence number and dates. For several of the same (e.g. one licence per lift) set how many; they are numbered after the location.</p>
      {mid && !cats.length && <Alert type="info">No requirements you can add for this project.</Alert>}
      {cats.map(([c, rs]) => (
        <fieldset key={c.id} className="cp-check-group">
          <legend>{c.name}</legend>
          {rs.map((r) => (
            <div key={r.id} className={`cp-check-line ${pick[r.id] ? 'on' : ''}`}>
              <label className="check"><input type="checkbox" checked={!!pick[r.id]} onChange={() => toggle(r.id)} /> {r.name}
                <span className="muted small"> {[r.authority, r.validity_label].filter(Boolean).join(' · ')}{count[r.id] ? ` · already ${count[r.id]} in the register` : ''}</span></label>
              {pick[r.id] && (
                <span className="cp-check-extra">
                  <input type="number" min="1" max="50" value={pick[r.id].count} onChange={(e) => setLine(r.id, { count: e.target.value })} aria-label="How many" title="How many records" />
                  <input value={pick[r.id].location} onChange={(e) => setLine(r.id, { location: e.target.value })} placeholder="Location (optional)" maxLength={150} />
                </span>
              )}
            </div>
          ))}
        </fieldset>
      ))}
    </Modal>
  )
}

const RESULT = { new: ['New', 'pill-accent'], update: ['Will update', 'pill-warning'], unchanged: ['Unchanged', ''], error: ['Error', 'pill-critical'] }
/** Upload the register from the Excel template: check first (nothing saved), then save every row in one go. */
function ImportModal({ onClose, onDone, notify }) {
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
      const r = await apiForm('/compliance/register/import', fd)
      if (commit && r.committed) {
        notify(`Register uploaded: ${r.summary.new} added, ${r.summary.update} updated`)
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
  const todo = s ? s.new + s.update : 0
  const rows = res ? [...res.rows].sort((a, b) => (a.result === 'error' ? 0 : 1) - (b.result === 'error' ? 0 : 1) || a.row - b.row) : []
  return (
    <Modal wide title="Upload the compliance register" onClose={onClose}
      footer={(
        <>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || !s || s.error > 0 || !todo} onClick={() => send(file, true)}
            title={s?.error ? 'Fix the rows with errors and upload the file again' : !todo ? 'Nothing to add or update' : ''}>
            {busy && res ? <span className="spinner spinner-light" /> : <Upload size={15} />} {todo ? `Save ${todo} record${todo === 1 ? '' : 's'}` : 'Save'}
          </button>
        </>
      )}>
      <p className="muted small" style={{ marginTop: 0 }}>
        Use <strong>Excel template</strong> on this page. A row with a <strong>Record ID</strong> updates that record (the ID is in the register's ID column);
        a row with a blank Record ID is added as a <strong>new</strong> record. Unknown projects, companies or categories are rejected. The file is checked first – nothing is saved until you press Save, and only if every row is correct.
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
            <span className="pill pill-accent">{s.new} new</span>
            <span className="pill pill-warning">{s.update} will update</span>
            <span className="pill">{s.unchanged} unchanged</span>
            <span className={`pill ${s.error ? 'pill-critical' : ''}`}>{s.error} error{s.error === 1 ? '' : 's'}</span>
            <span className="muted small">{s.total} row{s.total === 1 ? '' : 's'} read</span>
          </div>
          {s.error > 0 && <Alert type="error">Nothing will be saved until every row is correct – fix the rows marked Error in Excel and choose the file again.</Alert>}
          <div className="table-scroll" style={{ maxHeight: 360 }}>
            <table className="table table-compact">
              <thead><tr><th className="num">Row</th><th className="num">Record ID</th><th>Project</th><th>Particulars</th><th>Result</th><th>Details</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.row}>
                    <td className="num">{r.row}</td>
                    <td className="num">{r.id || <span className="muted">new</span>}</td>
                    <td>{r.project || '—'}</td>
                    <td>{r.particulars || '—'}{r.location && <div className="muted small">{r.location}</div>}</td>
                    <td><span className={`pill ${RESULT[r.result]?.[1] || ''}`}>{RESULT[r.result]?.[0] || r.result}</span></td>
                    <td className="small">{r.messages.map((m) => <div key={m} className="text-critical">{m}</div>)}{r.changes.map((c) => <div key={c}>{c}</div>)}</td>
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
