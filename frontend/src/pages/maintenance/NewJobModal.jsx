import { useMemo, useState } from 'react'
import { Alert, Field, Modal } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { addDaysISO, todayISO } from '../../lib/format'
import { PRIORITIES } from '../../lib/maintenance'
import { useFetch } from '../../lib/useFetch'

/** Raise a breakdown, or schedule an extra servicing outside the PPM plan. */
export default function NewJobModal({ kind, mallId, defaultDate, onClose, onCreated }) {
  const { notify } = useApp()
  const isBreakdown = kind === 'breakdown'
  const { data: assetData } = useFetch('/maintenance/assets', { mall_id: mallId })
  const { data: users } = useFetch('/maintenance/assignees', { mall_id: mallId })
  const minDate = todayISO()
  const [f, setF] = useState({
    asset_id: '', title: '', description: '', priority: 'normal', assigned_user_id: '',
    due_date: isBreakdown ? addDaysISO(minDate, 1) : defaultDate && defaultDate >= minDate ? defaultDate : addDaysISO(minDate, 1),
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }))

  const [find, setFind] = useState('')
  const allAssets = useMemo(() => (assetData?.assets || []).filter((a) => a.is_active), [assetData])
  // search: every word typed must appear in the name or category ("dg 2", "chiller"); the chosen asset always stays listed
  const groups = useMemo(() => {
    const words = find.toLowerCase().replace(/#/g, ' ').split(/\s+/).filter(Boolean)
    const hit = (a) => words.every((w) => `${a.name} ${a.category}`.toLowerCase().replace(/#/g, ' ').includes(w))
    const g = {}
    allAssets.filter((a) => hit(a) || String(a.id) === String(f.asset_id)).forEach((a) => { (g[a.category] ||= []).push(a) })
    return Object.entries(g)
  }, [allAssets, find, f.asset_id])
  const matches = groups.reduce((n, [, list]) => n + list.length, 0)
  const onFind = (e) => {
    const v = e.target.value
    setFind(v)
    // exactly one match: pick it for the user
    const words = v.toLowerCase().replace(/#/g, ' ').split(/\s+/).filter(Boolean)
    const hits = words.length ? allAssets.filter((a) => words.every((w) => `${a.name} ${a.category}`.toLowerCase().replace(/#/g, ' ').includes(w))) : []
    if (hits.length === 1) setF((s) => ({ ...s, asset_id: String(hits[0].id) }))
  }

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api('/maintenance/tasks', { method: 'POST', body: { ...f, kind, assigned_user_id: f.assigned_user_id || null } })
      notify(isBreakdown ? 'Breakdown reported' : 'Extra servicing scheduled')
      onCreated?.()
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={isBreakdown ? 'Report a breakdown' : 'Schedule extra servicing'} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary" form="job-form" disabled={busy}>{isBreakdown ? 'Report breakdown' : 'Schedule servicing'}</button></>}>
      <form id="job-form" className="form-stack" onSubmit={submit}>
        {!isBreakdown && <Alert type="info">Use this for a one-off service outside the PPM plan. It appears on the maintenance calendar on the chosen date.</Alert>}
        {assetData && !allAssets.length && <Alert type="warning">This project has no equipment units yet. Add equipment quantities under Masters → Project configuration; the units (e.g. DG #1, DG #2) appear here automatically.</Alert>}
        {allAssets.length > 8 && (
          <Field label="Find the equipment" hint={find ? `${matches} match${matches === 1 ? '' : 'es'}${matches === 1 && f.asset_id ? ' – selected below' : ' – pick one below'}` : 'Type a name or number, e.g. DG 2, chiller, lift'}>
            <input type="search" value={find} onChange={onFind} placeholder="Search equipment…" autoComplete="off" />
          </Field>
        )}
        <Field label="Asset">
          <select value={f.asset_id} onChange={set('asset_id')} required>
            <option value="">{find && !matches ? 'No equipment matches the search' : 'Select equipment…'}</option>
            {groups.map(([cat, list]) => (
              <optgroup key={cat} label={cat}>{list.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>
            ))}
          </select>
        </Field>
        <Field label={isBreakdown ? 'Problem' : 'Service'}><input value={f.title} onChange={set('title')} maxLength={160}
          placeholder={isBreakdown ? 'e.g. DG not starting' : 'e.g. Load bank test, AMC visit'} required /></Field>
        <Field label="Details"><textarea rows={3} value={f.description} onChange={set('description')} /></Field>
        <div className="form-grid">
          <Field label={isBreakdown ? 'Target repair date' : 'Service date'} hint={isBreakdown ? '' : 'Today or a future date'}>
            <input type="date" value={f.due_date} min={minDate} onChange={set('due_date')} required />
          </Field>
          {isBreakdown ? (
            <Field label="Priority">
              <select value={f.priority} onChange={set('priority')}>{PRIORITIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
            </Field>
          ) : <span />}
          <Field label="Assign to" className="span-2" hint="Leave blank to let anyone with maintenance rights at this project complete it">
            <select value={f.assigned_user_id} onChange={set('assigned_user_id')}>
              <option value="">Unassigned</option>
              {(users || []).map((u) => <option key={u.id} value={u.id}>{u.name} · {u.role}</option>)}
            </select>
          </Field>
        </div>
        {error && <Alert type="error">{error}</Alert>}
      </form>
    </Modal>
  )
}
