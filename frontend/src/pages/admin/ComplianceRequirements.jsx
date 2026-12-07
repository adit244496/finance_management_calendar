import { useState } from 'react'
import { Plus } from 'lucide-react'
import { ErrorBox, Field, Modal, PageHeader, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { useFetch } from '../../lib/useFetch'

const VALIDITY = [['', 'Not set'], ['one_time', 'One time'], ['years', 'Years'], ['months', 'Months']]

/** Master: compliance categories (scope of work) and the licences / approvals / policies in each – the checklist
 * projects pick from. */
export default function ComplianceRequirements() {
  const { notify } = useApp()
  const { data, error, loading, reload } = useFetch('/compliance/requirements')
  const [req, setReq] = useState(null)
  const [cat, setCat] = useState(null)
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
  const saveCat = async (e) => {
    e.preventDefault()
    const ok = await run(() => (cat.id ? api(`/compliance/categories/${cat.id}`, { method: 'PUT', body: cat }) : api('/compliance/categories', { method: 'POST', body: cat })),
      cat.id ? 'Category updated' : `Category ${cat.name} added`)
    if (ok) setCat(null)
  }
  const saveReq = async (e) => {
    e.preventDefault()
    const ok = await run(() => (req.id ? api(`/compliance/requirements/${req.id}`, { method: 'PUT', body: req }) : api('/compliance/requirements', { method: 'POST', body: req })),
      req.id ? 'Requirement updated' : `${req.name} added`)
    if (ok) setReq(null)
  }
  const del = (path, name) => window.confirm(`Delete ${name}?`) && run(() => api(path, { method: 'DELETE' }))
  const setR = (k) => (e) => setReq({ ...req, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })

  return (
    <>
      <PageHeader eyebrow="Masters" title="Compliance requirements"
        subtitle="Categories and the statutory licences, approvals, NOCs and insurance policies a project may need – the checklist used in the compliance register">
        <button className="btn" onClick={() => setCat({ name: '', is_active: true })}>+ Add category</button>
        <button className="btn btn-primary" onClick={() => setReq({ category_id: data?.categories[0]?.id || '', name: '', authority: '', act: '', validity: '', validity_n: '', is_active: true })}
          disabled={!data?.categories.length}><Plus size={15} /> Add requirement</button>
      </PageHeader>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && !data.categories.length && (
        <div className="card"><p className="center muted">No categories yet. Start with the scopes of work you track – for example Building clearances, Fire, Lifts, Escalators, DG, Insurance, Labour, Trade licence – then add the licences in each.</p></div>
      )}
      {data && data.categories.map((c) => {
        const rows = data.requirements.filter((r) => r.category_id === c.id)
        return (
          <section key={c.id} className={`card ${c.is_active ? '' : 'is-muted'}`}>
            <div className="card-head">
              <div><h3>{c.name}{!c.is_active && <span className="pill">Inactive</span>}</h3><div className="card-sub">{rows.length} requirement{rows.length === 1 ? '' : 's'} · {c.records} record{c.records === 1 ? '' : 's'} in the register</div></div>
              <div className="actions">
                <button className="btn btn-sm" onClick={() => setReq({ category_id: c.id, name: '', authority: '', act: '', validity: '', validity_n: '', is_active: true })}>+ Requirement</button>
                <button className="btn btn-sm" onClick={() => setCat({ ...c })}>Edit</button>
                <button className="btn btn-sm btn-danger-ghost" disabled={busy} onClick={() => del(`/compliance/categories/${c.id}`, `the category "${c.name}" and its requirements`)}
                  title={c.records ? 'In use – mark it inactive instead' : ''}>Delete</button>
              </div>
            </div>
            {rows.length > 0 && (
              <table className="table">
                <thead><tr><th>Licence / approval</th><th>Issuing authority</th><th>Rules / Act</th><th>Validity</th><th className="num">Records</th><th /></tr></thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id} className={r.is_active ? '' : 'is-inactive'}>
                      <td><strong>{r.name}</strong>{!r.is_active && <span className="pill">Inactive</span>}</td>
                      <td>{r.authority || <span className="muted">—</span>}</td>
                      <td>{r.act || <span className="muted">—</span>}</td>
                      <td className="nowrap">{r.validity_label || <span className="muted">—</span>}</td>
                      <td className="num">{r.records}</td>
                      <td className="actions">
                        <button className="btn btn-sm" onClick={() => setReq({ ...r, validity_n: r.validity_n ?? '' })}>Edit</button>
                        <button className="btn btn-sm btn-danger-ghost" disabled={busy} onClick={() => del(`/compliance/requirements/${r.id}`, `"${r.name}"`)}
                          title={r.records ? 'In use – mark it inactive instead' : ''}>Delete</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        )
      })}
      {cat && (
        <Modal title={cat.id ? `Edit category – ${cat.name}` : 'Add category'} onClose={() => setCat(null)}
          footer={<><button className="btn" onClick={() => setCat(null)}>Cancel</button><button className="btn btn-primary" form="cc-form" disabled={busy}>Save</button></>}>
          <form id="cc-form" className="form-stack" onSubmit={saveCat}>
            <Field label="Category (scope of work)"><input autoFocus value={cat.name} onChange={(e) => setCat({ ...cat, name: e.target.value })} required maxLength={96} placeholder="e.g. Fire, Lifts, Insurance" /></Field>
            <label className="check"><input type="checkbox" checked={cat.is_active} onChange={(e) => setCat({ ...cat, is_active: e.target.checked })} /> Active</label>
            <p className="muted small">Level 2 (compliance team) can be set per category on the escalation matrix.</p>
          </form>
        </Modal>
      )}
      {req && (
        <Modal title={req.id ? `Edit – ${req.name}` : 'Add requirement'} onClose={() => setReq(null)}
          footer={<><button className="btn" onClick={() => setReq(null)}>Cancel</button><button className="btn btn-primary" form="cr-form" disabled={busy}>Save</button></>}>
          <form id="cr-form" className="form-stack" onSubmit={saveReq}>
            <Field label="Category">
              <select value={req.category_id} onChange={setR('category_id')} required>
                {data.categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </Field>
            <Field label="Licence / approval / policy"><input autoFocus value={req.name} onChange={setR('name')} required maxLength={200} placeholder="e.g. Fire licence, Lift licence, Consent to operate" /></Field>
            <Field label="Usual issuing authority"><input value={req.authority} onChange={setR('authority')} maxLength={160} /></Field>
            <Field label="Rules / Act"><input value={req.act} onChange={setR('act')} maxLength={255} /></Field>
            <Field label="Usual validity">
              <div className="cp-validity">
                <select value={req.validity} onChange={setR('validity')}>{VALIDITY.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                {['years', 'months'].includes(req.validity) && <input type="number" min="1" value={req.validity_n} onChange={setR('validity_n')} required aria-label="Number" />}
              </div>
            </Field>
            <label className="check"><input type="checkbox" checked={req.is_active} onChange={setR('is_active')} /> Active (offered in the checklist)</label>
          </form>
        </Modal>
      )}
    </>
  )
}
