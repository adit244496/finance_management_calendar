import { useSearchParams } from 'react-router-dom'
import { memo, useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'
import { Pencil, Plus, Search, Trash2, X } from 'lucide-react'
import MallFilter, { useMallSelection } from '../../components/MallFilter'
import { Alert, Empty, ErrorBox, Field, InfoTip, Modal, Spinner } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { fmtDate, groupByCategory, todayISO } from '../../lib/format'
import { FREQUENCIES } from '../../lib/maintenance'
import { useFetch } from '../../lib/useFetch'
import { StatusBadge } from './TaskModal'

const blank = (fy, mallId) => ({ mall_id: mallId || '', asset_id: '', frequency: 'monthly', title: '', checklist: '', start_date: fy, end_date: '', assigned_user_id: '', vendor: '', is_active: true })
// status of a schedule's oldest outstanding job (or none: nothing outstanding / inactive)
const STATUS_OPTIONS = [['overdue', 'Overdue'], ['due', 'Due'], ['open', 'Due or overdue'], ['upcoming', 'Scheduled'], ['clear', 'Done – nothing outstanding'], ['inactive', 'Inactive']]
const statusOf = (s) => (!s.is_active ? 'inactive' : s.next ? s.next.status : 'clear')
const NO_FILTERS = { q: '', system: '', person: '', status: '' }
const FIRST_ROWS = 200

/** The schedule table. Memoised: typing in the edit window or the search box does not redraw its rows. */
const ScheduleTable = memo(function ScheduleTable({ groups, multi, manage, onEdit, onRemove }) {
  return (
    <div className="card">
      <div className="table-scroll">
        <table className="table sheet-table">
          <thead>
            <tr><th>Service</th><th>Asset</th><th>Schedule</th><th>Frequency</th><th>Assigned to</th><th>Vendor</th><th>Last done</th><th>Next / outstanding</th>{manage && <th></th>}</tr>
          </thead>
          <tbody>
            {groups.map((g) => g.rows.map((s, i) => (
              <tr key={s.id} className={s.is_active ? '' : 'row-inactive'}>
                {i === 0 && <th rowSpan={g.rows.length} className="cat-cell sch-cat" title={multi ? `${s.mall.name} · ${s.mall.segment}` : undefined}>{g.category}</th>}
                <td className="strong nowrap">{s.asset.name}<InfoTip text={s.title} heading={`${s.asset.name} – actual name`} label={`Actual name of ${s.asset.name}`} /></td>
                <td>{s.display_title}{!s.is_active && <span className="pill">Inactive</span>}</td>
                <td><span className={`freq-pill f-${s.frequency}`}>{s.frequency_label}</span></td>
                <td>{s.assigned_user?.name || <span className="text-critical">Unassigned</span>}</td>
                <td className="muted">{s.vendor || '—'}</td>
                <td>{s.last_done ? fmtDate(s.last_done) : <span className="muted">Never</span>}</td>
                <td>{s.next ? <span className="nowrap">{fmtDate(s.next.due_date)} <StatusBadge status={s.next.status} /></span> : <span className="muted">—</span>}</td>
                {manage && (
                  <td className="actions">
                    <button className="icon-btn" title="Edit" onClick={() => onEdit(s)}><Pencil size={15} /></button>
                    <button className="icon-btn danger" title="Delete" onClick={() => onRemove(s)}><Trash2 size={15} /></button>
                  </td>
                )}
              </tr>
            )))}
          </tbody>
        </table>
      </div>
      <div className="muted small">Due dates follow the financial year: weekly → Sunday, monthly → month end, quarterly → 30 Jun / 30 Sep / 31 Dec / 31 Mar, half-yearly → 30 Sep / 31 Mar, yearly → 31 Mar.</div>
    </div>
  )
})

/**
 * PPM schedule list for every project the user picks (project filter, all by default) – with a search box and
 * filters for system, assigned person and status on top of the frequency tabs.
 */
export default function Schedules({ mallId, bump }) {
  const { notify, has, malls } = useApp()
  const manage = has('maintenance.schedules')
  const selection = useMallSelection()
  const { data, error, loading, reload } = useFetch('/maintenance/schedules', { mall_ids: selection.param })
  const [edit, setEdit] = useState(null)
  const editMall = edit?.mall_id || ''
  const { data: assetData } = useFetch(manage && editMall ? '/maintenance/assets' : null, { mall_id: editMall })
  const { data: users } = useFetch(manage && editMall ? '/maintenance/assignees' : null, { mall_id: editMall })
  const [err, setErr] = useState('')
  const [freq, setFreq] = useState('all')
  const [sp] = useSearchParams()  // ?status= / ?person= from the dashboard's KPI cards
  const [f, setF] = useState(() => ({ ...NO_FILTERS, status: sp.get('status') || '', person: sp.get('person') || '' }))
  const setFilter = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))

  const t = todayISO()
  const fyStart = `${Number(t.slice(5, 7)) >= 4 ? t.slice(0, 4) : Number(t.slice(0, 4)) - 1}-04-01`
  const multi = new Set((data || []).map((s) => s.mall?.id)).size > 1
  // choices for the filters, from the schedules on screen
  const systems = useMemo(() => [...new Set((data || []).map((s) => s.asset.category))].sort(), [data])
  const people = useMemo(() => {
    const m = new Map()
    ;(data || []).forEach((s) => s.assigned_user && m.set(String(s.assigned_user.id), s.assigned_user.name))
    return [...m].sort((a, b) => a[1].localeCompare(b[1]))
  }, [data])
  // every word typed must appear somewhere in the row ("dg 2" finds DG #2)
  const q = useDeferredValue(f.q)  // the search box shows each letter at once; the table follows just after
  const words = q.toLowerCase().replace(/#/g, ' ').split(/\s+/).filter(Boolean)
  const rows = useMemo(() => (data || []).filter((s) => (freq === 'all' || s.frequency === freq)
    && (!f.system || s.asset.category === f.system)
    && (!f.person || (f.person === 'none' ? !s.assigned_user : String(s.assigned_user?.id) === f.person))
    && (!f.status || (f.status === 'open' ? ['due', 'overdue'].includes(statusOf(s)) : statusOf(s) === f.status))
    && (!words.length || (() => {
      const hay = [s.asset.name, s.asset.category, s.display_title, s.title, s.vendor, s.assigned_user?.name, s.mall?.code, s.mall?.name]
        .join(' ').toLowerCase().replace(/#/g, ' ')
      return words.every((w) => hay.includes(w))
    })()))
    .map((s) => ({ ...s, category: multi ? `${s.mall.code} · ${s.asset.category}` : s.asset.category })), [data, freq, f.system, f.person, f.status, q, multi]) // eslint-disable-line react-hooks/exhaustive-deps
  // long lists: the first rows appear at once, the rest a moment later
  const [allOf, setAllOf] = useState(null)  // the row list that is drawn in full
  useEffect(() => {
    if (rows.length <= FIRST_ROWS || allOf === rows) return undefined
    const id = window.setTimeout(() => setAllOf(rows), 30)
    return () => window.clearTimeout(id)
  }, [rows, allOf])
  const groups = useMemo(() => groupByCategory(rows.length > FIRST_ROWS && allOf !== rows ? rows.slice(0, FIRST_ROWS) : rows), [rows, allOf])
  const filtered = freq !== 'all' || Object.values(f).some(Boolean)
  const clearAll = () => { setF(NO_FILTERS); setFreq('all') }
  const newMall = selection.ids.length === 1 ? selection.ids[0] : mallId
  const set = (k) => (e) => setEdit((s) => ({ ...s, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))

  const save = async (e) => {
    e.preventDefault()
    setErr('')
    try {
      const body = { ...edit, end_date: edit.end_date || null }
      if (edit.id) await api(`/maintenance/schedules/${edit.id}`, { method: 'PUT', body })
      else await api('/maintenance/schedules', { method: 'POST', body })
      notify('Schedule saved')
      setEdit(null)
      reload()
      bump?.()
    } catch (ex) {
      setErr(ex.message)
    }
  }
  const openEdit = useCallback((s) => {
    setErr('')
    setEdit({ ...s, mall_id: s.mall?.id || mallId, asset_id: s.asset.id, assigned_user_id: s.assigned_user?.id || '', end_date: s.end_date || '' })
  }, [mallId])
  const removeRef = useRef(null)
  const onRemove = useCallback((s) => removeRef.current(s), [])
  const remove = async (s) => {
    if (!window.confirm(`Delete the ${s.frequency_label.toLowerCase()} schedule for ${s.asset.name}?`)) return
    try {
      const r = await api(`/maintenance/schedules/${s.id}`, { method: 'DELETE' })
      notify(r.message)
      reload()
      bump?.()
    } catch (ex) {
      notify(ex.message, 'error')
    }
  }
  removeRef.current = remove

  return (
    <>
      <div className="filter-bar">
        <div className="seg seg-lg">
          <button className={freq === 'all' ? 'active' : ''} onClick={() => setFreq('all')}>All</button>
          {FREQUENCIES.map(([v, l]) => <button key={v} className={freq === v ? 'active' : ''} onClick={() => setFreq(v)}>{l}</button>)}
        </div>
        {manage && <button className="btn btn-primary toolbar-right" onClick={() => { setErr(''); setEdit(blank(fyStart, newMall)) }}><Plus size={16} /> New PPM schedule</button>}
      </div>
      <div className="filter-bar sch-filters">
        <label className="pp-search sch-search"><Search size={15} aria-hidden />
          <input type="search" value={f.q} onChange={setFilter('q')} placeholder="Search equipment, vendor, person…" aria-label="Search schedules" />
        </label>
        <MallFilter selection={selection} />
        <select value={f.system} onChange={setFilter('system')} aria-label="System / service">
          <option value="">All systems</option>
          {systems.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <select value={f.person} onChange={setFilter('person')} aria-label="Assigned to">
          <option value="">Anyone assigned</option>
          {people.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          <option value="none">Unassigned</option>
        </select>
        <select value={f.status} onChange={setFilter('status')} aria-label="Status">
          <option value="">Any status</option>
          {STATUS_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        {data && (
          <span className="muted small sch-count">
            {filtered ? `${rows.length} of ${data.length} schedules` : `${data.length} schedule${data.length === 1 ? '' : 's'}`}
            {filtered && <button type="button" className="btn btn-sm btn-ghost" onClick={clearAll}><X size={14} aria-hidden /> Clear filters</button>}
          </span>
        )}
      </div>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && !data.length && (
        <Empty title="No PPM schedules yet">{manage ? 'Register assets, then create a schedule for each (weekly, monthly, quarterly, half-yearly or yearly).' : 'A maintenance manager has not set up schedules for these projects.'}</Empty>
      )}
      {data && data.length > 0 && !rows.length && (
        <Empty title="No schedule matches">Change the search or filters, or <button type="button" className="btn btn-sm" onClick={clearAll}>clear them</button>.</Empty>
      )}
      {rows.length > 0 && <ScheduleTable groups={groups} multi={multi} manage={manage} onEdit={openEdit} onRemove={onRemove} />}

      {edit && (
        <Modal title={edit.id ? `Edit schedule – ${edit.asset?.name || ''}` : 'New PPM schedule'} onClose={() => setEdit(null)} wide
          footer={<><button className="btn" onClick={() => setEdit(null)}>Cancel</button><button className="btn btn-primary" form="sch-form">Save schedule</button></>}>
          <form id="sch-form" className="form-grid" onSubmit={save}>
            {(malls || []).length > 1 && (
              <Field label="Project" className="span-2">
                <select value={edit.mall_id} onChange={(e) => setEdit((x) => ({ ...x, mall_id: Number(e.target.value) || '', asset_id: '', assigned_user_id: '' }))} required disabled={!!edit.id}>
                  <option value="">Select project…</option>
                  {malls.map((m) => <option key={m.id} value={m.id}>{m.code} · {m.name}</option>)}
                </select>
              </Field>
            )}
            <Field label="Asset" className="span-2">
              <select value={edit.asset_id} onChange={set('asset_id')} required disabled={!!edit.id || !edit.mall_id}>
                <option value="">{edit.mall_id ? 'Select asset…' : 'Choose the project first'}</option>
                {Object.entries((assetData?.assets || []).filter((a) => a.is_active).reduce((g, a) => ((g[a.category] ||= []).push(a), g), {}))
                  .map(([cat, list]) => <optgroup key={cat} label={cat}>{list.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>)}
              </select>
            </Field>
            <Field label="Frequency">
              <select value={edit.frequency} onChange={set('frequency')}>{FREQUENCIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
            </Field>
            <Field label="Actual asset name" hint="Optional, e.g. 'Cummins 500 kVA' – shown behind the i icon. Jobs are named by frequency, e.g. 'Monthly PPM'."><input value={edit.title} onChange={set('title')} maxLength={128} /></Field>
            <Field label="Start date" hint="First period is the one containing this date"><input type="date" value={edit.start_date} onChange={set('start_date')} required /></Field>
            <Field label="End date" hint="Optional (e.g. AMC end)"><input type="date" value={edit.end_date} min={edit.start_date} onChange={set('end_date')} /></Field>
            <Field label="Assigned to" hint="Only this user (or an admin) can mark it done">
              <select value={edit.assigned_user_id} onChange={set('assigned_user_id')} required>
                <option value="">Select user…</option>
                {(users || []).map((u) => <option key={u.id} value={u.id}>{u.name} · {u.role}</option>)}
              </select>
            </Field>
            <Field label="AMC vendor"><input value={edit.vendor} onChange={set('vendor')} maxLength={128} /></Field>
            <Field label="Checklist" className="span-2" hint="One item per line – shown on the PPM form"><textarea rows={4} value={edit.checklist} onChange={set('checklist')} placeholder={'Check oil level\nCheck battery voltage\nTest run 15 minutes'} /></Field>
            {edit.id && <label className="check span-2"><input type="checkbox" checked={edit.is_active} onChange={set('is_active')} /> Schedule active</label>}
            {err && <div className="span-2"><Alert type="error">{err}</Alert></div>}
          </form>
        </Modal>
      )}
    </>
  )
}
