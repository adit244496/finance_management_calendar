import { useMemo, useRef, useState } from 'react'
import { ArrowRight, BookOpen, Download, FileDown, KeyRound, RefreshCw, Table2, UploadCloud } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { Alert, ErrorBox, PageHeader, Spinner } from '../../components/ui'
import { apiDownload, apiForm } from '../../lib/api'
import { useApp } from '../../lib/context'
import { todayISO } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

const ACTIONS = {
  create: { label: 'New', cls: 'act-create' },
  update: { label: 'Update', cls: 'act-update' },
  remove: { label: 'Remove', cls: 'act-remove' },
  unchanged: { label: 'No change', cls: 'act-same' },
  error: { label: 'Error', cls: 'act-error' },
}
const LINKS = {
  segments: '/admin/segments', companies: '/admin/companies', compliance_requirements: '/admin/compliance-requirements',
  projects: '/admin/malls', manpower_master: '/admin/manpower-master', equipment_master: '/admin/equipment-master',
  manpower_alloc: '/admin/mall-config', equipment_alloc: '/admin/mall-config', roles: '/admin/roles', users: '/admin/users',
  ppm: '/maintenance/schedules?view=list',
}
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`

function Totals({ result }) {
  const t = { create: 0, update: 0, remove: 0, unchanged: 0, error: 0 }
  for (const s of result.sheets) for (const k of Object.keys(t)) t[k] += s.counts[k]
  t.error += result.sheets.reduce((n, s) => n + s.sheet_errors.length, 0)
  return (
    <div className="bulk-totals">
      {Object.entries(ACTIONS).map(([k, a]) => (
        <div key={k} className={`bulk-total ${a.cls} ${t[k] ? '' : 'is-zero'}`}>
          <span className="bulk-total-n">{t[k]}</span>
          <span className="bulk-total-l">{k === 'unchanged' ? 'Unchanged' : k === 'error' ? 'Errors' : k === 'create' ? 'New' : k === 'update' ? 'Updated' : 'Removed'}</span>
        </div>
      ))}
    </div>
  )
}

function SheetCounts({ s }) {
  const parts = [['create', 'new'], ['update', 'updated'], ['remove', 'removed'], ['unchanged', 'unchanged'], ['error', 'error']]
  return (
    <span className="sheet-counts">
      {parts.filter(([k]) => s.counts[k]).map(([k, w]) => <span key={k} className={ACTIONS[k].cls}>{s.counts[k]} {k === 'error' && s.counts[k] !== 1 ? 'errors' : w}</span>)}
      {!s.row_count && !s.sheet_errors.length && <span className="muted">empty</span>}
    </span>
  )
}

function ResultTable({ sheet, filter }) {
  const rows = sheet.rows.filter((r) => (filter === 'all' ? true : filter === 'errors' ? r.action === 'error' : r.action !== 'unchanged'))
  if (!rows.length && !sheet.sheet_errors.length) {
    return <div className="bulk-empty muted">{filter === 'errors' ? 'No errors on this sheet.' : filter === 'changes' ? 'No changes on this sheet.' : 'No rows.'}</div>
  }
  return (
    <div className="table-scroll">
      {sheet.sheet_errors.map((e) => <Alert key={e} type="error">{sheet.title}: {e}</Alert>)}
      {rows.length > 0 && (
        <table className="table bulk-table">
          <thead><tr><th className="num">Row</th><th>Result</th><th>Record</th><th>Details</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.row} className={r.action === 'error' ? 'row-error' : ''}>
                <td className="num muted">{r.row}</td>
                <td><span className={`act-badge ${ACTIONS[r.action].cls}`}>{ACTIONS[r.action].label}</span></td>
                <td className="strong">{r.label || '—'}</td>
                <td>
                  {r.errors.length > 0 && <ul className="bulk-errors">{r.errors.map((e) => <li key={e}>{e}</li>)}</ul>}
                  {r.changes.length > 0 && (
                    <span className="bulk-changes">
                      {r.changes.map((c) => (
                        <span key={c} className={`change-chip ${c === 'password reset' ? 'is-warn' : ''}`}>
                          {c === 'password reset' && <KeyRound size={12} aria-hidden />}{c}
                        </span>
                      ))}
                    </span>
                  )}
                  {r.action === 'create' && <span className="muted small">Will be created</span>}
                  {r.action === 'remove' && <span className="muted small">Allocation will be removed</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}

function SheetGuide({ sheets }) {
  const [open, setOpen] = useState(null)
  return (
    <section className="card">
      <div className="card-head">
        <h3><BookOpen size={17} aria-hidden /> Sheet guide</h3>
        <span className="muted small">Processed top to bottom - later sheets can use projects, posts and users added above them.</span>
      </div>
      <div className="guide-list">
        {sheets.map((s, i) => (
          <div key={s.key} className={`guide-item ${open === s.key ? 'is-open' : ''}`}>
            <button className="guide-row" onClick={() => setOpen(open === s.key ? null : s.key)} aria-expanded={open === s.key}>
              <span className="guide-n">{i + 1}</span>
              <span className="guide-title">{s.title}</span>
              <span className="guide-purpose muted">{s.purpose}</span>
              <span className="guide-match">Matched on <strong>{s.match}</strong></span>
            </button>
            {open === s.key && (
              <table className="table guide-cols">
                <thead><tr><th>Column</th><th>Notes</th></tr></thead>
                <tbody>
                  {s.columns.map((c) => (
                    <tr key={c.header}>
                      <td className="nowrap strong">{c.header}{c.required && <span className="req" title="Required"> *</span>}</td>
                      <td className="muted">{c.help || (c.required ? 'Required' : 'Optional')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        ))}
      </div>
    </section>
  )
}

export default function BulkUpload() {
  const { notify, has } = useApp()
  const [sp] = useSearchParams()
  // users-only / roles-only mode: from the Users or Roles page (?only=users / ?only=roles), or for someone with the
  // 'Users' or 'Roles & permissions' right but not 'Bulk upload' (the server applies the same rule)
  const asked = ['users', 'roles'].includes(sp.get('only')) ? sp.get('only') : null
  const mode = asked || (has('bulk.upload') ? null : has('users.manage') ? 'users' : 'roles')
  const usersOnly = mode === 'users'
  const rolesOnly = mode === 'roles'
  const only = mode ? { only: mode } : {}
  const guide = useFetch('/admin/bulk/sheets', only)
  const inputRef = useRef(null)
  const [file, setFile] = useState(null)
  const [result, setResult] = useState(null)
  const [stage, setStage] = useState('idle') // idle | checking | checked | importing | done
  const [error, setError] = useState(null)
  const [drag, setDrag] = useState(false)
  const [tab, setTab] = useState(null)
  const [filter, setFilter] = useState('changes')
  const [downloading, setDownloading] = useState('')

  const download = async (withData) => {
    setDownloading(withData ? 'data' : 'blank')
    try {
      const stem = usersOnly ? 'facility_dsr_users' : rolesOnly ? 'facility_dsr_roles' : 'facility_dsr_masters'
      await apiDownload('/admin/bulk/template', { ...(withData ? { data: 1 } : {}), ...only },
        withData ? `${stem}_${todayISO()}.xlsx` : `${stem}_template.xlsx`)
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setDownloading('')
    }
  }

  const send = async (f, step) => {
    const fd = new FormData()
    fd.append('file', f)
    fd.append('mode', step)   // validate | import
    if (mode) fd.append('only', mode)   // users / roles page: only that sheet
    return apiForm('/admin/bulk/import', fd)
  }

  const check = async (f) => {
    if (!f) return
    if (!/\.xlsx?$|\.xlsm$/i.test(f.name)) { setError(new Error('Choose an Excel .xlsx file')); return }
    setFile(f)
    setResult(null)
    setError(null)
    setStage('checking')
    try {
      const r = await send(f, 'validate')
      setResult(r)
      const firstErr = r.sheets.find((s) => s.counts.error || s.sheet_errors.length)
      setTab((firstErr || r.sheets.find((s) => s.counts.create + s.counts.update + s.counts.remove) || r.sheets[0])?.key)
      setFilter(r.errors ? 'errors' : 'changes')
      setStage('checked')
    } catch (e) {
      setError(e)
      setStage('idle')
    }
  }

  const doImport = async () => {
    setStage('importing')
    try {
      const r = await send(file, 'import')
      setResult(r)
      if (r.applied) {
        setStage('done')
        notify(`Imported ${plural(r.changes, 'change')} from ${r.filename}`)
      } else {
        setStage('checked')
        setFilter(r.errors ? 'errors' : 'changes')
        notify(r.errors ? 'The data changed since the check - review the errors' : 'Nothing to import', r.errors ? 'error' : 'success')
      }
    } catch (e) {
      setError(e)
      setStage('checked')
    }
  }

  const reset = () => {
    setFile(null); setResult(null); setError(null); setStage('idle')
    if (inputRef.current) inputRef.current.value = ''
  }

  const sheet = useMemo(() => result?.sheets.find((s) => s.key === tab) || result?.sheets[0], [result, tab])
  const pwResets = result ? result.sheets.flatMap((s) => s.rows).filter((r) => r.changes.includes('password reset')).length : 0

  return (
    <>
      {usersOnly ? (
        <PageHeader eyebrow="Administration" title="Bulk upload users" subtitle="Create and update many user accounts from one Excel file">
          <Link className="btn" to="/admin/users">Back to Users</Link>
        </PageHeader>
      ) : rolesOnly ? (
        <PageHeader eyebrow="Administration" title="Bulk upload roles" subtitle="Create many roles and their rights from one Excel file">
          <Link className="btn" to="/admin/roles">Back to Roles &amp; permissions</Link>
        </PageHeader>
      ) : (
        <PageHeader eyebrow="Masters" title="Bulk upload"
          subtitle="Create and update segments, projects, all masters, allocations, roles, users and PPM schedules from one Excel file" />
      )}

      <div className="bulk-steps">
        <section className="card bulk-step">
          <span className="step-n">1</span>
          <div className="step-body">
            <h3>Download the workbook</h3>
            <p className="muted">{usersOnly ? 'One Users sheet. Type the role name (its column note lists the roles); Yes / No from a dropdown.'
              : rolesOnly ? 'One Roles sheet: role name, description, administrator, backdate days, then one Yes / No column per right (dropdowns).'
                : 'One sheet per master. Type segment and role names (each column note lists the valid names); frequencies, validity and Yes / No have dropdowns.'}</p>
            <div className="step-actions">
              <button className="btn" onClick={() => download(false)} disabled={!!downloading}>
                {downloading === 'blank' ? <span className="spinner" /> : <FileDown size={16} />} Blank template
              </button>
              <button className="btn" onClick={() => download(true)} disabled={!!downloading}>
                {downloading === 'data' ? <span className="spinner" /> : <Download size={16} />} Export current data
              </button>
            </div>
            <p className="muted small">Export current data is a reference / backup copy – rows that already exist cannot be uploaded again.</p>
          </div>
        </section>
        <section className="card bulk-step">
          <span className="step-n">2</span>
          <div className="step-body">
            <h3>Fill in the sheets</h3>
            <p className="muted">Bulk upload <strong>only adds new entries</strong>. A row that matches something that already exists is refused – change existing entries on their own pages. New posts, equipment or requirements can be added under existing services / categories.</p>
            <div className="sheet-chips">
              {(guide.data || []).map((s) => <span key={s.key} className="sheet-chip"><Table2 size={13} aria-hidden /> {s.title}</span>)}
            </div>
          </div>
        </section>
        <section className="card bulk-step">
          <span className="step-n">3</span>
          <div className="step-body">
            <h3>Upload, review, import</h3>
            <p className="muted">Every file is checked first. If any row has a problem, nothing is saved - you see exactly which rows to fix.</p>
          </div>
        </section>
      </div>

      {stage !== 'done' && (
        <label
          className={`dropzone ${drag ? 'is-drag' : ''} ${stage === 'checking' ? 'is-busy' : ''}`}
          onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); check(e.dataTransfer.files?.[0]) }}
        >
          <input ref={inputRef} type="file" accept=".xlsx,.xlsm,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            className="sr-only" onChange={(e) => check(e.target.files?.[0])} disabled={stage === 'checking' || stage === 'importing'} />
          <span className="dropzone-icon">{stage === 'checking' ? <span className="spinner" /> : <UploadCloud size={28} />}</span>
          <span className="dropzone-title">
            {stage === 'checking' ? `Checking ${file?.name}…` : file ? <>Upload a different file <span className="muted">· current: {file.name}</span></> : 'Drop the Excel file here, or click to choose'}
          </span>
          <span className="muted small">.xlsx, up to 10 MB · checked before anything is saved</span>
        </label>
      )}

      <ErrorBox error={error} />

      {result && sheet && (
        <section className="card bulk-result">
          <div className="bulk-result-head">
            <div className="bulk-result-title">
              <h2>{stage === 'done' ? 'Import complete' : result.errors ? 'Problems found' : result.changes ? 'Ready to import' : 'Nothing to change'}</h2>
              <div className="muted small">{result.filename} · sheets found: {result.recognised.join(', ')}</div>
            </div>
            <div className="bulk-result-actions">
              {stage === 'done' || result.errors || !result.changes
                ? <button className="btn" onClick={reset}><RefreshCw size={15} /> Upload another file</button>
                : <>
                  <button className="btn btn-ghost" onClick={reset}>Cancel</button>
                  <button className="btn btn-primary" onClick={doImport} disabled={stage === 'importing'}>
                    {stage === 'importing' ? <><span className="spinner spinner-light" /> Importing…</> : <>Import {plural(result.changes, 'change')} <ArrowRight size={15} /></>}
                  </button>
                </>}
            </div>
          </div>

          <Totals result={result} />

          {stage === 'done' && <Alert type="success">All changes were saved in one step and recorded in the audit log.</Alert>}
          {stage !== 'done' && result.errors > 0 && (
            <Alert type="error">{plural(result.errors, 'problem')} found. <strong>Nothing has been saved.</strong> Fix the rows listed below in Excel (row numbers match the sheet) and upload the file again.</Alert>
          )}
          {stage !== 'done' && !result.errors && !result.changes && <Alert type="info">Everything in this file already matches the system.</Alert>}
          {stage !== 'done' && pwResets > 0 && (
            <Alert type="warning">This file resets the password of {plural(pwResets, 'existing user')}. Clear the Password cells of existing users if that is not intended.</Alert>
          )}

          <div className="bulk-tabs" role="tablist">
            {result.sheets.map((s) => (
              <button key={s.key} role="tab" aria-selected={s.key === sheet.key} className={`bulk-tab ${s.key === sheet.key ? 'active' : ''}`} onClick={() => setTab(s.key)}>
                <span className="bulk-tab-title">
                  {s.title}
                </span>
                <SheetCounts s={s} />
              </button>
            ))}
          </div>

          <div className="bulk-toolbar">
            <div className="seg" role="radiogroup" aria-label="Show rows">
              {[['changes', 'Changes'], ['errors', 'Errors'], ['all', 'All rows']].map(([k, l]) => (
                <button key={k} role="radio" aria-checked={filter === k} className={filter === k ? 'active' : ''} onClick={() => setFilter(k)}>{l}</button>
              ))}
            </div>
            {stage === 'done' && LINKS[sheet.key] && <Link className="btn btn-sm" to={LINKS[sheet.key]}>Open {sheet.title} <ArrowRight size={14} /></Link>}
          </div>
          <ResultTable sheet={sheet} filter={filter} />
        </section>
      )}

      {stage === 'checking' && !result && <Spinner label="Checking every row…" />}
      {guide.data && <SheetGuide sheets={guide.data} />}
    </>
  )
}
