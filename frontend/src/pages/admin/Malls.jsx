import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ErrorBox, Field, Modal, PageHeader, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { useFetch } from '../../lib/useFetch'

const NEW_SEG = '__new__' // "+ New segment…" choice in the Segment dropdown

export default function Malls() {
  const { notify, reloadSession } = useApp()
  const { data, error, loading, reload } = useFetch('/admin/malls')
  const { data: segs, reload: reloadSegs } = useFetch('/admin/segments')
  const activeSegs = (segs || []).filter((s) => s.is_active).map((s) => s.name)
  const defaultSeg = activeSegs.includes('Malls') ? 'Malls' : activeSegs[0] || 'Malls'
  // active segments, plus the project's current one if it has since been made inactive
  const segOptions = (cur) => (cur && !activeSegs.includes(cur) ? [...activeSegs, cur] : activeSegs.length ? activeSegs : [cur || 'Malls'])
  const [edit, setEdit] = useState(null)
  const [busy, setBusy] = useState(false)
  /** Does the segment keep footfall & parking (Masters → Segments tick)? */
  const ffOf = (name) => !!(segs || []).find((s) => s.name === (name || 'Malls'))?.has_footfall

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      let body = edit
      if (edit.segment === NEW_SEG) { // create the segment first, then save the project in it
        const name = (edit.newSegment || '').trim()
        if (!name) throw new Error('Type the name of the new segment')
        const seg = await api('/admin/segments', { method: 'POST', body: { name } })
        reloadSegs()
        body = { ...edit, segment: seg.name }
        setEdit(body)
        notify(`Segment ${seg.name} added`)
      }
      if (edit.id) await api(`/admin/malls/${edit.id}`, { method: 'PUT', body })
      else await api('/admin/malls', { method: 'POST', body })
      notify(edit.id ? 'Project updated' : 'Project created')
      setEdit(null)
      reload()
      reloadSession()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  const remove = async (m) => {
    if (!window.confirm(`Delete ${m.name}? Projects with saved reports are deactivated instead.`)) return
    try {
      const r = await api(`/admin/malls/${m.id}`, { method: 'DELETE' })
      notify(r.message)
      reload()
      reloadSession()
    } catch (err) {
      notify(err.message, 'error')
    }
  }

  return (
    <>
      <PageHeader eyebrow="Masters" title="Projects" subtitle="Units covered by the daily status reports – malls, business parks, residentials … Footfall & parking is kept only for segments ticked in Masters → Segments.">
        <button className="btn btn-primary" onClick={() => setEdit({ code: '', name: '', city: '', segment: defaultSeg, is_active: true })}>+ Add project</button>
      </PageHeader>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && (
        <div className="card">
          <table className="table">
            <thead><tr><th>Code</th><th>Name</th><th>City</th><th>Segment</th><th>Daily reports</th><th className="num">Posts</th><th className="num">Equipment</th><th>Status</th><th></th></tr></thead>
            <tbody>
              {data.map((m) => (
                <tr key={m.id}>
                  <td><strong>{m.code}</strong></td><td>{m.name}</td><td>{m.city}</td><td><span className="pill pill-accent">{m.segment || 'Malls'}</span></td>
                  <td>{ffOf(m.segment) ? 'Footfall, manpower, equipment' : <span className="muted">Manpower, equipment</span>}</td>
                  <td className="num">{m.posts}</td><td className="num">{m.equipment}</td>
                  <td>{m.is_active ? <span className="pill pill-good">Active</span> : <span className="pill">Inactive</span>}</td>
                  <td className="actions">
                    <Link className="btn btn-sm" to={`/admin/mall-config?mall=${m.id}`}>Configure</Link>
                    <button className="btn btn-sm" onClick={() => setEdit(m)}>Edit</button>
                    <button className="btn btn-sm btn-danger-ghost" onClick={() => remove(m)}>Delete</button>
                  </td>
                </tr>
              ))}
              {!data.length && <tr><td colSpan={9} className="center muted">No projects yet</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      {edit && (
        <Modal title={edit.id ? 'Edit project' : 'Add project'} onClose={() => setEdit(null)}
          footer={<><button className="btn" onClick={() => setEdit(null)}>Cancel</button><button className="btn btn-primary" form="mall-form" disabled={busy}>Save</button></>}>
          <form id="mall-form" className="form-stack" onSubmit={save}>
            <Field label="Code" hint="Short unique code, e.g. CCM"><input value={edit.code} onChange={(e) => setEdit({ ...edit, code: e.target.value })} required maxLength={32} /></Field>
            <Field label="Name"><input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} required /></Field>
            <Field label="City"><input value={edit.city} onChange={(e) => setEdit({ ...edit, city: e.target.value })} /></Field>
            <Field label="Segment" hint={<>Groups projects in the consolidated email / Excel reports{edit.segment && edit.segment !== NEW_SEG ? (ffOf(edit.segment) ? ' · keeps footfall & parking' : ' · manpower & equipment only (no footfall)') : ''} · <Link to="/admin/segments">Manage segments</Link></>}>
              <select value={edit.segment || defaultSeg} onChange={(e) => setEdit({ ...edit, segment: e.target.value })}>
                {segOptions(edit.segment === NEW_SEG ? '' : edit.segment).map((s) => <option key={s} value={s}>{s}{activeSegs.includes(s) ? '' : ' (inactive)'}</option>)}
                <option value={NEW_SEG}>+ New segment…</option>
              </select>
            </Field>
            {edit.segment === NEW_SEG && (
              <Field label="New segment name" hint="Created when you save, and added to Masters → Segments">
                <input autoFocus value={edit.newSegment || ''} onChange={(e) => setEdit({ ...edit, newSegment: e.target.value })}
                  required maxLength={32} placeholder="e.g. Hospitals, Hotels, Offices" />
              </Field>
            )}
            <label className="check"><input type="checkbox" checked={edit.is_active} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} /> Active</label>
          </form>
        </Modal>
      )}
    </>
  )
}
