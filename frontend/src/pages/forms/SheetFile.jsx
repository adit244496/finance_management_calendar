import { useRef, useState } from 'react'
import { FileDown, FileUp } from 'lucide-react'
import { Alert, Modal } from '../../components/ui'
import { apiDownload, apiForm } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtDate, fmtDateTime } from '../../lib/format'

const NAME = { footfall: 'Footfall & parking', manpower: 'Outsourced manpower', equipment: 'Equipment status' }
const FILE = { footfall: 'Footfall_Parking', manpower: 'Manpower', equipment: 'Equipment' }
const STATUS = { new: 'New', replace: 'Will replace', unchanged: 'Unchanged', empty: 'Empty', locked: 'Locked', error: 'Error' }
const short = (d) => fmtDate(d, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })

/**
 * Daily entry as an Excel sheet: "Download sheet" gives the sheet for the ticked dates (filled with what is
 * saved so far); "Upload sheet" reads a filled-in sheet back, shows per date what saving would do
 * (new / will replace / unchanged / empty / locked / error) and saves the confirmed dates in one go -
 * with the same rights, back-dating window, checks and audit log as typing them on the screen.
 */
export default function SheetFile({ form, mallId, dates, canEdit, onUploaded }) {
  const { mall, notify } = useApp()
  const [open, setOpen] = useState(false)
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const input = useRef(null)
  if (!dates?.length || !mallId) return null
  const span = dates.length === 1 ? dates[0] : `${dates[0]}_to_${dates[dates.length - 1]}`

  const download = async () => {
    try {
      await apiDownload(`/forms/${form}/sheet.xlsx`, { mall_id: mallId, dates: dates.join(',') }, `${mall?.code || 'project'}_${FILE[form]}_${span}.xlsx`)
    } catch (e) {
      notify(e.message, 'error')
    }
  }
  const close = () => { setOpen(false); setFile(null); setPreview(null); setError(''); if (input.current) input.current.value = '' }
  const send = (f, mode, versions) => {
    const fd = new FormData()
    fd.append('file', f)
    fd.append('mall_id', String(mallId))
    fd.append('mode', mode)
    if (versions) fd.append('versions', JSON.stringify(versions))
    return apiForm(`/forms/${form}/sheet`, fd)
  }
  const check = async (f) => {
    setFile(f); setPreview(null); setError('')
    if (!f) return
    setBusy(true)
    try {
      setPreview((await send(f, 'check')).days)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const toSave = (preview || []).filter((d) => d.status === 'new' || d.status === 'replace')
  const notSaved = (preview || []).filter((d) => d.status === 'error' || d.status === 'locked')
  const save = async () => {
    setBusy(true); setError('')
    try {
      const r = await send(file, 'save', Object.fromEntries(toSave.map((d) => [d.date, d.version])))
      notify(`Uploaded ${NAME[form].toLowerCase()} for ${r.saved.map((d) => fmtDate(d, { day: 'numeric', month: 'short' })).join(', ')}`)
      close()
      onUploaded?.()
    } catch (e) {
      setError(`${e.message}${e.status === 409 ? ' Upload the file again to see the latest state.' : ''} Nothing was saved.`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <button className="btn btn-sm" onClick={download} title={`Excel sheet for the ${dates.length} ticked date${dates.length > 1 ? 's' : ''} – fill it in and upload it back`}>
        <FileDown size={15} /> Download sheet
      </button>
      {canEdit && <button className="btn btn-sm" onClick={() => setOpen(true)}><FileUp size={15} /> Upload sheet</button>}
      {open && (
        <Modal title={`Upload ${NAME[form].toLowerCase()} sheet – ${mall?.code || ''}`} onClose={close} wide
          footer={<>
            <button className="btn" onClick={close}>Cancel</button>
            <button className="btn btn-primary" onClick={save} disabled={busy || !toSave.length}>
              {busy && preview ? <span className="spinner spinner-light" /> : null} Save {toSave.length ? `${toSave.length} date${toSave.length > 1 ? 's' : ''}` : ''}
            </button>
          </>}>
          <div className="xl-drop">
            <ol className="xl-steps">
              <li><strong>Download sheet</strong> on this page (it has the ticked dates), and type in the yellow boxes in Excel.</li>
              <li>Keep its layout: do not add, remove or move rows or columns.</li>
              <li>Choose the filled-in file below. You'll see what each date will do before anything is saved.</li>
            </ol>
            <input ref={input} type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(e) => check(e.target.files?.[0] || null)} aria-label="Filled-in Excel sheet" />
            {busy && !preview && <span className="muted small">Checking the sheet…</span>}
          </div>
          {error && <Alert type="error">{error}</Alert>}
          {preview && (
            <div className="xl-preview">
              {notSaved.length > 0 && (
                <Alert type="warning">
                  {notSaved.length} date{notSaved.length > 1 ? 's' : ''} will not be saved (errors or locked). Fix them in the sheet and upload it again
                  {toSave.length ? ', or save the other dates now.' : '.'}
                </Alert>
              )}
              {preview.some((d) => d.status === 'replace') && (
                <Alert type="info">Dates marked <strong>Will replace</strong> are already saved – saving replaces those figures (the audit log keeps both).</Alert>
              )}
              <table className="table no-stack">
                <thead><tr><th>Date</th><th>What happens</th><th>Details</th></tr></thead>
                <tbody>
                  {preview.map((d) => (
                    <tr key={d.date}>
                      <td className="nowrap">{short(d.date)}</td>
                      <td className="st"><span className={`xl-st is-${d.status}`}>{STATUS[d.status] || d.status}</span></td>
                      <td>
                        {d.message}
                        {d.status === 'replace' && d.saved_at ? <span className="muted"> ({fmtDateTime(d.saved_at)})</span> : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Modal>
      )}
    </>
  )
}
