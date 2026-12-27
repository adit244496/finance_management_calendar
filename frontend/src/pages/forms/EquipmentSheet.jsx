import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ChevronRight, Download, History, Lock, Pencil, PencilLine, Printer, Save, X } from 'lucide-react'
import { Alert, Empty, ErrorBox, Modal, Spinner, Tip, UnitsInfo } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { downloadCSV, fmtDate, fmtDateTime, fromISO, groupByCategory, n0, todayISO } from '../../lib/format'
import { gridKeyDown } from '../../lib/gridKeys'
import { confirmLeave, draftStore, useLeaveGuard } from '../../lib/leaveGuard'
import { useFetch } from '../../lib/useFetch'
import { DraftClash, useDraftVersions } from './draftVersions'
import SheetFile from './SheetFile'

// every field of a day; while entering, the open day shows all of them
const FIELDS = [
  ['total_nos', "Total No's", 'num'], ['serviceable', 'S', 'num'], ['unserviceable', 'U/S', 'num'],
  ['us_from', 'U/S from', 'date'], ['target_date', 'Target date', 'date'], ['remarks', 'Reason / remarks', 'text'],
]
// read-only sheet: the columns of the paper DSR (remarks and target dates are listed under the sheet)
const VIEW = FIELDS.slice(0, 4)
const short = (d) => fmtDate(d, { weekday: 'short', day: 'numeric', month: 'short' })
const dmy = (iso) => (iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(2, 4)}` : '')

/** Editable values {date: {item_id: {field: string}}} seeded from the saved days (unsaved rows start with the configured Total No's). */
function seed(data) {
  const out = {}
  data.days.forEach((d, i) => {
    out[d] = {}
    data.rows.forEach((r) => {
      const c = r.days[i]
      out[d][r.item_id] = c
        ? { total_nos: String(c.total_nos), serviceable: String(c.serviceable), unserviceable: String(c.unserviceable),
          us_from: c.us_from || '', target_date: c.target_date || '', remarks: c.remarks || '' }
        : { total_nos: r.default_total == null ? '' : String(r.default_total), serviceable: '', unserviceable: '', us_from: '', target_date: '', remarks: '' }
    })
  })
  return out
}
/** {date: 'enter' | 'edit'}: 'edit' = saved with figures for every equipment; 'enter' = empty or half filled. */
const dayKinds = (data) => Object.fromEntries(data.day_meta.map((m) => [m.date, m.complete ? 'edit' : 'enter']))
/** Days that can be typed into in this mode (inside the back-dating window and of the chosen kind). */
const typeDays = (data, kind) => {
  const kinds = dayKinds(data)
  return data.day_meta.filter((m) => m.editable && kinds[m.date] === kind).map((m) => m.date)
}
/** The day opened for typing: the preferred one, else today, else the latest day of the mode. */
function openFor(data, preferred, kind) {
  const ed = typeDays(data, kind)
  if (preferred && ed.includes(preferred)) return preferred
  const t = todayISO()
  return ed.includes(t) ? t : ed[ed.length - 1] || data.days[0]
}
const blank = (x) => x == null || String(x).trim() === ''
/** Something typed in the row (the pre-filled Total No's alone does not count): it will be saved. */
const filled = (v) => ['serviceable', 'unserviceable', 'us_from', 'target_date', 'remarks'].some((k) => !blank(v[k]))
/** U/S from is asked for only when Total No's is more than S. */
const usNeeded = (v) => !blank(v.total_nos) && !blank(v.serviceable) && n0(v.total_nos) > n0(v.serviceable)
const bad = (v) => n0(v.serviceable) + n0(v.unserviceable) > n0(v.total_nos)
/** What stops a typed row from being saved: {k: field key} problems, empty when fine. */
function problemsOf(v) {
  if (!filled(v)) return {}
  const out = {}
  ;['total_nos', 'serviceable', 'unserviceable'].forEach((k) => { if (blank(v[k])) out[k] = 'missing' })
  if (!out.total_nos && !out.serviceable && !out.unserviceable && bad(v)) { out.serviceable = 'over'; out.unserviceable = 'over' }
  if (usNeeded(v) && blank(v.us_from)) out.us_from = 'missing'
  return out
}

/**
 * DSR – Equipment Status for the days ticked in the day wheel, side by side like the manpower sheet
 * (equipment down the side, Total No's / S / U/S / U/S from per day across). View, and enter / edit several days in one go.
 */
export default function EquipmentSheet({ mallId, dates, onDirty, onSaved }) {
  const { mall, can, notify, user } = useApp()
  const { data, error, loading, reload } = useFetch(mallId && dates.length ? '/forms/equipment-days' : null, { mall_id: mallId, dates: dates.join(',') })
  const [editMode, setEditing] = useState(false) // the user's choice; carries over when the ticked days change
  const [kind, setKind] = useState('enter')     // 'enter' opens empty / half-filled days, 'edit' complete ones
  const [valsFor, setValsFor] = useState(null)
  const [vals, setVals] = useState(null)
  const [dirty, setDirty] = useState(() => new Set())
  const [open, setOpen] = useState(null)          // the one day shown with all its boxes while editing
  const [focus, setFocus] = useState(null)        // {d, k} of the box being typed in (crosshair)
  const [onlyUS, setOnlyUS] = useState(false)
  const [busy, setBusy] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [draft, setDraft] = useState(null)
  const [halfAsk, setHalfAsk] = useState(null)    // [{d, blank, of}] days that would be saved half filled

  const editing = editMode && !!vals && valsFor === data
  const draftKey = mallId && user ? `fm_draft_eqsheet:${user.id}:${mallId}` : null
  const dirtyRef = useRef(dirty)
  dirtyRef.current = dirty
  useEffect(() => { onDirty?.(dirty.size > 0) }, [dirty, onDirty])

  useEffect(() => {
    setDirty(new Set()); setSaveError(''); setFocus(null); dv.reset()
    setDraft(draftKey ? draftStore.get(draftKey) : null)
    if (editMode && data?.rows.length && typeDays(data, kind).length) { // keep editing the newly ticked days
      setVals(seed(data)); setValsFor(data); setOpen((cur) => openFor(data, cur, kind))
    } else { setEditing(false); setVals(null); setValsFor(null) }
  }, [data]) // eslint-disable-line react-hooks/exhaustive-deps

  const meta = useMemo(() => Object.fromEntries((data?.day_meta || []).map((m) => [m.date, m])), [data])
  const dv = useDraftVersions((d) => meta[d]) // versions the typed figures started from (two people, one day)
  useEffect(() => {
    if (!editing || !draftKey || !dirty.size) return undefined
    const t = window.setTimeout(() => {
      draftStore.set(draftKey, {
        days: Object.fromEntries([...dirty].map((d) => [d, vals[d]])),
        versions: Object.fromEntries([...dirty].map((d) => [d, dv.versionOf(d)])),
      })
    }, 400)
    return () => window.clearTimeout(t)
  }, [vals, dirty, editing, draftKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const kinds = useMemo(() => (data ? dayKinds(data) : {}), [data])
  const mayType = can('equipment', 'edit') && data?.rows.length > 0
  const enterDays = data ? typeDays(data, 'enter') : []
  const editDays = data ? typeDays(data, 'edit') : []
  const canType = (d) => editing && !!meta[d]?.editable && kinds[d] === kind
  /** A row can be filled on a day if the equipment is configured for the mall or was reported that day. */
  const rowOpen = (r, i) => r.configured || !!r.days[i]
  const dirtyText = () => `unsaved equipment entries for ${[...dirtyRef.current].sort().map(short).join(', ')}`
  useLeaveGuard(() => dirtyRef.current.size > 0, dirtyText, true)

  const startEdit = (k) => { dv.reset(); setKind(k); setVals(seed(data)); setValsFor(data); setDirty(new Set()); setSaveError(''); setOpen(openFor(data, null, k)); setEditing(true) }
  const cancel = async () => {
    if (dirty.size && !(await confirmLeave())) return
    if (draftKey) draftStore.clear(draftKey)
    setEditing(false); setVals(null); setValsFor(null); setDirty(new Set()); setSaveError(''); setDraft(null); dv.reset()
  }
  const draftDays = draft ? Object.keys(draft.days || {}).filter((d) => meta[d]?.editable) : []
  const restore = () => {
    const k = kinds[draftDays[0]]
    const days = draftDays.filter((d) => kinds[d] === k)
    const base = seed(data)
    days.forEach((d) => { base[d] = { ...base[d], ...draft.days[d] } })
    setKind(k); setVals(base); setValsFor(data); setDirty(new Set(days)); setSaveError(''); setOpen(openFor(data, days[0], k)); setEditing(true); setDraft(null)
    dv.restored(draft, days)
    notify(`Restored your unsaved entries for ${days.map(short).join(', ')}`)
  }
  /** Restored days that someone saved meanwhile: drop my figures for them and show the saved ones. */
  const takeTheirs = () => {
    const days = dv.takeTheirs()
    const fresh = seed(data)
    setVals((v) => ({ ...v, ...Object.fromEntries(days.map((d) => [d, fresh[d]])) }))
    setDirty((s) => { const n = new Set(s); days.forEach((d) => n.delete(d)); return n })
  }
  const discardDraft = () => { draftStore.clear(draftKey); setDraft(null) }

  const setCell = useCallback((d, iid, k, v) => {
    setVals((x) => ({ ...x, [d]: { ...x[d], [iid]: { ...x[d][iid], [k]: v } } }))
    setDirty((s) => (s.has(d) ? s : new Set(s).add(d)))
  }, [])

  const view = useMemo(() => {
    if (!data) return null
    const cellOf = (r, d, i) => {
      if (editing && vals && (dirty.has(d) || r.days[i]) && rowOpen(r, i)) {
        const v = vals[d][r.item_id]
        if (!filled(v)) return null // left blank: shown and saved as blank, not as zeros
        return { total_nos: n0(v.total_nos), serviceable: n0(v.serviceable), unserviceable: n0(v.unserviceable),
          us_from: usNeeded(v) ? v.us_from : '', target_date: v.target_date, remarks: v.remarks }
      }
      return r.days[i]
    }
    const rows = data.rows.map((r) => ({ ...r, view: data.days.map((d, i) => cellOf(r, d, i)) }))
    const totals = data.days.map((_, i) => {
      const cells = rows.map((r) => r.view[i]).filter(Boolean)
      return cells.length ? ['total_nos', 'serviceable', 'unserviceable'].reduce((t, k) => ({ ...t, [k]: cells.reduce((s, c) => s + c[k], 0) }), {}) : null
    })
    return { rows, totals }
  }, [data, vals, editing, dirty]) // eslint-disable-line react-hooks/exhaustive-deps

  // typed rows on the days being entered that cannot be saved yet: [d, row, {field: 'missing' | 'over'}]
  const invalid = useMemo(() => {
    if (!editing) return []
    const out = []
    dirty.forEach((d) => data.rows.forEach((r) => {
      if (!rowOpen(r, data.days.indexOf(d))) return
      const p = problemsOf(vals[d][r.item_id])
      if (Object.keys(p).length) out.push([d, r, p])
    }))
    return out
  }, [editing, dirty, vals, data]) // eslint-disable-line react-hooks/exhaustive-deps
  const problemAt = (d, r, k) => invalid.find(([x, y]) => x === d && y.item_id === r.item_id)?.[2][k]
  const listOf = (items) => `${items.slice(0, 4).join('; ')}${items.length > 4 ? ` +${items.length - 4} more` : ''}`
  const overList = invalid.filter(([, , p]) => p.serviceable === 'over').map(([d, r]) => `${r.item}, ${short(d)}`)
  const numList = invalid.filter(([, , p]) => p.total_nos || p.serviceable === 'missing' || p.unserviceable === 'missing')
    .map(([d, r]) => `${r.item}, ${short(d)}`)
  const usList = invalid.filter(([, , p]) => p.us_from).map(([d, r]) => `${r.item}, ${short(d)}`)

  /** Days to save, leaving out ones where nothing is typed and nothing was saved before. */
  const daysToSave = () => [...dirty].sort().filter((d) => meta[d]?.exists || data.rows.some((r) => filled(vals[d][r.item_id])))
  /** Days that would be saved with some configured equipment left blank. */
  const halfDays = () => daysToSave().map((d) => {
    const i = data.days.indexOf(d)
    const need = data.rows.filter((r) => r.configured && rowOpen(r, i))
    return { d, blank: need.filter((r) => !filled(vals[d][r.item_id])).length, of: need.length }
  }).filter((x) => x.blank > 0)

  const trySave = () => {
    if (!daysToSave().length) { notify('Nothing typed yet – the blank days were not saved'); return }
    const half = halfDays()
    if (half.length) setHalfAsk(half)
    else save()
  }

  const save = async () => {
    setHalfAsk(null)
    setBusy(true)
    setSaveError('')
    try {
      const days = daysToSave().map((d) => {
        const i = data.days.indexOf(d)
        return {
          date: d, version: dv.versionOf(d),
          rows: data.rows.filter((r) => rowOpen(r, i) && filled(vals[d][r.item_id])).map((r) => {
            const v = vals[d][r.item_id]
            return { item_id: r.item_id, ...v, us_from: usNeeded(v) ? v.us_from : '' }
          }),
        }
      })
      const r = await api('/forms/equipment-days', { method: 'PUT', body: { mall_id: mallId, days } })
      if (draftKey) draftStore.clear(draftKey)
      setDirty(new Set())
      setEditing(false)
      notify(`Saved equipment status for ${r.saved.map(short).join(', ')}`)
      reload()
      onSaved?.()
    } catch (e) {
      setSaveError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const exportCsv = () => {
    const header = ['Service', 'Equipment', ...data.days.flatMap((d) => FIELDS.map(([, l]) => `${d} ${l}`))]
    const rows = data.rows.map((r) => [r.category, r.item, ...r.days.flatMap((c) => FIELDS.map(([k]) => (c ? c[k] ?? '' : '')))])
    downloadCSV(`equipment_${mall?.code}_${data.days[0]}_${data.days[data.days.length - 1]}.csv`, header, rows)
  }

  if (!dates.length) return <div className="card"><Empty title="No days selected">Tick one or more days in the wheel above to see and enter them.</Empty></div>
  if (error) return <ErrorBox error={error} onRetry={reload} />
  if (!data) return <Spinner />
  const shownRows = onlyUS ? view.rows.filter((r) => r.view.some((c) => c && c.unserviceable > 0)) : view.rows
  const groups = groupByCategory(shownRows)
  const folded = (d) => editing && d !== open
  const colsOf = (d) => (folded(d) ? [] : editing && d === open ? FIELDS : VIEW)
  const restorable = draftDays.length > 0 && !editing
  const range = data.days.length === 1 ? fmtDate(data.days[0]) : `${short(data.days[0])} – ${short(data.days[data.days.length - 1])}`
  const remarks = data.days.flatMap((d, i) => view.rows.filter((r) => r.view[i]?.unserviceable > 0).map((r) => ({ d, r, c: r.view[i] })))

  const box = (r, d, i, [k, l, type]) => {
    const v = vals[d][r.item_id][k]
    const common = {
      className: `wk-input eqs-${type}`, 'data-d': d, 'data-k': k, value: v,
      onChange: (e) => setCell(d, r.item_id, k, e.target.value), 'aria-label': `${r.item} ${short(d)} ${l}`,
    }
    if (type === 'num') {
      return <input type="number" inputMode="numeric" min="0" step="1" {...common}
        onFocus={(e) => e.target.select()} onWheel={(e) => e.currentTarget.blur()} />
    }
    if (k === 'us_from' && !usNeeded(vals[d][r.item_id])) {
      return <input type="date" {...common} value="" disabled title="Needed only when Total No's is more than S" />
    }
    if (type === 'date') {
      return <input type="date" {...common} max={k === 'us_from' ? d : undefined} required={k === 'us_from'}
        title={k === 'us_from' ? 'Required – Total No\'s is more than S' : undefined} />
    }
    return <input type="text" maxLength={1000} {...common} />
  }

  return (
    <>
      {restorable && (
        <Alert type="warning">
          <span className="draft-bar">
            <History size={16} aria-hidden />
            <span>You have <strong>unsaved entries</strong> for {draftDays.sort().map(short).join(', ')} from {fmtDateTime(draft.at.replace(/Z$/, ''))}.</span>
            <button className="btn btn-sm btn-primary" onClick={restore}>Restore</button>
            <button className="btn btn-sm btn-ghost" onClick={discardDraft}>Discard</button>
          </span>
        </Alert>
      )}
      {overList.length > 0 && <Alert type="error">S + U/S cannot exceed Total No's – fix the highlighted boxes ({listOf(overList)}).</Alert>}
      {numList.length > 0 && <Alert type="error">Fill Total No's, S and U/S for each equipment you start – or leave the whole row blank ({listOf(numList)}).</Alert>}
      {usList.length > 0 && <Alert type="error"><div>Fill <strong>U/S from</strong> wherever Total No&apos;s is more than S ({listOf(usList)}).</div></Alert>}
      {halfAsk && (
        <Modal title="Save half-filled days?" onClose={() => setHalfAsk(null)}
          footer={(
            <>
              <button type="button" className="btn btn-primary" onClick={() => setHalfAsk(null)} autoFocus>Go back and fill</button>
              <button type="button" className="btn" onClick={save}>Save as half filled</button>
            </>
          )}>
          <p>Some equipment is left blank. Blank rows are saved as <strong>not filled</strong> (not as 0), and these days will show as <strong>half filled</strong> until every equipment is entered:</p>
          <ul>
            {halfAsk.map((x) => <li key={x.d}><strong>{short(x.d)}</strong> – {x.blank} of {x.of} equipment blank</li>)}
          </ul>
        </Modal>
      )}
      <DraftClash clash={dv.clash} metaOf={(d) => meta[d]} onKeepMine={dv.keepMine} onTakeTheirs={takeTheirs} />
      {saveError && <Alert type="error">{saveError} Nothing was saved – your entries are still here.</Alert>}
      <div className={`card print-sheet ${editing ? 'week-editing' : ''} ${loading ? 'is-loading' : ''}`}>
        <div className="sheet-actions no-print">
          {editing && <span className={`sheet-mode is-${kind}`}>{kind === 'enter' ? 'Entering days not filled (or half filled)' : 'Editing fully entered days'}</span>}
          <label className="check">
            <input type="checkbox" checked={onlyUS} onChange={(e) => setOnlyUS(e.target.checked)} /> Show only unserviceable
          </label>
          <div className="toolbar-right">
            {!editing && data.rows.length > 0 && <SheetFile form="equipment" mallId={mallId} dates={data.days} canEdit={can('equipment', 'edit')} onUploaded={() => { reload(); onSaved?.() }} />}
            {!editing && <button className="btn btn-sm" onClick={exportCsv} disabled={!data.rows.length}><Download size={15} /> CSV</button>}
            {!editing && <button className="btn btn-sm" onClick={() => window.print()}><Printer size={15} /> Print</button>}
            {!editing && mayType && (
              <button className="btn btn-primary" onClick={() => startEdit('enter')} disabled={!enterDays.length}
                title={enterDays.length ? `Fill ${enterDays.length} day(s) that are empty or half filled` : 'Every editable ticked day is fully entered – use Edit'}>
                <PencilLine size={15} /> Enter{enterDays.length ? ` (${enterDays.length})` : ''}
              </button>
            )}
            {!editing && mayType && (
              <button className="btn" onClick={() => startEdit('edit')} disabled={!editDays.length}
                title={editDays.length ? `Change ${editDays.length} fully entered day(s)` : 'No editable ticked day is fully entered yet – use Enter'}>
                <Pencil size={15} /> Edit{editDays.length ? ` (${editDays.length})` : ''}
              </button>
            )}
            {editing && <button className="btn btn-ghost" onClick={cancel}><X size={15} /> Cancel</button>}
            {editing && (
              <button className="btn btn-primary" onClick={trySave} disabled={busy || !dirty.size || invalid.length > 0 || dv.clash.length > 0}>
                {busy ? <span className="spinner spinner-light" /> : <Save size={15} />} Save {dirty.size ? `${dirty.size} day(s)` : ''}
              </button>
            )}
          </div>
        </div>
        <div className="print-only print-title">UNIT: {mall?.name} — DSR Equipment Status — {range}</div>
        {!data.rows.length ? (
          <Alert type="warning">No equipment is configured for this project. An administrator can assign equipment under <strong>Project configuration</strong>.</Alert>
        ) : (
          <div className="table-scroll">
            <table className="table sheet-table week-table eq-sheet" onKeyDown={editing ? gridKeyDown : undefined}
              onFocus={(e) => { const { d, k } = e.target.dataset || {}; if (d) setFocus({ d, k }) }}
              onBlur={() => setFocus(null)}>
              <thead>
                <tr>
                  <th colSpan={2} className="th-group">Inventory</th>
                  {data.days.map((d) => {
                    const m = meta[d]
                    const locked = editing && !m?.editable
                    const other = editing && m?.editable && kinds[d] !== kind
                    const cls = `th-group day-col ${locked ? 'day-locked' : ''} ${other ? 'day-other' : ''} ${editing && dirty.has(d) ? 'day-dirty' : ''} ${focus?.d === d ? 'is-focus' : ''}`
                    if (folded(d)) {
                      return (
                        <th key={d} className={`${cls} day-fold-h`} title={locked ? m?.lock_reason : other ? (kind === 'enter' ? 'Fully entered – use Edit to change it' : 'Not fully entered – use Enter') : 'Open this day'}>
                          <button type="button" className="day-fold-btn" onClick={() => setOpen(d)}>
                            {locked && <Lock size={10} aria-label="Locked" />}{fmtDate(d, { weekday: 'short' })} {fromISO(d).getDate()}<ChevronRight size={12} aria-hidden />
                          </button>
                        </th>
                      )
                    }
                    return (
                      <th key={d} colSpan={colsOf(d).length} className={cls} title={locked ? m?.lock_reason || 'Locked' : undefined}>
                        {locked && <Lock size={11} aria-label="Locked" />}{' '}<span>Status – {short(d)}</span>
                      </th>
                    )
                  })}
                </tr>
                <tr>
                  <th>Service</th><th>Equipment</th>
                  {data.days.map((d) => (folded(d)
                    ? <th key={d} className="num day-fold-h" title="Unserviceable">U/S <Tip k="unserviceable" /></th>
                    : colsOf(d).map(([k, l, type], ci) => (
                      <th key={d + k} className={`${type === 'num' ? 'num' : ''} ${ci === 0 ? 'day-start' : ''} ${focus?.d === d && focus?.k === k ? 'is-focus' : ''}`}>{l} <Tip k={k} /></th>
                    ))))}
                </tr>
              </thead>
              <tbody>
                {groups.map((g) => g.rows.map((r, ri) => (
                  <tr key={r.item_id}>
                    {ri === 0 && <th rowSpan={g.rows.length} className="cat-cell">{g.category}</th>}
                    <td className="nowrap post-cell">{r.item}<UnitsInfo item={r.item} units={r.units} /></td>
                    {data.days.map((d) => {
                      const di = data.days.indexOf(d)
                      const c = r.view[di]
                      if (folded(d)) {
                        return (
                          <td key={d} className={`num day-fold ${!c ? 'no-data' : ''}`}>
                            <button type="button" tabIndex={-1} className={`day-fold-cell ${c?.unserviceable ? 'text-critical' : ''}`} onClick={() => setOpen(d)}
                              title={c ? `${c.serviceable} serviceable, ${c.unserviceable} unserviceable of ${c.total_nos}` : 'Not filled'}>
                              {c ? c.unserviceable : '·'}
                            </button>
                          </td>
                        )
                      }
                      const editable = canType(d) && rowOpen(r, di)
                      return colsOf(d).map((f, ci) => {
                        const [k, , type] = f
                        const us = c && c.unserviceable > 0
                        let shown = ''
                        if (c) {
                          if (type === 'date') shown = k === 'us_from' && !us ? '' : dmy(c[k])
                          else if (k === 'unserviceable') shown = us ? c[k] : ''
                          else shown = c[k] ?? ''
                        } else if (!rowOpen(r, di)) shown = ci === 0 ? 'NA' : ''
                        return (
                          <td key={d + k} className={`${type === 'num' ? 'num' : ''} ${ci === 0 ? 'day-start' : ''} ${!c && !editable ? 'no-data' : ''} ${editable ? 'wk-cell' : ''} ${us && (k === 'unserviceable' || k === 'us_from') ? 'eqs-us' : ''} ${editable && problemAt(d, r, k) ? 'eqs-bad' : ''}`}>
                            {editable ? box(r, d, di, f) : shown}
                          </td>
                        )
                      })
                    })}
                  </tr>
                )))}
                {groups.length === 0 && <tr><td colSpan={2 + data.days.length * VIEW.length} className="muted center">No unserviceable equipment on these days.</td></tr>}
              </tbody>
              <tfoot>
                <tr>
                  <th colSpan={2}>Total</th>
                  {view.totals.map((t, di) => {
                    const d = data.days[di]
                    if (folded(d)) return <td key={d} className="num day-fold">{t ? t.unserviceable : ''}</td>
                    return <Fragment key={d}>{colsOf(d).map(([k], ci) => <td key={k} className={`num ${ci === 0 ? 'day-start' : ''} ${k === 'unserviceable' && t?.[k] ? 'eqs-us' : ''}`}>{t && t[k] != null ? t[k] : ''}</td>)}</Fragment>
                  })}
                </tr>
              </tfoot>
            </table>
          </div>
        )}
        <div className="muted small">Empty columns mean no report was submitted that day. NA = the equipment is not configured for this project. Total No's starts with the number configured for the project and can be changed.</div>

        {!editing && remarks.length > 0 && (
          <div className="eqs-remarks">
            <h4>Unserviceable equipment – remarks</h4>
            <table className="table table-compact">
              <thead><tr><th>Date</th><th>Service</th><th>Equipment</th><th className="num">U/S</th><th>U/S from</th><th>Target date</th><th>Reason / remarks</th></tr></thead>
              <tbody>
                {remarks.map(({ d, r, c }) => (
                  <tr key={d + r.item_id}>
                    <td className="nowrap">{short(d)}</td><td>{r.category}</td><td className="nowrap">{r.item}<UnitsInfo item={r.item} units={r.units} /></td>
                    <td className="num eqs-us">{c.unserviceable}/{c.total_nos}</td>
                    <td>{c.us_from ? fmtDate(c.us_from) : ''}</td>
                    <td className={c.target_date && c.target_date < todayISO() ? 'text-critical' : ''}>{c.target_date ? fmtDate(c.target_date) : ''}</td>
                    <td className="note-cell">{c.remarks}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  )
}
