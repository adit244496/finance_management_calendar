import { useMemo, useRef, useState } from 'react'
import { CalendarRange, FileDown, FileUp, Footprints, Gauge, Images, UsersRound, Wrench } from 'lucide-react'
import { Alert, Field, Modal, PageHeader } from '../components/ui'
import { apiDownload, apiForm } from '../lib/api'
import { useApp } from '../lib/context'
import { addDaysISO, fmtDate, todayISO } from '../lib/format'

/**
 * Past data from Excel (right "Past data (Excel)"; administrators have it): blank templates for any past date range - by default 1 April of this
 * financial year to yesterday - that are shared with every project. Only the dates are filled in; each project
 * types its PROJECT CODE and figures (one file can hold several projects). The upload is checked first (a preview
 * per project + date, or per PPM job) and saved only when no row has a mistake; days already saved and PPM jobs
 * already done are left as they are. Monthly PPM rows can name photos (file name or path); the photos folder is
 * chosen here and the photos are sent with the jobs, in batches.
 */
const KINDS = [
  { key: 'footfall', icon: Footprints, title: 'Footfall & parking', file: 'Footfall_Parking',
    text: 'One row per date: project code, mall / INOX footfall, 2W / 4W numbers, collection and free vehicles. Only projects that keep footfall & parking.' },
  { key: 'manpower', icon: UsersRound, title: 'Outsourced manpower', file: 'Manpower',
    text: 'Rows per date for each post: project code, service, post, G / A / B / C / Abs and Actual MP.' },
  { key: 'equipment', icon: Gauge, title: 'Equipment status', file: 'Equipment_Status',
    text: "Rows per date for each equipment: project code, system, equipment, Total No's, S, U/S, U/S from, target date, remarks." },
  { key: 'ppm', icon: Wrench, title: 'Monthly PPM sheet', file: 'Monthly_PPM',
    text: 'One row per PPM job done: date, project code, equipment, frequency, performed by, result, remarks and up to 6 photo paths.' },
]
const STATUS = { new: ['New', 'is-new'], skipped: ['Already saved', 'is-unchanged'], error: ['Mistake', 'is-error'] }
const SHOW_MAX = 500
const BATCH_BYTES = 35 * 1024 * 1024
const BATCH_ROWS = 150

const fyStart = (iso) => { const [y, m] = iso.split('-').map(Number); return `${m >= 4 ? y : y - 1}-04-01` }
const dmy = (iso) => iso.split('-').reverse().join('-')

export default function PastData() {
  const yesterday = addDaysISO(todayISO(), -1)
  const [from, setFrom] = useState(fyStart(yesterday))
  const [to, setTo] = useState(yesterday)
  const [open, setOpen] = useState(null)
  const [busy, setBusy] = useState('')
  const { notify } = useApp()
  const span = from && to ? Math.round((new Date(to) - new Date(from)) / 86400000) + 1 : 0
  const bad = !from || !to ? 'Choose both dates' : from > to ? "'From' must be on or before 'To'" : to > todayISO() ? 'Dates after today cannot be filled'
    : span > 366 ? `Choose at most 366 days (${span} chosen)` : ''

  const download = async (k) => {
    setBusy(k.key)
    try {
      await apiDownload(`/past-data/${k.key}/template.xlsx`, { from, to }, `Past_data_${k.file}_${dmy(from)}_to_${dmy(to)}.xlsx`)
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="page past-data">
      <PageHeader title="Past data from Excel" subtitle="Blank templates for past dates – share one file with every project, then upload what they send back" />
      <div className="card">
        <div className="pd-range">
          <CalendarRange size={18} aria-hidden />
          <Field label="From"><input type="date" value={from} max={to || yesterday} onChange={(e) => setFrom(e.target.value)} /></Field>
          <Field label="To"><input type="date" value={to} min={from} max={todayISO()} onChange={(e) => setTo(e.target.value)} /></Field>
          <button className="btn btn-sm" onClick={() => { setFrom(fyStart(yesterday)); setTo(yesterday) }}>1 April – yesterday</button>
          <span className="muted small">{bad || `${span} day${span > 1 ? 's' : ''} · ${fmtDate(from)} – ${fmtDate(to)}`}</span>
        </div>
        <p className="muted small pd-note">
          The templates are blank: only the dates are filled in. Send the same file to every project – each types its <strong>project code</strong> on
          the rows it fills (one file can hold several projects). On upload, days already saved and PPM jobs already done are left as they are,
          and nothing is saved while any row has a mistake (e.g. footfall typed for a project that keeps no footfall & parking).
        </p>
      </div>
      <div className="pd-grid">
        {KINDS.map((k) => (
          <section key={k.key} className="card pd-card">
            <h3><k.icon size={18} aria-hidden /> {k.title}</h3>
            <p className="muted small">{k.text}</p>
            <div className="pd-actions">
              <button className="btn btn-sm" onClick={() => download(k)} disabled={!!bad || busy === k.key}
                title={bad || `Blank ${k.title} template for ${fmtDate(from)} – ${fmtDate(to)}`}>
                {busy === k.key ? <span className="spinner" /> : <FileDown size={15} />} Download template
              </button>
              <button className="btn btn-sm btn-primary" onClick={() => setOpen(k)}><FileUp size={15} /> Upload filled file</button>
            </div>
          </section>
        ))}
      </div>
      {open && <UploadModal kind={open} onClose={() => setOpen(null)} />}
    </div>
  )
}

function UploadModal({ kind, onClose }) {
  const { notify } = useApp()
  const ppm = kind.key === 'ppm'
  const [file, setFile] = useState(null)
  const [photos, setPhotos] = useState({})          // relative path -> File
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [progress, setProgress] = useState(null)
  const fileInput = useRef(null)
  const names = useMemo(() => Object.keys(photos), [photos])

  const check = async (f = file, ph = photos) => {
    setPreview(null); setError('')
    if (!f) return
    setBusy('check')
    try {
      const fd = new FormData()
      fd.append('file', f)
      if (ppm) fd.append('photo_names', JSON.stringify(Object.keys(ph)))
      setPreview(await apiForm(`/past-data/${kind.key}/check`, fd))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }
  const pickFile = (f) => { setFile(f); check(f, photos) }
  const pickPhotos = (list, add) => {
    const next = add ? { ...photos } : {}
    for (const f of list) next[f.webkitRelativePath || f.name] = f
    setPhotos(next)
    if (file) check(file, next)
  }

  const items = preview?.items || []
  const counts = preview?.counts || {}
  const toSave = counts.new || 0
  const save = async () => {
    setBusy('save'); setError('')
    try {
      if (!ppm) {
        const fd = new FormData()
        fd.append('file', file)
        const res = await apiForm(`/past-data/${kind.key}/save`, fd)
        notify(`${kind.title}: ${res.saved} day${res.saved > 1 ? 's' : ''} saved from the past data file`)
        onClose()
        return
      }
      // PPM: jobs with their photos in batches (photos are large); each batch re-checks the whole file first
      const plan = preview.plan || []
      const batches = []
      let cur = { rows: [], names: [], bytes: 0 }
      for (const p of plan) {
        const size = p.photos.reduce((s, n) => s + (photos[n]?.size || 0), 0)
        if (cur.rows.length && (cur.rows.length >= BATCH_ROWS || cur.bytes + size > BATCH_BYTES)) { batches.push(cur); cur = { rows: [], names: [], bytes: 0 } }
        cur.rows.push(p.row)
        p.photos.forEach((n) => { if (!cur.names.includes(n)) cur.names.push(n) })
        cur.bytes += size
      }
      if (cur.rows.length) batches.push(cur)
      let done = 0
      setProgress({ done, total: plan.length })
      for (const b of batches) {
        const fd = new FormData()
        fd.append('file', file)
        fd.append('photo_names', JSON.stringify(names))
        fd.append('rows', JSON.stringify(b.rows))
        fd.append('batch_names', JSON.stringify(b.names))
        b.names.forEach((n) => fd.append('photos', photos[n], photos[n].name))
        try {
          const res = await apiForm('/past-data/ppm/save', fd)
          done += res.saved
          setProgress({ done, total: plan.length })
        } catch (e) {
          throw new Error(`${e.message}${done ? ` – ${done} job${done > 1 ? 's were' : ' was'} saved before this; upload the same file again to save the rest (saved jobs are skipped).` : ' Nothing was saved.'}`)
        }
      }
      notify(`Monthly PPM: ${done} job${done > 1 ? 's' : ''} marked done from the past data file`)
      onClose()
    } catch (e) {
      setError(e.message)
      setProgress(null)
    } finally {
      setBusy('')
    }
  }

  return (
    <Modal title={`Upload past data – ${kind.title}`} onClose={busy === 'save' ? () => {} : onClose} wide
      footer={<>
        <button className="btn" onClick={onClose} disabled={busy === 'save'}>Cancel</button>
        <button className="btn btn-primary" onClick={save} disabled={!!busy || !preview || !toSave || preview.errors > 0}>
          {busy === 'save' ? <span className="spinner spinner-light" /> : null}
          {busy === 'save' && progress ? ` Saving ${progress.done} of ${progress.total}…` : ` Save ${toSave ? `${toSave} ${ppm ? `job${toSave > 1 ? 's' : ''}` : `day${toSave > 1 ? 's' : ''}`}` : ''}`}
        </button>
      </>}>
      <div className="xl-drop">
        <ol className="xl-steps">
          <li>Use the <strong>{kind.title}</strong> template from this page (any date range). Each row needs the <strong>project code</strong>; rows left empty are ignored.</li>
          {ppm && <li>Photo 1–6 hold each photo&apos;s file name or path (e.g. D:\PPM\April\DG1.jpg). Choose the <strong>folder with the photos</strong> below – they are matched by file name.</li>}
          <li>Choose the filled-in file. You&apos;ll see what happens for every {ppm ? 'row' : 'project and date'} before anything is saved.</li>
        </ol>
        <input ref={fileInput} type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          onChange={(e) => pickFile(e.target.files?.[0] || null)} aria-label="Filled-in past data file" />
        {ppm && (
          <div className="pd-photos">
            <label className="btn btn-sm"><Images size={15} /> Choose photos folder
              <input type="file" hidden webkitdirectory="" directory="" multiple onChange={(e) => pickPhotos([...(e.target.files || [])], false)} />
            </label>
            <label className="btn btn-sm">Add photo files
              <input type="file" hidden multiple accept="image/jpeg,image/png,image/webp" onChange={(e) => pickPhotos([...(e.target.files || [])], true)} />
            </label>
            <span className="muted small">{names.length ? `${names.length} file${names.length > 1 ? 's' : ''} chosen` : 'No photos chosen'}</span>
          </div>
        )}
        {busy === 'check' && <span className="muted small">Checking the file…</span>}
      </div>
      {error && <Alert type="error">{error}</Alert>}
      {preview && (
        <div className="xl-preview">
          <div className="pd-counts">
            <span className="xl-st is-new">{counts.new || 0} new</span>
            <span className="xl-st is-unchanged">{counts.skipped || 0} already saved – skipped</span>
            <span className="xl-st is-error">{counts.error || 0} mistake{counts.error === 1 ? '' : 's'}</span>
          </div>
          {preview.errors > 0 && (
            <Alert type="error">
              {preview.errors} row{preview.errors > 1 ? 's have' : ' has'} a mistake – fix {preview.errors > 1 ? 'them' : 'it'} in the file and upload it again. Nothing is saved until every row is right.
            </Alert>
          )}
          {!preview.errors && !toSave && <Alert type="info">Nothing new to save – every {ppm ? 'job' : 'day'} in the file is already saved.</Alert>}
          <table className="table no-stack">
            <thead><tr><th>Project</th><th>Date</th>{ppm && <th>Equipment</th>}<th>Excel</th><th>What happens</th><th>Details</th></tr></thead>
            <tbody>
              {items.slice(0, SHOW_MAX).map((r) => (
                <tr key={r.key}>
                  <td><strong>{r.project || '–'}</strong></td>
                  <td className="nowrap">{r.date ? fmtDate(r.date) : '–'}</td>
                  {ppm && <td>{r.equipment || '–'}</td>}
                  <td className="nowrap muted small">{r.rows}</td>
                  <td className="st"><span className={`xl-st ${STATUS[r.status]?.[1] || ''}`}>{STATUS[r.status]?.[0] || r.status}</span></td>
                  <td>{r.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {items.length > SHOW_MAX && <div className="muted small">Showing the first {SHOW_MAX} of {items.length} lines (mistakes first).</div>}
        </div>
      )}
    </Modal>
  )
}
