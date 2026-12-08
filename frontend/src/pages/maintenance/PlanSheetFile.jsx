import { useRef, useState } from 'react'
import { FileDown, FileSpreadsheet, FileUp } from 'lucide-react'
import { Alert, Field, Modal } from '../../components/ui'
import { apiDownload, apiForm } from '../../lib/api'
import { useApp } from '../../lib/context'

const STATUS = { new: ['New', 'is-new'], changed: ['Changes', 'is-replace'], removed: ['Removed', 'is-locked'], error: ['Error', 'is-error'] }

/**
 * The year plan as Excel, like the Daily entry sheets: "Download sheet" gives this project's planner in its own
 * layout (filled with the current plan) any time; "Blank template" gives the same layout with nothing in it, for any
 * project (one row per equipment: project code, system, equipment, frequency, person). Planned weeks are marked with
 * the frequency's first letter (Y / H / Q / M). "Upload sheet" - only for the next FY's plan, from 1 Jan until the
 * current year ends (administrators: any time, current FY too) - reads either file back, shows per equipment (and
 * project) what saving would change, with the same checks as Save plan, and saves it in one go.
 */
export default function PlanSheetFile({ mallId, fy, canUpload, uploadNote, busyEditing, onSaved, downloadOnly }) {
  const { mall, notify } = useApp()
  const [open, setOpen] = useState(false)
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const input = useRef(null)
  const label = `FY ${fy}-${String(fy + 1).slice(-2)}`

  const download = async (blank) => {
    try {
      if (blank) await apiDownload('/maintenance/ppm-plan/template.xlsx', { fy }, `PPM_plan_template_${label.replace(' ', '_')}.xlsx`)
      else await apiDownload('/maintenance/ppm-plan/sheet.xlsx', { mall_id: mallId, fy }, `${mall?.code || 'project'}_PPM_plan_${label.replace(' ', '_')}.xlsx`)
    } catch (e) {
      notify(e.message, 'error')
    }
  }
  const close = () => { setOpen(false); setFile(null); setPreview(null); setError(''); setReason(''); if (input.current) input.current.value = '' }
  const send = (f, mode) => {
    const fd = new FormData()
    fd.append('file', f)
    fd.append('mall_id', String(mallId))
    fd.append('fy', String(fy))
    fd.append('mode', mode)
    if (mode === 'save') fd.append('reason', reason.trim())
    return apiForm('/maintenance/ppm-plan/sheet', fd)
  }
  const check = async (f) => {
    setFile(f); setPreview(null); setError('')
    if (!f) return
    setBusy(true)
    try {
      setPreview(await send(f, 'check'))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const rows = preview?.rows || []
  const errors = rows.filter((r) => r.status === 'error')
  const changes = rows.length - errors.length + (preview?.defaults || 0)
  const reasonOk = !preview?.needs_reason || reason.trim().length >= 5
  const save = async () => {
    setBusy(true); setError('')
    try {
      const res = await send(file, 'save')
      notify(`PPM plan uploaded${res.projects?.length ? ` for ${res.projects.join(', ')}` : ''} – ${res.saved.created} new, ${res.saved.updated} updated, ${res.saved.removed} removed`)
      close()
      onSaved?.(res)
    } catch (e) {
      setError(`${e.message} Nothing was saved.`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <button className="btn btn-sm" onClick={() => download(false)} title={`The ${label} plan of ${mall?.code || 'this project'} as an Excel sheet in this layout (planned weeks show the frequency letter) – change it and upload it back`}>
        <FileDown size={15} /> Download sheet
      </button>
      <button className="btn btn-sm" onClick={() => download(true)} title={`Blank ${label} template in this layout for any project – only the headers. Fill one row per equipment (project code, equipment, frequency, person) and type the frequency letter (Y, H, Q, M) in the planned weeks`}>
        <FileSpreadsheet size={15} /> Blank template
      </button>
      {!downloadOnly && canUpload && (
        <button className="btn btn-sm" onClick={() => (busyEditing ? notify('Save or cancel your changes on the planner first', 'error') : setOpen(true))}
          title={`Upload the filled-in ${label} plan sheet – it takes effect from ${label}`}>
          <FileUp size={15} /> Upload sheet
        </button>
      )}
      {!downloadOnly && !canUpload && uploadNote && (
        <button className="btn btn-sm" disabled title={uploadNote} aria-label={`Upload sheet – ${uploadNote}`}><FileUp size={15} /> Upload sheet</button>
      )}
      {open && (
        <Modal title={`Upload PPM plan – ${mall?.code || ''} · ${label}`} onClose={close} wide
          footer={<>
            <button className="btn" onClick={close}>Cancel</button>
            <button className="btn btn-primary" onClick={save} disabled={busy || !preview || !changes || errors.length > 0 || !!preview.general_error || !reasonOk}>
              {busy && preview ? <span className="spinner spinner-light" /> : null} Save {changes ? `${changes} change${changes > 1 ? 's' : ''}` : ''}
            </button>
          </>}>
          <div className="xl-drop">
            <ol className="xl-steps">
              <li><strong>Download sheet</strong> (this project's current plan) or <strong>Blank template</strong> (any project – one row per equipment with its <strong>project code</strong>) and open it in Excel. The uploaded plan is for {label}.</li>
              <li>Fill the yellow boxes: <strong>Frequency</strong>, <strong>Assigned to</strong>, and the frequency's first letter – <strong>Y</strong> yearly, <strong>H</strong> half-yearly, <strong>Q</strong> quarterly, <strong>M</strong> monthly – in <strong>one week of every period</strong>. Weekly needs no letters. Keep the layout – do not add, remove or move columns.</li>
              <li>Choose the filled-in file below. You'll see what changes for each equipment before anything is saved.</li>
            </ol>
            <input ref={input} type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(e) => check(e.target.files?.[0] || null)} aria-label="Filled-in PPM plan sheet" />
            {busy && !preview && <span className="muted small">Checking the sheet…</span>}
          </div>
          {error && <Alert type="error">{error}</Alert>}
          {preview && (
            <div className="xl-preview">
              {preview.general_error && <Alert type="error">{preview.general_error}</Alert>}
              {!rows.length && !preview.defaults && !preview.general_error && <Alert type="info">The sheet matches the current plan – nothing to save.</Alert>}
              {errors.length > 0 && (
                <Alert type="error">
                  {errors.length} equipment row{errors.length > 1 ? 's have' : ' has'} a mistake – fix {errors.length > 1 ? 'them' : 'it'} in the sheet and upload it again. Nothing is saved until every row is right.
                </Alert>
              )}
              {preview.defaults > 0 && <Alert type="info">{preview.defaults} system default person{preview.defaults > 1 ? 's' : ''} will change.</Alert>}
              {rows.length > 0 && (
                <table className="table no-stack">
                  <thead><tr>{preview.template && <th>Project</th>}<th>Equipment</th><th>What happens</th><th>Details</th></tr></thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.key}>
                        {preview.template && <td><strong>{r.project || '–'}</strong></td>}
                        <td><strong>{r.asset}</strong><div className="muted small">{r.category ? `${r.category} · ` : ''}Excel row {r.excel_row}</div></td>
                        <td className="st"><span className={`xl-st ${STATUS[r.status]?.[1] || ''}`}>{STATUS[r.status]?.[0] || r.status}</span></td>
                        <td>{r.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {preview.needs_reason && changes > 0 && !errors.length && (
                <Field label="Reason for changing the locked plan" hint="Recorded in the audit log">
                  <textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. New chiller installed in Block C" />
                </Field>
              )}
            </div>
          )}
        </Modal>
      )}
    </>
  )
}
