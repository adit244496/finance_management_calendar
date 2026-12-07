import { useState } from 'react'
import { ErrorBox, Field, Modal, PageHeader, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { useFetch } from '../../lib/useFetch'

/** Master: companies / legal entities that hold the licences (picked on each compliance record). */
export default function Companies() {
  const { notify } = useApp()
  const { data, error, loading, reload } = useFetch('/compliance/companies')
  const [edit, setEdit] = useState(null)
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setEdit({ ...edit, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      if (edit.id) await api(`/compliance/companies/${edit.id}`, { method: 'PUT', body: edit })
      else await api('/compliance/companies', { method: 'POST', body: edit })
      notify(edit.id ? 'Company updated' : `Company ${edit.name} added`)
      setEdit(null)
      reload()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  const remove = async (c) => {
    if (!window.confirm(`Delete the company "${c.name}"?`)) return
    try {
      notify((await api(`/compliance/companies/${c.id}`, { method: 'DELETE' })).message)
      reload()
    } catch (err) {
      notify(err.message, 'error')
    }
  }

  return (
    <>
      <PageHeader eyebrow="Masters" title="Companies" subtitle="Companies / legal entities that hold the licences – chosen when a compliance record is added or edited">
        <button className="btn btn-primary" onClick={() => setEdit({ name: '', code: '', is_active: true })}>+ Add company</button>
      </PageHeader>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && (
        <div className="card">
          <table className="table">
            <thead><tr><th>Company</th><th>Short code</th><th className="num">Compliance records</th><th>Status</th><th /></tr></thead>
            <tbody>
              {data.map((c) => (
                <tr key={c.id} className={c.is_active ? '' : 'is-inactive'}>
                  <td><strong>{c.name}</strong></td>
                  <td>{c.code || <span className="muted">—</span>}</td>
                  <td className="num">{c.records}</td>
                  <td>{c.is_active ? <span className="pill pill-good">Active</span> : <span className="pill">Inactive</span>}</td>
                  <td className="actions">
                    <button className="btn btn-sm" onClick={() => setEdit({ ...c })}>Edit</button>
                    <button className="btn btn-sm btn-danger-ghost" onClick={() => remove(c)} title={c.records ? 'In use – mark it inactive instead' : ''}>Delete</button>
                  </td>
                </tr>
              ))}
              {!data.length && <tr><td colSpan={5} className="center muted">No companies yet – add the companies that hold your licences.</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      {edit && (
        <Modal title={edit.id ? `Edit company – ${edit.name}` : 'Add company'} onClose={() => setEdit(null)}
          footer={<><button className="btn" onClick={() => setEdit(null)}>Cancel</button><button className="btn btn-primary" form="co-form" disabled={busy}>Save</button></>}>
          <form id="co-form" className="form-stack" onSubmit={save}>
            <Field label="Company name"><input autoFocus value={edit.name} onChange={set('name')} required maxLength={160} /></Field>
            <Field label="Short code" hint="Shown in the register and the Excel matrix"><input value={edit.code} onChange={set('code')} maxLength={20} /></Field>
            <label className="check"><input type="checkbox" checked={edit.is_active} onChange={set('is_active')} /> Active (can be chosen on new records)</label>
          </form>
        </Modal>
      )}
    </>
  )
}
