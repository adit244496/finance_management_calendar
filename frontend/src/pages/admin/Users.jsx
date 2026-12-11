import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronDown, Lock, Sparkles, UploadCloud } from 'lucide-react'
import RightsPicker, { expandRights } from '../../components/RightsPicker'
import { Alert, ErrorBox, Field, Modal, PageHeader, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtDateTime } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

export default function Users() {
  const { notify, user: me, reloadSession, isAdmin } = useApp()
  const { data: catalogue } = useFetch('/admin/permissions')
  const [showRights, setShowRights] = useState(false)
  const mine = useMemo(() => (isAdmin ? null : new Set(me?.permissions?.perms || [])), [isAdmin, me])
  const { data, error, loading, reload } = useFetch('/admin/users')
  const { data: roles } = useFetch('/admin/roles')
  const { data: malls } = useFetch('/admin/malls')
  const [edit, setEdit] = useState(null)
  const [q, setQ] = useState('')
  const set = (k, v) => setEdit((e) => ({ ...e, [k]: v }))
  const editRole = roles?.find((r) => r.id === Number(edit?.role_id))
  // roles with System & data / AI assistant settings / Alert control centre: only administrators give them
  const adminOnly = useMemo(() => new Set(catalogue?.admin_only || []), [catalogue])
  const lockedRole = (r) => r.perms?.some((k) => adminOnly.has(k))

  const filtered = useMemo(() => (data || []).filter((u) =>
    `${u.username} ${u.full_name} ${u.role_name} ${u.mall_names.join(' ')}`.toLowerCase().includes(q.toLowerCase())), [data, q])

  const save = async (e) => {
    e.preventDefault()
    try {
      const roleRights = new Set(editRole?.perms || [])
      const body = {
        ...edit, role_id: Number(edit.role_id), extra_perms: [...(edit.extra || [])].filter((k) => !roleRights.has(k)),
        removed_perms: editRole?.is_admin ? [] : [...(edit.removed || [])].filter((k) => roleRights.has(k))
      }
      delete body.extra
      delete body.removed
      if (edit.id) await api(`/admin/users/${edit.id}`, { method: 'PUT', body })
      else await api('/admin/users', { method: 'POST', body })
      notify('User saved')
      setEdit(null)
      reload()
      if (edit.id === me.id) reloadSession()
    } catch (err) {
      notify(err.message, 'error')
    }
  }
  const remove = async (u) => {
    if (!window.confirm(`Delete user "${u.username}"? Consider deactivating instead.`)) return
    try {
      await api(`/admin/users/${u.id}`, { method: 'DELETE' })
      notify('User deleted')
      reload()
    } catch (err) {
      notify(err.message, 'error')
    }
  }
  const unlock = async (u) => {
    try {
      await api(`/admin/users/${u.id}/unlock`, { method: 'POST' })
      notify(`${u.username} unlocked`)
      reload()
    } catch (err) {
      notify(err.message, 'error')
    }
  }
  const toggleMall = (id) => set('mall_ids', edit.mall_ids.includes(id) ? edit.mall_ids.filter((m) => m !== id) : [...edit.mall_ids, id])

  return (
    <>
      <PageHeader eyebrow="Administration" title="Users" subtitle="Logins, roles and project assignment">
        <input type="search" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search users" />
        <Link className="btn" to="/admin/bulk-upload?only=users" title="Create or update many users from one Excel file"><UploadCloud size={15} /> Bulk upload users</Link>
        <button className="btn btn-primary" onClick={() => { setShowRights(false); setEdit({ username: '', full_name: '', email: '', reminder_digest: false, password: '', role_id: (roles || []).find((r) => isAdmin || !(r.is_admin || lockedRole(r)))?.id || '', mall_ids: [], is_active: true, must_change_password: true, extra: new Set(), removed: new Set() }) }}>+ Add user</button>
      </PageHeader>
      <ErrorBox error={error} onRetry={reload} />
      {data && (() => {
        const missing = data.filter((u) => u.is_active && !u.email)
        return missing.length > 0 && (
          <Alert type="warning">
            {missing.length} active user{missing.length > 1 ? 's have' : ' has'} no email address, so they get compliance reminders and
            scheduled reports only in the app (the bell): {missing.map((u) => u.full_name || u.username).join(', ')}. Use <strong>Edit</strong> to add one.
          </Alert>
        )
      })()}
      {loading && !data && <Spinner />}
      {data && (
        <div className="card table-scroll">
          <table className="table">
            <thead><tr><th>Username</th><th>Name</th><th>Email</th><th>Role</th><th>Projects</th><th>Status</th><th>Last login</th><th></th></tr></thead>
            <tbody>
              {filtered.map((u) => (
                <tr key={u.id}>
                  <td><strong>{u.username}</strong></td>
                  <td>{u.full_name}</td>
                  <td>{u.email
                    ? <>{u.email}{u.reminder_digest && <div className="muted small">Reminders: one email a day</div>}</>
                    : <span className="pill pill-warning" title="No compliance reminder or report emails">No email</span>}</td>
                  <td>{u.role_name}{u.extra_perms?.length > 0 && <span className="pill pill-accent small" title={u.extra_perms.join(', ')}><Sparkles size={11} aria-hidden /> +{u.extra_perms.length} extra</span>}{u.removed_perms?.length > 0 && <span className="pill pill-warning small" title={'Taken away from this user: ' + u.removed_perms.join(', ')}>−{u.removed_perms.length} removed</span>}</td>
                  <td>{u.mall_names.join(', ') || <span className="text-critical">None</span>}</td>
                  <td>
                    {u.is_active ? <span className="pill pill-good">Active</span> : <span className="pill">Disabled</span>}
                    {u.is_locked && <span className="pill pill-critical"><span aria-hidden>!</span> Locked</span>}
                    {u.must_change_password && <span className="pill pill-warning" title="Must set a new password at next sign-in">Temp password</span>}
                  </td>
                  <td className="small">{fmtDateTime(u.last_login)}</td>
                  <td className="actions">
                    {!isAdmin && u.is_admin ? (
                      <span className="pill" title="Only an administrator can edit, delete or unlock a user with the Administrator role"><Lock size={11} aria-hidden /> Administrators only</span>
                    ) : <>
                      {u.is_locked && <button className="btn btn-sm" onClick={() => unlock(u)}>Unlock</button>}
                      <button className="btn btn-sm" onClick={() => { setShowRights((u.extra_perms || []).length + (u.removed_perms || []).length > 0); setEdit({ ...u, original_role_id: u.role_id, password: '', must_change_password: true, extra: new Set(u.extra_perms || []), removed: new Set(u.removed_perms || []) }) }}>Edit</button>
                      {u.id !== me.id && <button className="btn btn-sm btn-danger-ghost" onClick={() => remove(u)}>Delete</button>}
                    </>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {edit && (
        <Modal title={edit.id ? `Edit user – ${edit.username}` : 'Add user'} onClose={() => setEdit(null)} wide
          footer={<><button className="btn" onClick={() => setEdit(null)}>Cancel</button><button className="btn btn-primary" form="user-form">Save</button></>}>
          <form id="user-form" className="form-grid" onSubmit={save}>
            <Field label="Username"><input value={edit.username} onChange={(e) => set('username', e.target.value)} required autoComplete="off" /></Field>
            <Field label="Full name"><input value={edit.full_name} onChange={(e) => set('full_name', e.target.value)} /></Field>
            <Field label="Email" hint="Compliance reminders and scheduled reports are sent here">
              <input type="email" value={edit.email || ''} onChange={(e) => set('email', e.target.value)} placeholder="name@ambujaneotia.com" />
            </Field>
            <Field label="Compliance reminder emails" hint="In-app reminders (the bell) always arrive at once">
              <select value={edit.reminder_digest ? 'digest' : 'each'} onChange={(e) => set('reminder_digest', e.target.value === 'digest')} disabled={!edit.email}>
                <option value="each">Each reminder as it happens</option>
                <option value="digest">One email a day (summary)</option>
              </select>
            </Field>
            <Field label={edit.id ? 'Reset password' : 'Temporary password'} hint={edit.id ? 'Leave blank to keep the current password' : '8+ characters with letters and numbers'}>
              <input type="password" value={edit.password} onChange={(e) => set('password', e.target.value)} required={!edit.id} minLength={8} autoComplete="new-password" />
            </Field>
            <Field label="Role">
              <select value={edit.role_id} onChange={(e) => set('role_id', e.target.value)} required>
                {(roles || []).map((r) => <option key={r.id} value={r.id} disabled={!isAdmin && (r.is_admin || (lockedRole(r) && r.id !== edit.original_role_id))}>{r.name}{!isAdmin && (r.is_admin || (lockedRole(r) && r.id !== edit.original_role_id)) ? ' (administrators only)' : ''}</option>)}
              </select>
            </Field>
            <div className="field-check check-stack">
              <label className="check"><input type="checkbox" checked={edit.is_active} onChange={(e) => set('is_active', e.target.checked)} /> Account active</label>
              {(edit.password || !edit.id) && edit.id !== me.id && (
                <label className="check"><input type="checkbox" checked={edit.must_change_password !== false} onChange={(e) => set('must_change_password', e.target.checked)} /> Require password change at next sign-in</label>
              )}
            </div>
            <div className="span-2">
              <div className="field-label">Projects <span className="muted small">– the user sees and works with only these (administrators too)</span></div>
              <div className="check-grid">
                {(malls || []).map((m) => (
                  <label key={m.id} className="check">
                    <input type="checkbox" checked={edit.mall_ids.includes(m.id)} onChange={() => toggleMall(m.id)} /> {m.name} {!m.is_active && <span className="pill small">Inactive</span>}
                  </label>
                ))}
              </div>
            </div>
            {catalogue && !editRole?.is_admin && (
              <div className="span-2 extra-rights">
                <button type="button" className="extra-rights-toggle" onClick={() => setShowRights((s) => !s)} aria-expanded={showRights}>
                  <Sparkles size={15} aria-hidden /> Extra / removed rights for this user
                  <span className="muted small">{[(edit.extra?.size || 0) && `${edit.extra.size} extra`, ([...(edit.removed || [])].filter((k) => expandRights(editRole?.perms || []).has(k)).length || 0) && `${[...edit.removed].filter((k) => expandRights(editRole?.perms || []).has(k)).length} removed`].filter(Boolean).join(' · ') || 'none – only the rights of the role'}</span>
                  <ChevronDown size={15} className={`chev ${showRights ? 'open' : ''}`} aria-hidden />
                </button>
                {showRights && (
                  <>
                    <p className="muted small">Tagged <strong>role</strong> = comes from the role <strong>{editRole?.name}</strong>; untick one to take it away from this person only (tagged <strong>removed</strong>). Tick more to give only this person extra features.</p>
                    <RightsPicker catalogue={catalogue} value={edit.extra || new Set()} onChange={(v) => set('extra', v)}
                      fixed={expandRights(editRole?.perms || [])} mine={mine}
                      removed={edit.removed || new Set()} onRemovedChange={(v) => set('removed', v)} />
                  </>
                )}
              </div>
            )}
          </form>
        </Modal>
      )}
    </>
  )
}
