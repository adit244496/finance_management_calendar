import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Lock, UploadCloud } from 'lucide-react'
import RightsPicker from '../../components/RightsPicker'
import { Alert, ErrorBox, Field, Modal, PageHeader, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { useFetch } from '../../lib/useFetch'

const blank = () => ({ name: '', description: '', is_admin: false, backdate_days: 3, perms: new Set() })

export default function Roles() {
  const { notify, reloadSession, isAdmin, user } = useApp()
  const { data, error, loading, reload } = useFetch('/admin/roles')
  const { data: catalogue } = useFetch('/admin/permissions')
  const [edit, setEdit] = useState(null)
  const set = (k, v) => setEdit((e) => ({ ...e, [k]: v }))
  const adminRoles = (data || []).filter((r) => r.is_admin).length
  const wasAdmin = !!(edit?.id && (data || []).find((r) => r.id === edit.id)?.is_admin)
  const onlyAdminRole = wasAdmin && adminRoles <= 1
  const mine = useMemo(() => (isAdmin ? null : new Set(user?.permissions?.perms || [])), [isAdmin, user])
  const label = useMemo(() => Object.fromEntries((catalogue?.groups || []).flatMap((g) => g.items.map((i) => [i.key, i.label]))), [catalogue])

  const save = async (e) => {
    e.preventDefault()
    try {
      const body = { ...edit, perms: [...edit.perms], backdate_days: edit.backdate_days === '' ? null : edit.backdate_days }
      if (edit.id) await api(`/admin/roles/${edit.id}`, { method: 'PUT', body })
      else await api('/admin/roles', { method: 'POST', body })
      notify('Role saved')
      setEdit(null)
      reload()
      reloadSession()
    } catch (err) {
      notify(err.message, 'error')
    }
  }
  const remove = async (r) => {
    if (!window.confirm(`Delete role "${r.name}"?`)) return
    try {
      await api(`/admin/roles/${r.id}`, { method: 'DELETE' })
      notify('Role deleted')
      reload()
    } catch (err) {
      notify(err.message, 'error')
    }
  }

  return (
    <>
      <PageHeader eyebrow="Administration" title="Roles & permissions" subtitle="Choose exactly which features each role can use">
        <Link className="btn" to="/admin/bulk-upload?only=roles" title="Create many roles from one Excel file"><UploadCloud size={15} /> Bulk upload roles</Link>
        <button className="btn btn-primary" onClick={() => setEdit(blank())}>+ Add role</button>
      </PageHeader>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && catalogue && (
        <div className="card table-scroll">
          <table className="table roles-table">
            <thead>
              <tr>
                <th>Role</th>
                {catalogue.groups.map((g) => <th key={g.name}>{g.name}</th>)}
                <th>Back-dating</th><th className="num">Users</th><th></th>
              </tr>
            </thead>
            <tbody>
              {data.map((r) => {
                const has = new Set(r.perms)
                return (
                  <tr key={r.id}>
                    <td><strong>{r.name}</strong>{r.is_admin && <span className="pill pill-accent small">Admin</span>}<div className="muted small">{r.description}</div></td>
                    {catalogue.groups.map((g) => {
                      const on = g.items.filter((i) => has.has(i.key))
                      return (
                        <td key={g.name} title={on.map((i) => i.label).join('\n') || 'None'}>
                          {r.is_admin ? <span className="pill pill-accent">All</span>
                            : on.length ? <span className={`pill ${on.length === g.items.length ? 'pill-good' : ''}`}>{on.length} of {g.items.length}</span>
                              : <span className="muted">—</span>}
                        </td>
                      )
                    })}
                    <td>{r.is_admin || r.backdate_days == null ? 'Unlimited' : `${r.backdate_days} day(s)`}</td>
                    <td className="num">{r.user_count}</td>
                    <td className="actions">
                      {!isAdmin && r.is_admin ? (
                        <span className="pill" title="Only an administrator can edit or delete the Administrator role"><Lock size={11} aria-hidden /> Administrators only</span>
                      ) : <>
                        <button className="btn btn-sm" onClick={() => setEdit({ ...r, perms: new Set(r.perms), backdate_days: r.backdate_days ?? '' })}>Edit</button>
                        {r.is_admin && adminRoles <= 1
                          ? <button className="btn btn-sm btn-danger-ghost" disabled title="The only administrator role cannot be deleted">Delete</button>
                          : <button className="btn btn-sm btn-danger-ghost" disabled={r.user_count > 0} title={r.user_count > 0 ? 'Assigned to users – reassign them first' : undefined} onClick={() => remove(r)}>Delete</button>}
                      </>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      {edit && catalogue && (
        <Modal wide title={edit.id ? `Edit role – ${edit.name}` : 'Add role'} onClose={() => setEdit(null)}
          footer={<><button className="btn" onClick={() => setEdit(null)}>Cancel</button><button className="btn btn-primary" form="role-form">Save</button></>}>
          <form id="role-form" className="form-stack" onSubmit={save}>
            <div className="form-grid">
              <Field label="Role name"><input value={edit.name} onChange={(e) => set('name', e.target.value)} required /></Field>
              <Field label="Back-dated entry window (days)" hint="Past days users can fill or change. 0 = today only; empty = unlimited.">
                <input type="number" min="0" value={edit.backdate_days ?? ''} disabled={edit.is_admin} onChange={(e) => set('backdate_days', e.target.value === '' ? '' : Number(e.target.value))} />
              </Field>
              <Field label="Description" className="span-2"><input value={edit.description} onChange={(e) => set('description', e.target.value)} /></Field>
            </div>
            <label className="check">
              <input type="checkbox" checked={edit.is_admin} disabled={!isAdmin || onlyAdminRole} onChange={(e) => set('is_admin', e.target.checked)} />
              <span><strong>Administrator</strong> – every feature, on the projects assigned to each user{!isAdmin && <span className="muted small"> (only administrators can give this)</span>}{isAdmin && onlyAdminRole && <span className="muted small"> (always on – this is the only administrator role, so it cannot be deactivated or deleted)</span>}</span>
            </label>
            {edit.is_admin
              ? <Alert type="info">Administrators can use every feature below – on the projects assigned to them on the Users page.</Alert>
              : (
                <>
                  {!isAdmin && <Alert type="info">You can only give rights you have yourself; others are locked. System &amp; data, AI assistant settings and Alert control centre can be given or taken away only by an administrator.</Alert>}
                  <RightsPicker catalogue={catalogue} value={edit.perms} onChange={(v) => set('perms', v)} mine={mine} />
                  <div className="muted small">Selected: {[...edit.perms].map((k) => label[k]).filter(Boolean).join(' · ') || 'nothing yet'}</div>
                </>
              )}
          </form>
        </Modal>
      )}
    </>
  )
}
