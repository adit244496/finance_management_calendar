import { useEffect, useState } from 'react'
import { Camera, CircleCheck, ImagePlus, ListChecks, RotateCcw, SkipForward, Trash2, X, XCircle } from 'lucide-react'
import { Alert, Field, Modal, Spinner } from '../../components/ui'
import { api, apiBlobUrl, apiForm } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtDate, fmtDateTime, todayISO } from '../../lib/format'
import { KIND_LABEL, RESULTS, RESULT_LABEL, STATUS_META, compressImage } from '../../lib/maintenance'

export function StatusBadge({ status }) {
  const m = STATUS_META[status] || STATUS_META.upcoming
  return <span className={`mt-badge ${m.cls}`}>{m.label}</span>
}

export function AuthImage({ photoId, alt }) {
  const [url, setUrl] = useState(null)
  useEffect(() => {
    let u
    apiBlobUrl(`/maintenance/photos/${photoId}`).then((x) => { u = x; setUrl(x) }).catch(() => setUrl('error'))
    return () => u && URL.revokeObjectURL(u)
  }, [photoId])
  if (!url) return <div className="photo-tile loading"><span className="spinner" /></div>
  if (url === 'error') return <div className="photo-tile error">Photo unavailable</div>
  return <a className="photo-tile" href={url} target="_blank" rel="noreferrer"><img src={url} alt={alt} /></a>
}

const MAX_PHOTOS = 6

/** Detail + completion ("PPM form") for one maintenance job (stored or computed occurrence). */
export default function TaskModal({ task, onClose, onChanged }) {
  const { notify, has } = useApp()
  const [detail, setDetail] = useState(task.id ? null : task)
  const [form, setForm] = useState({ done_date: todayISO(), performed_by: task.vendor || '', result: 'ok', remarks: '' })
  const [files, setFiles] = useState([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [skip, setSkip] = useState(null)

  useEffect(() => {
    if (task.id) api(`/maintenance/tasks/${task.id}`).then(setDetail).catch((e) => setError(e.message))
  }, [task.id])
  useEffect(() => () => files.forEach((f) => URL.revokeObjectURL(f.preview)), [files])

  const t = detail
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const existingPhotos = t?.photos?.length || 0

  const addFiles = async (list) => {
    const room = MAX_PHOTOS - existingPhotos - files.length
    const picked = Array.from(list).slice(0, Math.max(0, room))
    const prepared = await Promise.all(picked.map(async (f) => {
      const c = await compressImage(f)
      return { file: c, name: f.name, preview: URL.createObjectURL(c) }
    }))
    setFiles((fs) => [...fs, ...prepared])
  }

  /** Photos are optional: they can also be added to a completed job afterwards. */
  const addLaterPhotos = async (list) => {
    const room = MAX_PHOTOS - (t.photos?.length || 0)
    const picked = Array.from(list).slice(0, Math.max(0, room))
    if (!picked.length) return
    setBusy(true)
    setError('')
    try {
      const fd = new FormData()
      for (const f of picked) { const c = await compressImage(f); fd.append('photos', c, c.name || f.name) }
      const d = await apiForm(`/maintenance/tasks/${t.id}/photos`, fd)
      setDetail(d)
      notify(`${picked.length} photo(s) added`)
      onChanged?.()
    } catch (ex) {
      setError(ex.message)
    } finally {
      setBusy(false)
    }
  }

  const submit = async (e) => {
    e.preventDefault()
    setError('')
    const fd = new FormData()
    if (t.id) fd.append('task_id', t.id)
    else { fd.append('schedule_id', t.schedule_id); fd.append('due_date', t.due_date) }
    Object.entries(form).forEach(([k, v]) => fd.append(k, v))
    files.forEach((f) => fd.append('photos', f.file, f.file.name))
    setBusy(true)
    try {
      const d = await apiForm('/maintenance/complete', fd)
      notify('Service recorded – marked as done')
      setDetail(d)
      setFiles([])
      onChanged?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const action = async (fn, msg) => {
    setBusy(true)
    setError('')
    try {
      const d = await fn()
      notify(msg)
      setDetail(d.id ? await api(`/maintenance/tasks/${d.id}`) : d)
      setSkip(null)
      onChanged?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const title = t ? `${t.asset.name} · ${t.title}` : 'Maintenance job'
  const open = t && ['due', 'overdue', 'upcoming'].includes(t.status)
  const canManage = has('maintenance.skip')

  return (
    <Modal title={title} onClose={onClose} wide>
      {!t ? (error ? <Alert type="error">{error}</Alert> : <Spinner />) : (
        <div className="task-modal">
          <div className="task-head">
            <StatusBadge status={t.status} />
            <span className={`mt-kind kind-${t.kind}`}>{KIND_LABEL[t.kind]}{t.frequency_label ? ` · ${t.frequency_label}` : ''}</span>
            {t.kind === 'breakdown' && <span className={`prio prio-${t.priority}`}>{t.priority} priority</span>}
          </div>

          <dl className="task-facts">
            <div><dt>Asset</dt><dd>{t.asset.name}<span className="muted"> · {t.asset.category} / {t.asset.item}</span></dd></div>
            <div><dt>{t.kind === 'ppm' ? 'Period' : t.kind === 'breakdown' ? 'Reported' : 'Scheduled for'}</dt>
              <dd>{t.kind === 'ppm' ? `${fmtDate(t.period_start)} – ${fmtDate(t.due_date)}` : t.kind === 'breakdown' ? fmtDate(t.period_start) : fmtDate(t.due_date)}</dd></div>
            <div><dt>{t.kind === 'breakdown' ? 'Target date' : 'Due date'}</dt><dd>{fmtDate(t.due_date)}</dd></div>
            <div><dt>Assigned to</dt><dd>{t.assigned_user?.name || <span className="muted">Anyone with maintenance rights</span>}</dd></div>
            {t.vendor && <div><dt>AMC vendor</dt><dd>{t.vendor}</dd></div>}
            {t.created_by && t.kind !== 'ppm' && <div><dt>Raised by</dt><dd>{t.created_by}</dd></div>}
          </dl>
          {t.description && <div className="task-desc">{t.description}</div>}
          {t.checklist && (
            <div className="checklist">
              <div className="checklist-title"><ListChecks size={15} /> Checklist</div>
              <ul>{t.checklist.split('\n').filter(Boolean).map((l, i) => <li key={i}>{l}</li>)}</ul>
            </div>
          )}

          {t.status === 'done' && (
            <div className="done-card">
              <div className="done-title">Service completed on {fmtDate(t.done_date)}</div>
              <dl className="task-facts">
                <div><dt>Performed by</dt><dd>{t.performed_by}</dd></div>
                <div><dt>Result</dt><dd>{RESULT_LABEL[t.result] || t.result}</dd></div>
                <div><dt>Recorded by</dt><dd>{t.completed_by} · {fmtDateTime(t.completed_at)}</dd></div>
              </dl>
              {t.remarks && <div className="task-desc">{t.remarks}</div>}
              {(t.photos?.length > 0 || t.can_add_photos) && (
                <div className="photo-grid">
                  {t.photos?.map((p) => <AuthImage key={p.id} photoId={p.id} alt={p.name} />)}
                  {t.can_add_photos && (t.photos?.length || 0) < MAX_PHOTOS && (
                    <label className={`photo-add ${busy ? 'is-busy' : ''}`}>
                      {busy ? <span className="spinner" /> : <ImagePlus size={22} />}
                      <span>{t.photos?.length ? 'Add more' : 'Add photos'}</span>
                      <input type="file" accept="image/*" capture="environment" multiple disabled={busy}
                        onChange={(e) => { addLaterPhotos(e.target.files); e.target.value = '' }} />
                    </label>
                  )}
                </div>
              )}
            </div>
          )}
          {t.status === 'cancelled' && (
            <Alert type="info"><XCircle size={15} /> {t.kind === 'ppm' ? 'Skipped' : 'Cancelled'}{t.cancel_reason ? `: ${t.cancel_reason}` : ''}</Alert>
          )}

          {open && t.can_complete && (
            <form className="ppm-form" onSubmit={submit}>
              <h3><Camera size={16} /> {t.kind === 'ppm' ? 'PPM form' : 'Service form'}</h3>
              <div className="form-grid">
                <Field label="Date of service"><input type="date" value={form.done_date} max={todayISO()} onChange={set('done_date')} required /></Field>
                <Field label="Performed by" hint="Technician or AMC vendor"><input value={form.performed_by} onChange={set('performed_by')} required maxLength={128} /></Field>
                <Field label="Status / result" className="span-2">
                  <div className="result-seg">
                    {RESULTS.map(([v, l]) => (
                      <label key={v} className={`result-opt ${form.result === v ? 'on' : ''} res-${v}`}>
                        <input type="radio" name="result" value={v} checked={form.result === v} onChange={set('result')} /> {l}
                      </label>
                    ))}
                  </div>
                </Field>
                <Field label="Remarks (if any)" className="span-2"><textarea rows={3} value={form.remarks} onChange={set('remarks')} placeholder="Observations, parts replaced, readings…" /></Field>
              </div>
              <div className="field">
                <span className="field-label">Photos <span className="muted">· optional, up to {MAX_PHOTOS}</span></span>
                <div className="photo-grid">
                  {t.photos?.map((p) => <AuthImage key={p.id} photoId={p.id} alt={p.name} />)}
                  {files.map((f, i) => (
                    <div key={f.preview} className="photo-tile">
                      <img src={f.preview} alt={f.name} />
                      <button type="button" className="photo-remove" aria-label="Remove photo" onClick={() => setFiles((fs) => fs.filter((_, j) => j !== i))}><X size={14} /></button>
                    </div>
                  ))}
                  {existingPhotos + files.length < MAX_PHOTOS && (
                    <label className="photo-add">
                      <ImagePlus size={22} />
                      <span>Add photo</span>
                      <input type="file" accept="image/*" capture="environment" multiple onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
                    </label>
                  )}
                </div>
              </div>
              {error && <Alert type="error">{error}</Alert>}
              <div className="ppm-actions">
                <button className="btn btn-primary btn-lg" disabled={busy}>{busy ? 'Saving…' : <><CircleCheck size={17} /> Mark as done</>}</button>
              </div>
            </form>
          )}
          {open && !t.can_complete && (
            <Alert type="info">
              {t.status === 'upcoming' && t.kind === 'ppm' ? `This service can be recorded from ${fmtDate(t.period_start)}.`
                : `Only ${t.assigned_user?.name || 'the assigned user'} or an administrator can complete this job.`}
            </Alert>
          )}
          {!(open && t.can_complete) && error && <Alert type="error">{error}</Alert>}

          <div className="task-foot">
            {open && t.kind === 'ppm' && canManage && !skip && (
              <button className="btn btn-sm btn-ghost" onClick={() => setSkip({ reason: '' })}><SkipForward size={15} /> Skip this service</button>
            )}
            {open && t.kind !== 'ppm' && t.id && (
              <button className="btn btn-sm btn-danger-ghost" disabled={busy}
                onClick={() => { const reason = window.prompt('Reason for cancelling this job?'); if (reason !== null) action(() => api(`/maintenance/tasks/${t.id}/cancel`, { method: 'POST', body: { reason } }), 'Job cancelled') }}>
                <Trash2 size={15} /> Cancel job
              </button>
            )}
            {!open && t.id && canManage && (
              <button className="btn btn-sm btn-ghost" disabled={busy} onClick={() => window.confirm('Reopen this job? It will show as pending again.') && action(() => api(`/maintenance/tasks/${t.id}/reopen`, { method: 'POST' }), 'Job reopened')}>
                <RotateCcw size={15} /> Reopen
              </button>
            )}
          </div>
          {skip && (
            <div className="skip-box">
              <Field label="Reason for skipping (e.g. equipment shut down)"><input value={skip.reason} onChange={(e) => setSkip({ reason: e.target.value })} autoFocus /></Field>
              <div className="ppm-actions">
                <button className="btn btn-sm" onClick={() => setSkip(null)}>Back</button>
                <button className="btn btn-sm btn-danger" disabled={!skip.reason.trim() || busy}
                  onClick={() => action(() => api('/maintenance/skip', { method: 'POST', body: t.id ? { task_id: t.id, reason: skip.reason } : { schedule_id: t.schedule_id, due_date: t.due_date, reason: skip.reason } }), 'Service skipped')}>
                  Skip service
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </Modal>
  )
}
