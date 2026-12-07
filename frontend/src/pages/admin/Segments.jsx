import { useState } from 'react'
import { ArrowDown, ArrowUp } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ErrorBox, Field, Modal, PageHeader, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { useFetch } from '../../lib/useFetch'

/** Segment master: Malls, Business Parks, Residentials … Order here = order in the consolidated reports. */
export default function Segments() {
  const { notify, reloadSession } = useApp()
  const { data, error, loading, reload, setData } = useFetch('/admin/segments')
  const [edit, setEdit] = useState(null) // {id?, name, is_active, has_footfall}; no id = new segment
  const [busy, setBusy] = useState(false)

  const run = async (fn, msg) => {
    setBusy(true)
    try {
      const r = await fn()
      notify(r?.message || msg)
      reload()
      return true
    } catch (e) {
      notify(e.message, 'error')
      return false
    } finally {
      setBusy(false)
    }
  }

  const save = async (e) => {
    e.preventDefault()
    const n = edit.name.trim()
    if (!edit.id) {
      if (await run(() => api('/admin/segments', { method: 'POST', body: { name: n, is_active: edit.is_active, has_footfall: edit.has_footfall } }), `Segment ${n} added`)) setEdit(null)
      return
    }
    const ok = await run(() => api(`/admin/segments/${edit.id}`, { method: 'PUT', body: { name: edit.name.trim(), is_active: edit.is_active, has_footfall: edit.has_footfall } }),
      edit.name.trim() !== edit.original ? `Renamed to ${edit.name.trim()}${edit.projects ? ` – ${edit.projects} project${edit.projects > 1 ? 's' : ''} moved with it` : ''}` : 'Segment updated')
    if (ok) { setEdit(null); reloadSession() }
  }
  const toggle = (s) => run(() => api(`/admin/segments/${s.id}`, { method: 'PUT', body: { is_active: !s.is_active } }),
    s.is_active ? `${s.name} marked inactive` : `${s.name} is active again`)
  /** Footfall & parking on / off for the segment's projects (saved data is kept either way). */
  const footfall = (s, on) => {
    if (!on && s.projects && !window.confirm(`Turn off Footfall & parking for ${s.name}?

Its ${s.projects} project${s.projects > 1 ? 's' : ''} will then have only Manpower and Equipment – footfall entry, reports, alerts and emails stop for ${s.projects > 1 ? 'them' : 'it'}. Footfall already saved is kept and comes back if you tick it again.`)) return
    run(() => api(`/admin/segments/${s.id}`, { method: 'PUT', body: { has_footfall: on } }),
      on ? `${s.name}: footfall & parking switched on` : `${s.name}: footfall & parking switched off`)
      .then((ok) => ok && reloadSession()) // menus follow straight away
  }
  const remove = (s) => {
    if (!window.confirm(`Delete the segment "${s.name}"?`)) return
    run(() => api(`/admin/segments/${s.id}`, { method: 'DELETE' }), 'Segment deleted')
  }
  const move = async (i, dir) => {
    const list = [...data]
    const j = i + dir
    if (j < 0 || j >= list.length) return
    ;[list[i], list[j]] = [list[j], list[i]]
    setData(list) // instant feedback; the server answer replaces it
    try {
      setData(await api('/admin/segments/order', { method: 'PUT', body: { ids: list.map((s) => s.id) } }))
    } catch (e) {
      notify(e.message, 'error')
      reload()
    }
  }

  return (
    <>
      <PageHeader eyebrow="Masters" title="Segments"
        subtitle="Groups of projects such as Malls, Business Parks and Residentials. The order here is the order in the consolidated email / Excel reports. Tick Footfall & parking for segments whose projects keep it (malls) – the others have only Manpower and Equipment.">
        <button className="btn btn-primary" onClick={() => setEdit({ name: '', is_active: true, has_footfall: false, original: '' })}>+ Add segment</button>
      </PageHeader>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && (
        <div className="card">
          <table className="table">
            <thead><tr><th className="seg-order">Order</th><th>Segment</th><th>Projects</th><th>Footfall &amp; parking</th><th>Status</th><th></th></tr></thead>
            <tbody>
              {data.map((s, i) => (
                <tr key={s.id} className={s.is_active ? '' : 'is-inactive'}>
                  <td className="seg-order"><div className="seg-order-in">
                    <span className="seg-pos">{i + 1}</span>
                    <button type="button" className="icon-btn" onClick={() => move(i, -1)} disabled={i === 0} aria-label={`Move ${s.name} up`}><ArrowUp size={15} /></button>
                    <button type="button" className="icon-btn" onClick={() => move(i, 1)} disabled={i === data.length - 1} aria-label={`Move ${s.name} down`}><ArrowDown size={15} /></button>
                  </div></td>
                  <td><strong>{s.name}</strong></td>
                  <td>
                    {s.projects
                      ? <span title={s.project_codes.join(', ')}>{s.projects} project{s.projects > 1 ? 's' : ''} <span className="muted">· {s.project_codes.slice(0, 6).join(', ')}{s.projects > 6 ? '…' : ''}</span></span>
                      : <span className="muted">None</span>}
                  </td>
                  <td>
                    <label className="check" title={s.has_footfall ? "Footfall & parking entry and reports for this segment's projects" : "Only manpower and equipment for this segment's projects"}>
                      <input type="checkbox" checked={!!s.has_footfall} disabled={busy} onChange={(e) => footfall(s, e.target.checked)}
                        aria-label={`Footfall & parking for ${s.name}`} /> {s.has_footfall ? 'Yes' : <span className="muted">No</span>}
                    </label>
                  </td>
                  <td>{s.is_active ? <span className="pill pill-good">Active</span> : <span className="pill">Inactive</span>}</td>
                  <td className="actions">
                    <button className="btn btn-sm" onClick={() => setEdit({ ...s, original: s.name })}>Edit</button>
                    <button className="btn btn-sm" onClick={() => toggle(s)} disabled={busy}>{s.is_active ? 'Deactivate' : 'Activate'}</button>
                    <button className="btn btn-sm btn-danger-ghost" onClick={() => remove(s)} disabled={busy}
                      title={s.projects ? 'Projects use this segment – move them first, or deactivate it' : ''}>Delete</button>
                  </td>
                </tr>
              ))}
              {!data.length && <tr><td colSpan={6} className="center muted">No segments yet</td></tr>}
            </tbody>
          </table>
          <p className="muted seg-note">
            Projects choose their segment in <Link to="/admin/malls">Masters → Projects</Link>. Inactive segments are hidden from that list
            but projects already in them keep it. A segment that projects use cannot be deleted.
          </p>
        </div>
      )}
      {edit && (
        <Modal title={edit.id ? `Edit segment – ${edit.original}` : 'Add segment'} onClose={() => setEdit(null)}
          footer={<><button className="btn" onClick={() => setEdit(null)}>Cancel</button><button className="btn btn-primary" form="seg-form" disabled={busy || !edit.name.trim()}>Save</button></>}>
          <form id="seg-form" className="form-stack" onSubmit={save}>
            <Field label="Name" hint={edit.projects ? `Renaming also renames it on its ${edit.projects} project${edit.projects > 1 ? 's' : ''} and in reports.` : undefined}>
              <input autoFocus value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} required maxLength={32}
                placeholder="e.g. Hospitals, Hotels, Offices" />
            </Field>
            <label className="check"><input type="checkbox" checked={!!edit.has_footfall} onChange={(e) => setEdit({ ...edit, has_footfall: e.target.checked })} /> Footfall &amp; parking <span className="muted">(malls – without it, projects have only Manpower and Equipment)</span></label>
            <label className="check"><input type="checkbox" checked={edit.is_active} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} /> Active</label>
          </form>
        </Modal>
      )}
    </>
  )
}
