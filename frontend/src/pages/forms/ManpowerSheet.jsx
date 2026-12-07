import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ChevronRight, ClipboardCopy, Download, History, Lock, Pencil, PencilLine, Printer, Save, Target, X } from 'lucide-react'
import { Alert, Empty, ErrorBox, Spinner, Tip } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { addDaysISO, downloadCSV, fmtDate, fmtDateTime, fromISO, groupByCategory, todayISO } from '../../lib/format'
import { gridKeyDown } from '../../lib/gridKeys'
import { confirmLeave, draftStore, useLeaveGuard } from '../../lib/leaveGuard'
import { useFetch } from '../../lib/useFetch'
import { DraftClash, useDraftVersions } from './draftVersions'
import SheetFile from './SheetFile'

const KEYS = [['g', 'G'], ['a', 'A'], ['b', 'B'], ['c', 'C'], ['absent', 'Abs']]   // added up: must equal Actual
// per day after Abs: Planned MP (from the master, read-only) and Actual MP (on duty that day, typed)
const COLS = [...KEYS, ['planned', 'Plan'], ['actual', 'Actual']]
const TYPED = [...KEYS, ['actual', 'Actual']]
const num = (v) => (v === '' || v == null ? 0 : Number(v))
const short = (d) => fmtDate(d, { weekday: 'short', day: 'numeric', month: 'short' })

/** Editable values {date: {post_id: {g,a,b,c,absent}}} seeded from the saved days. */
function seed(data) {
  const out = {}
  data.days.forEach((d, i) => {
    out[d] = {}
    data.rows.forEach((r) => {
      const c = r.days[i]
      out[d][r.post_id] = Object.fromEntries(TYPED.map(([k]) => [k, c ? String(c[k] ?? '') : '']))
    })
  })
  return out
}
/** {date: 'enter' | 'edit'}: 'edit' = saved with figures for every post; 'enter' = empty or half filled. */
function dayKinds(data) {
  return Object.fromEntries(data.days.map((d, i) => [d, data.day_meta[i].exists && data.rows.every((r) => r.days[i]) ? 'edit' : 'enter']))
}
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

/**
 * DSR – Outsourced Manpower in the weekly-sheet layout (posts down the side, G / A / B / C / Abs per day
 * across) for the days ticked in the day wheel. View, and enter / edit several days in one go.
 */
export default function ManpowerSheet({ mallId, dates, onDirty, onSaved }) {
  const { mall, can, notify, user } = useApp()
  const { data, error, loading, reload } = useFetch(mallId && dates.length ? '/reports/manpower-week' : null, { mall_id: mallId, dates: dates.join(',') })
  const [editMode, setEditing] = useState(false) // the user's choice; carries over when the ticked days change
  const [kind, setKind] = useState('enter')     // 'enter' opens empty / half-filled days, 'edit' complete ones
  const [valsFor, setValsFor] = useState(null) // the loaded sheet `vals` belong to
  const [vals, setVals] = useState(null)
  const [dirty, setDirty] = useState(() => new Set())
  const [open, setOpen] = useState(null)          // the one day shown with its boxes while editing
  const [focus, setFocus] = useState(null)        // {d, k} of the box being typed in (crosshair)
  const [busy, setBusy] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [draft, setDraft] = useState(null)
  const [copying, setCopying] = useState(false)

  // editing only once the typed values match the sheet on screen (new days arrive before they are seeded)
  const editing = editMode && !!vals && valsFor === data
  const draftKey = mallId && user ? `fm_draft_mpsheet:${user.id}:${mallId}` : null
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
  // keep the typed entries as a draft in this browser (survives leaving the page or a power cut)
  useEffect(() => {
    if (!editing || !draftKey || !dirty.size) return undefined
    const t = window.setTimeout(() => {
      const days = Object.fromEntries([...dirty].map((d) => [d, vals[d]]))
      draftStore.set(draftKey, { days, versions: Object.fromEntries([...dirty].map((d) => [d, dv.versionOf(d)])) })
    }, 400)
    return () => window.clearTimeout(t)
  }, [vals, dirty, editing, draftKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const kinds = useMemo(() => (data ? dayKinds(data) : {}), [data])
  const mayType = can('manpower', 'edit') && data?.rows.length > 0
  const enterDays = data ? typeDays(data, 'enter') : []
  const editDays = data ? typeDays(data, 'edit') : []
  /** Can this day be typed into right now? */
  const canType = (d) => editing && !!meta[d]?.editable && kinds[d] === kind
  const dirtyText = () => `unsaved manpower entries for ${[...dirtyRef.current].sort().map(short).join(', ')}`
  useLeaveGuard(() => dirtyRef.current.size > 0, dirtyText, true)

  const startEdit = (k) => { dv.reset(); setKind(k); setVals(seed(data)); setValsFor(data); setDirty(new Set()); setSaveError(''); setOpen(openFor(data, null, k)); setEditing(true) }
  const cancel = async () => {
    if (dirty.size && !(await confirmLeave())) return
    if (draftKey) draftStore.clear(draftKey)
    setEditing(false); setVals(null); setValsFor(null); setDirty(new Set()); setSaveError(''); setDraft(null); dv.reset()
  }
  const draftDays = draft ? Object.keys(draft.days || {}).filter((d) => meta[d]?.editable) : []
  const restore = () => {
    // reopen in the mode of the first drafted day (Enter for empty / half-filled days, Edit for complete ones)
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

  const setCell = useCallback((d, pid, k, v) => {
    setVals((x) => ({ ...x, [d]: { ...x[d], [pid]: { ...x[d][pid], [k]: v } } }))
    setDirty((s) => (s.has(d) ? s : new Set(s).add(d)))
  }, [])
  const blankPost = (c) => TYPED.every(([k]) => c[k] === '')
  /** Fill the open day's still-blank posts with the figures of the latest saved day in the 7 days before it. */
  const copyPrevious = async () => {
    const d = open
    if (!canType(d)) return
    setCopying(true)
    try {
      const before = Array.from({ length: 7 }, (_, i) => addDaysISO(d, i - 7))
      const r = await api('/reports/manpower-week', { params: { mall_id: mallId, dates: before.join(',') } })
      let idx = -1
      for (let i = r.days.length - 1; i >= 0 && idx < 0; i--) if (r.rows.some((x) => x.days[i])) idx = i
      if (idx < 0) { notify(`No saved manpower in the 7 days before ${short(d)} to copy from.`, 'error'); return }
      const src = Object.fromEntries(r.rows.map((x) => [x.post_id, x.days[idx]]))
      const day = { ...vals[d] }
      let n = 0
      Object.keys(day).forEach((pid) => {
        const c = src[pid]
        if (!c || !blankPost(day[pid])) return
        day[pid] = Object.fromEntries(TYPED.map(([k]) => [k, c[k] == null ? '' : String(c[k])]))
        n++
      })
      if (!n) { notify('Nothing copied – every post already has figures typed.', 'error'); return }
      setVals((x) => ({ ...x, [d]: day }))
      setDirty((s) => (s.has(d) ? s : new Set(s).add(d)))
      notify(`Copied ${short(r.days[idx])} into ${n} post${n === 1 ? '' : 's'} – check and change anything that is different on ${short(d)}.`)
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setCopying(false)
    }
  }
  /** Type the planned manpower as Actual for every post of the open day whose Actual is still blank. */
  const actualIsPlan = () => {
    const d = open
    if (!canType(d)) return
    const i = data.days.indexOf(d)
    const day = { ...vals[d] }
    let n = 0
    data.rows.forEach((r) => {
      if (day[r.post_id].actual !== '') return
      day[r.post_id] = { ...day[r.post_id], actual: String(planOf(r, i)) }
      n++
    })
    if (!n) { notify('Every post already has an Actual figure.', 'error'); return }
    setVals((x) => ({ ...x, [d]: day }))
    setDirty((s) => (s.has(d) ? s : new Set(s).add(d)))
    notify(`Actual set to the plan for ${n} post${n === 1 ? '' : 's'} on ${short(d)} – change any that differ, then split them into G / A / B / C / Abs.`)
  }

  /** A day counts as reported if it was saved before or has anything typed in it. */
  const dayHas = (d, i) => meta[d]?.exists || (vals && Object.values(vals[d]).some((c) => TYPED.some(([k]) => c[k] !== ''))) || data.rows.some((r) => r.days[i])
  const view = useMemo(() => {
    if (!data) return null
    const cellOf = (r, d, i) => {
      if (editing && vals) {
        if (!dayHas(d, i)) return null
        const v = vals[d][r.post_id]
        const present = num(v.g) + num(v.a) + num(v.b) + num(v.c)
        return { ...Object.fromEntries(KEYS.map(([k]) => [k, num(v[k])])), present, planned: r.days[i]?.planned ?? r.planned_mp,
          actual: v.actual === '' ? null : num(v.actual) }
      }
      return r.days[i]
    }
    const rows = data.rows.map((r) => {
      const days = data.days.map((d, i) => cellOf(r, d, i))
      return { ...r, view: days, short: days.reduce((s, c) => s + (c ? Math.max(c.planned - c.present, 0) : 0), 0) }
    })
    const totals = data.days.map((_, i) => {
      const cells = rows.map((r) => r.view[i]).filter(Boolean)
      return cells.length ? { ...Object.fromEntries(COLS.map(([k]) => [k, cells.reduce((s, c) => s + (c[k] ?? 0), 0)])), present: cells.reduce((s, c) => s + c.present, 0) } : null
    })
    return { rows, totals, short: rows.reduce((s, r) => s + r.short, 0) }
  }, [data, vals, editing]) // eslint-disable-line react-hooks/exhaustive-deps

  // Every person on duty that day is present in a shift or absent: G + A + B + C + Abs must equal the
  // post's Actual MP on each day being entered (the server checks it too). Blank shift boxes count as 0;
  // Actual MP must be typed.
  const planOf = (r, i) => r.days[i]?.planned ?? r.planned_mp
  const invalid = useMemo(() => {
    if (!editing) return []
    const out = []
    dirty.forEach((d) => {
      const i = data.days.indexOf(d)
      data.rows.forEach((r) => {
        const v = vals[d][r.post_id]
        const counted = KEYS.reduce((s, [k]) => s + num(v[k]), 0)
        if (v.actual === '') { out.push({ d, pid: r.post_id, post: r.post, counted, mp: null, missing: true }); return }
        const mp = num(v.actual)
        if (counted !== mp) out.push({ d, pid: r.post_id, post: r.post, counted, mp, over: counted > mp })
      })
    })
    return out
  }, [editing, dirty, vals, data]) // eslint-disable-line react-hooks/exhaustive-deps
  const badOf = (d, pid) => invalid.find((x) => x.d === d && x.pid === pid)
  const overs = invalid.filter((x) => x.over)
  const shorts = invalid.filter((x) => !x.over && !x.missing)
  const missing = invalid.filter((x) => x.missing)
  const listOf = (xs) => `${xs.slice(0, 4).map((x) => (x.missing ? `${x.post}, ${short(x.d)}` : `${x.post}, ${short(x.d)}: ${x.counted} of Actual ${x.mp}`)).join('; ')}${xs.length > 4 ? ` +${xs.length - 4} more` : ''}`

  const save = async () => {
    setBusy(true)
    setSaveError('')
    try {
      const days = [...dirty].sort().map((d) => ({
        date: d, version: dv.versionOf(d),
        rows: data.rows.map((r) => ({ post_id: r.post_id, ...Object.fromEntries(KEYS.map(([k]) => [k, num(vals[d][r.post_id][k])])), actual: vals[d][r.post_id].actual })),
      }))
      const r = await api('/forms/manpower-week', { method: 'PUT', body: { mall_id: mallId, days } })
      if (draftKey) draftStore.clear(draftKey)
      setDirty(new Set())
      setEditing(false) // saved: back to the read-only sheet
      notify(`Saved manpower for ${r.saved.map(short).join(', ')} (${data.rows.length} posts each)`)
      reload()
      onSaved?.()
    } catch (e) {
      setSaveError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const exportCsv = () => {
    const header = ['Service', 'Post', 'MP', ...data.days.flatMap((d) => COLS.map(([, l]) => `${d} ${l}`)), 'Short Fall']
    const rows = data.rows.map((r) => [r.category, r.post, r.planned_mp,
      ...r.days.flatMap((c) => COLS.map(([k]) => (c ? c[k] : ''))), r.week_shortfall])
    downloadCSV(`manpower_${mall?.code}_${data.days[0]}_${data.days[data.days.length - 1]}.csv`, header, rows)
  }

  if (!dates.length) return <div className="card"><Empty title="No days selected">Tick one or more days in the wheel above to see and enter them.</Empty></div>
  if (error) return <ErrorBox error={error} onRetry={reload} />
  if (!data) return <Spinner />
  const groups = view ? groupByCategory(view.rows) : []
  const folded = (d) => editing && d !== open
  const restorable = draftDays.length > 0 && !editing
  const range = data.days.length === 1 ? fmtDate(data.days[0]) : `${short(data.days[0])} – ${short(data.days[data.days.length - 1])}`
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
      {missing.length > 0 && (
        <Alert type="warning">
          Type the <strong>Actual</strong> manpower for {missing.length} post{missing.length === 1 ? '' : 's'} before you can save ({listOf(missing)}).
        </Alert>
      )}
      {overs.length > 0 && (
        <Alert type="error">
          G + A + B + C + Abs is <strong>more than Actual</strong> for {overs.length} post{overs.length === 1 ? '' : 's'} – fix the red boxes ({listOf(overs)}).
        </Alert>
      )}
      {shorts.length > 0 && (
        <Alert type="warning">
          {shorts.length} post{shorts.length === 1 ? ' does' : 's do'} not add up to Actual yet – G + A + B + C + Abs must equal Actual before you can save
          (amber boxes: {listOf(shorts)}).
        </Alert>
      )}
      <DraftClash clash={dv.clash} metaOf={(d) => meta[d]} onKeepMine={dv.keepMine} onTakeTheirs={takeTheirs} />
      {saveError && <Alert type="error">{saveError} Nothing was saved – your entries are still here.</Alert>}
      <div className={`card print-sheet ${editing ? 'week-editing' : ''} ${loading ? 'is-loading' : ''}`}>
        <div className="sheet-actions no-print">
          {editing && <span className={`sheet-mode is-${kind}`}>{kind === 'enter' ? 'Entering days not filled (or half filled)' : 'Editing fully entered days'}</span>}
          <div className="toolbar-right">
            {!editing && data.rows.length > 0 && <SheetFile form="manpower" mallId={mallId} dates={data.days} canEdit={can('manpower', 'edit')} onUploaded={() => { reload(); onSaved?.() }} />}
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
            {editing && canType(open) && (
              <button className="btn btn-sm" onClick={copyPrevious} disabled={copying}
                title={`Fill the posts still blank on ${short(open)} with the latest saved day before it (up to 7 days back)`}>
                {copying ? <span className="spinner" /> : <ClipboardCopy size={15} />} Copy {open === todayISO() ? 'yesterday' : 'previous day'}
              </button>
            )}
            {editing && canType(open) && (
              <button className="btn btn-sm" onClick={actualIsPlan} title={`Type the planned manpower as Actual for every post on ${short(open)} whose Actual is still blank`}>
                <Target size={15} /> Actual = Plan
              </button>
            )}
            {editing && <button className="btn btn-ghost" onClick={cancel}><X size={15} /> Cancel</button>}
            {editing && (
              <button className="btn btn-primary" onClick={save} disabled={busy || !dirty.size || invalid.length > 0 || dv.clash.length > 0}>
                {busy ? <span className="spinner spinner-light" /> : <Save size={15} />} Save {dirty.size ? `${dirty.size} day(s)` : ''}
              </button>
            )}
          </div>
        </div>
        <div className="print-only print-title">UNIT: {mall?.name} — DSR Outsourced Manpower — {range}</div>
        {!data.rows.length ? <Empty title="No posts configured for this project" /> : (
          <div className="table-scroll">
            <table className="table sheet-table week-table" onKeyDown={editing ? gridKeyDown : undefined}
              onFocus={(e) => { const { d, k } = e.target.dataset || {}; if (d) setFocus({ d, k }) }}
              onBlur={() => setFocus(null)}>
              <thead>
                <tr>
                  <th colSpan={3} className="th-group">Planned</th>
                  {data.days.map((d) => {
                    const m = meta[d]
                    const locked = editing && !m?.editable
                    const other = editing && m?.editable && kinds[d] !== kind // the other kind - read-only in this mode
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
                      <th key={d} colSpan={COLS.length} className={cls} title={locked ? m?.lock_reason || 'Locked' : undefined}>
                        {locked && <Lock size={11} aria-label="Locked" />}{' '}
                        <span>{short(d)}</span>
                      </th>
                    )
                  })}
                  <th rowSpan={2} className="num">Short fall <Tip k="short_fall" /></th>
                </tr>
                <tr>
                  <th>Service</th><th>Post</th><th className="num">MP <Tip k="mp" /></th>
                  {data.days.map((d) => (folded(d)
                    ? <th key={d} className="num day-fold-h">Present</th>
                    : COLS.map(([k, l]) => <th key={d + k} className={`num ${k === 'g' ? 'day-start' : ''} ${k === 'planned' ? 'mp-plan' : ''} ${focus?.d === d && focus?.k === k ? 'is-focus' : ''}`}
                      title={k === 'planned' ? 'Planned manpower (from the master)' : k === 'actual' ? 'Actual manpower on duty that day' : undefined}>{l} <Tip k={k} /></th>)))}
                </tr>
              </thead>
              <tbody>
                {groups.map((g) => g.rows.map((r, i) => (
                  <tr key={r.post_id}>
                    {i === 0 && <th rowSpan={g.rows.length} className="cat-cell">{g.category}</th>}
                    <td className="nowrap post-cell">{r.post}</td>
                    <td className="num strong">{r.planned_mp}</td>
                    {data.days.map((d, di) => {
                      const c = r.view[di]
                      if (folded(d)) {
                        const gap = c ? c.planned - c.present : 0
                        return (
                          <td key={d} className={`num day-fold ${!c ? 'no-data' : ''} ${badOf(d, r.post_id) ? (badOf(d, r.post_id).over ? 'mp-over' : 'mp-short') : ''}`}>
                            <button type="button" tabIndex={-1} className={`day-fold-cell ${gap > 0 ? 'text-critical' : ''}`} onClick={() => setOpen(d)} title={c ? `${c.present} present of ${c.planned}` : 'Not filled'}>
                              {c ? c.present : '·'}
                            </button>
                          </td>
                        )
                      }
                      const editable = canType(d)
                      const bad = editable ? badOf(d, r.post_id) : null
                      return COLS.map(([k, l]) => (k === 'planned' ? (
                        <td key={d + k} className={`num mp-plan ${!c && !editable ? 'no-data' : ''}`} title="Planned manpower (from the master)">
                          {c ? c.planned : editable ? planOf(r, di) : ''}
                        </td>
                      ) : (
                        <td key={d + k} className={`num ${k === 'g' ? 'day-start' : ''} ${!c && !editable ? 'no-data' : ''} ${editable ? 'wk-cell' : ''} ${bad && (k !== 'actual' || bad.missing) ? (bad.over ? 'mp-over' : 'mp-short') : ''} ${c && k === 'absent' && c.absent ? 'text-critical' : ''}`}
                          title={bad ? (bad.missing ? 'Type the Actual manpower on duty that day' : `G + A + B + C + Abs is ${bad.counted} – it must equal Actual (${bad.mp})`) : undefined}>
                          {editable ? (
                            <input type="number" inputMode="numeric" min="0" step="1" className="wk-input" data-d={d} data-k={k}
                              value={vals[d][r.post_id][k]} onChange={(e) => setCell(d, r.post_id, k, e.target.value)}
                              onFocus={(e) => e.target.select()} onWheel={(e) => e.currentTarget.blur()}
                              aria-label={`${r.post} ${short(d)} ${l}`} />
                          ) : c ? (c[k] ?? '') : ''}
                        </td>
                      )))
                    })}
                    <td className={`num strong ${r.short ? 'text-critical' : ''}`}>{r.short}</td>
                  </tr>
                )))}
              </tbody>
              <tfoot>
                <tr>
                  <th colSpan={2}>Total</th>
                  <td className="num">{data.planned_total}</td>
                  {view.totals.map((t, di) => (folded(data.days[di])
                    ? <td key={di} className="num day-fold">{t ? t.present : ''}</td>
                    : <Fragment key={di}>{COLS.map(([k]) => <td key={k} className={`num ${k === 'g' ? 'day-start' : ''} ${k === 'planned' ? 'mp-plan' : ''}`}>{t ? t[k] : ''}</td>)}</Fragment>))}
                  <td className="num">{view.short}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        )}
        <div className="muted small">Empty columns mean no report was submitted that day. Plan = planned manpower from the master; Actual = manpower on duty that day (G + A + B + C + Abs). Short fall = Σ max(planned − present, 0) over the reported days shown.</div>

      </div>
    </>
  )
}
