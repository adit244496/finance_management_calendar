import { useEffect, useMemo, useRef, useState } from 'react'
import { Download, History, Lock, Pencil, PencilLine, Printer, Save, X } from 'lucide-react'
import { Alert, Empty, ErrorBox, NumInput, Spinner, Tip } from '../../components/ui'
import { api } from '../../lib/api'
import { useApp } from '../../lib/context'
import { downloadCSV, fmtDate, fmtDateTime, fmtNum, footfallMetrics, fromISO, n0 } from '../../lib/format'
import { gridKeyDown } from '../../lib/gridKeys'
import { confirmLeave, draftStore, useLeaveGuard } from '../../lib/leaveGuard'
import { useFetch } from '../../lib/useFetch'
import { DraftClash, useDraftVersions } from './draftVersions'
import SheetFile from './SheetFile'

/** Entered columns (in paper order) and the auto-calculated ones that follow them. */
const INPUTS = [
  ['mall_ff', 'MALL'], ['inox_ff', 'INOX'],
  ['tw_nos', "NO's"], ['tw_collection', 'Collection', 0.01], ['tw_free', 'Free no'],
  ['fw_nos', "NO's"], ['fw_collection', 'Collection', 0.01], ['fw_free', 'Free no'],
]
/** Glossary key of each entered column (for the "?" tips) and its plain name (for the blank-box warning). */
const TIP_OF = { mall_ff: 'mall_ff', inox_ff: 'inox_ff', tw_nos: 'nos', fw_nos: 'nos', tw_collection: 'collection', fw_collection: 'collection', tw_free: 'free', fw_free: 'free' }
const NAME_OF = {
  mall_ff: 'Mall footfall', inox_ff: 'INOX footfall', tw_nos: '2-wheeler count', tw_collection: '2-wheeler collection', tw_free: '2-wheeler free',
  fw_nos: '4-wheeler count', fw_collection: '4-wheeler collection', fw_free: '4-wheeler free',
}
const CALC = [
  ['total_vehicles', 'Vehicle', 0], ['total_collection', 'Collection', 2], ['total_free', 'Free no', 0],
  ['ff_to_collection', 'FF to Clctn', 2], ['ff_to_vehicle', 'FF to vehicle', 2], ['tw_to_fw', '2W to 4W', 2],
  ['ff_to_inox', 'TFF to FF Inx', 2], ['inox_collection_impact', 'Inx Clctn impct', 2],
]
const FIELDS = INPUTS.map(([k]) => k)
const short = (d) => fmtDate(d, { weekday: 'short', day: 'numeric', month: 'short' })
const blankRow = (v) => FIELDS.every((k) => v[k] === '' || v[k] == null)
const fromRow = (r) => ({ ...Object.fromEntries(FIELDS.map((k) => [k, r.exists ? String(r[k] ?? '') : ''])), anomaly_note: r.anomaly_note || '' })
/** Typed values for every row of a loaded sheet. */
const seedFrom = (d) => Object.fromEntries(d.rows.map((r) => [r.date, fromRow(r)]))
/** 'enter' = date not filled yet, 'edit' = date already saved (a saved footfall date is always complete). */
const kindOf = (r) => (r.exists ? 'edit' : 'enter')
const rowErrors = (v) => [
  n0(v.tw_free) > n0(v.tw_nos) && '2 Wheeler free count is more than the number of vehicles',
  n0(v.fw_free) > n0(v.fw_nos) && '4 Wheeler free count is more than the number of vehicles',
].filter(Boolean)

/**
 * DSR – Mall Footfall & Parking for the dates ticked in the day wheel, one row per date (the Sample DSR
 * parking layout). "Enter / edit" turns every editable date into a row of inputs; one Save stores them all.
 */
export default function FootfallSheet({ mallId, dates, onDirty, onSaved }) {
  const { mall, can, notify, user } = useApp()
  const { data, error, loading, reload } = useFetch(mallId && dates.length ? '/forms/footfall-days' : null, { mall_id: mallId, dates: dates.join(',') })
  const [editMode, setEditing] = useState(false) // the user's choice; carries over when the ticked dates change
  const [kind, setKind] = useState('enter')     // 'enter' opens empty dates, 'edit' opens saved ones
  const [vals, setVals] = useState(null)       // {date: {field: '', anomaly_note}}
  const [valsFor, setValsFor] = useState(null) // the loaded sheet `vals` belong to
  const [dirty, setDirty] = useState(() => new Set())
  const [busy, setBusy] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [draft, setDraft] = useState(null)
  const [askBlank, setAskBlank] = useState(false) // Save was pressed with some boxes left blank
  const blankRef = useRef(null)
  // editing only once the typed values match the sheet on screen (new dates arrive before they are seeded)
  const editing = editMode && !!vals && valsFor === data
  const draftKey = mallId && user ? `fm_draft_ffsheet:${user.id}:${mallId}` : null
  const dirtyRef = useRef(dirty)
  dirtyRef.current = dirty
  useEffect(() => { onDirty?.(dirty.size > 0) }, [dirty, onDirty])
  useLeaveGuard(() => dirtyRef.current.size > 0, () => `unsaved footfall entries for ${[...dirtyRef.current].sort().map(short).join(', ')}`, true)

  useEffect(() => {
    setDirty(new Set()); setSaveError(''); setAskBlank(false); dv.reset()
    setDraft(draftKey ? draftStore.get(draftKey) : null)
    if (editMode && data?.rows.some((r) => r.editable && kindOf(r) === kind)) { setVals(seedFrom(data)); setValsFor(data) } // keep editing the newly ticked dates
    else { setEditing(false); setVals(null); setValsFor(null) }
  }, [data]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!editing || !draftKey || !dirty.size) return undefined
    const t = window.setTimeout(() => draftStore.set(draftKey, {
      days: Object.fromEntries([...dirty].map((d) => [d, vals[d]])),
      versions: Object.fromEntries([...dirty].map((d) => [d, dv.versionOf(d)])), // what each day started from
    }), 400)
    return () => window.clearTimeout(t)
  }, [vals, dirty, editing, draftKey])

  const byDate = useMemo(() => Object.fromEntries((data?.rows || []).map((r) => [r.date, r])), [data])
  const dv = useDraftVersions((d) => byDate[d]) // versions the typed figures started from (two people, one day)
  const mayType = can('footfall', 'edit')
  const enterDays = (data?.rows || []).filter((r) => r.editable && kindOf(r) === 'enter').map((r) => r.date)
  const editDays = (data?.rows || []).filter((r) => r.editable && kindOf(r) === 'edit').map((r) => r.date)
  const seed = () => seedFrom(data)
  const startEdit = (k) => { dv.reset(); setAskBlank(false); setKind(k); setVals(seed()); setValsFor(data); setDirty(new Set()); setSaveError(''); setEditing(true) }
  const cancel = async () => {
    if (dirty.size && !(await confirmLeave())) return
    if (draftKey) draftStore.clear(draftKey)
    setEditing(false); setVals(null); setValsFor(null); setDirty(new Set()); setSaveError(''); setDraft(null); setAskBlank(false); dv.reset()
  }
  const draftDays = draft ? Object.keys(draft.days || {}).filter((d) => byDate[d]?.editable) : []
  const restore = () => {
    // reopen in the mode of the first drafted date (Enter for unfilled dates, Edit for filled ones)
    const k = kindOf(byDate[draftDays[0]])
    const days = draftDays.filter((d) => kindOf(byDate[d]) === k)
    const base = seed()
    days.forEach((d) => { base[d] = { ...base[d], ...draft.days[d] } })
    setKind(k); setVals(base); setValsFor(data); setDirty(new Set(days))
    setSaveError(''); setEditing(true); setDraft(null)
    dv.restored(draft, days)
    notify(`Restored your unsaved entries for ${days.map(short).join(', ')}`)
  }
  /** Restored dates that someone saved meanwhile: drop my figures for them and show the saved ones. */
  const takeTheirs = () => {
    const days = dv.takeTheirs()
    const fresh = seed()
    setVals((v) => ({ ...v, ...Object.fromEntries(days.map((d) => [d, fresh[d]])) }))
    setDirty((s) => { const n = new Set(s); days.forEach((d) => n.delete(d)); return n })
  }
  const set = (d, k, v) => {
    setVals((x) => ({ ...x, [d]: { ...x[d], [k]: v } }))
    setDirty((s) => (s.has(d) ? s : new Set(s).add(d)))
  }

  // values shown per row: typed values while editing (with live ratios), saved values otherwise
  const shown = useMemo(() => {
    if (!data) return []
    return data.rows.map((r) => {
      if (editing && vals && r.editable && kindOf(r) === kind) {
        const v = vals[r.date]
        const has = !blankRow(v)
        return { ...r, input: true, v, calc: has ? footfallMetrics(v) : null, has, errors: has ? rowErrors(v) : [] }
      }
      return { ...r, input: false, has: r.exists, calc: r.exists ? r : null, errors: [] }
    })
  }, [data, vals, editing])
  const totals = useMemo(() => {
    const rows = shown.filter((r) => r.has)
    if (!rows.length) return null
    const t = Object.fromEntries(FIELDS.map((k) => [k, rows.reduce((s, r) => s + n0(r.input ? r.v[k] : r[k]), 0)]))
    return { ...t, ...footfallMetrics(t) }
  }, [shown])
  const invalid = shown.filter((r) => r.input && dirty.has(r.date) && r.errors.length)
  // dates being saved that have some figures but also blank boxes (blank boxes are saved as 0)
  const gaps = useMemo(() => (editing && vals ? [...dirty].sort()
    .filter((d) => vals[d] && !blankRow(vals[d]))
    .map((d) => ({ d, fields: FIELDS.filter((k) => vals[d][k] === '' || vals[d][k] == null) }))
    .filter((g) => g.fields.length) : []), [editing, vals, dirty])
  const gapOf = (d, k) => askBlank && gaps.some((g) => g.d === d && g.fields.includes(k))
  useEffect(() => { if (askBlank) blankRef.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }) }, [askBlank])

  const save = async (blanksOk = false) => {
    if (!blanksOk && gaps.length) { setAskBlank(true); return } // ask first: fill them, or save them as 0
    setAskBlank(false)
    setBusy(true)
    setSaveError('')
    try {
      const days = [...dirty].sort()
        .filter((d) => !(blankRow(vals[d]) && !byDate[d].exists && !vals[d].anomaly_note.trim())) // untouched blank new rows
        .map((d) => ({ date: d, version: dv.versionOf(d), ...Object.fromEntries(FIELDS.map((k) => [k, n0(vals[d][k])])), anomaly_note: vals[d].anomaly_note }))
      if (!days.length) { setSaveError('Type some figures first.'); return }
      const r = await api('/forms/footfall-days', { method: 'PUT', body: { mall_id: mallId, days } })
      if (draftKey) draftStore.clear(draftKey)
      setDirty(new Set())
      setEditing(false) // saved: back to the read-only sheet
      notify(`Saved footfall & parking for ${r.saved.map(short).join(', ')}`)
      reload()
      onSaved?.()
    } catch (e) {
      setSaveError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const exportCsv = () => {
    const head = ['Date', ...INPUTS.map(([, l], i) => `${['FF', 'FF', '2W', '2W', '2W', '4W', '4W', '4W'][i]} ${l}`), ...CALC.map(([, l]) => l), 'Anomaly note', 'Updated by']
    downloadCSV(`footfall_${mall?.code}_${data.dates[0]}_${data.dates[data.dates.length - 1]}.csv`, head,
      data.rows.map((r) => [r.date, ...FIELDS.map((k) => (r.exists ? r[k] : '')), ...CALC.map(([k]) => (r.exists ? r[k] : '')), r.anomaly_note || '', r.updated_by || '']))
  }

  if (!dates.length) return <div className="card"><Empty title="No dates selected">Tick one or more dates in the wheel above to see and enter them.</Empty></div>
  if (error) return <ErrorBox error={error} onRetry={reload} />
  if (!data) return <Spinner />
  const range = data.dates.length === 1 ? fmtDate(data.dates[0]) : `${short(data.dates[0])} – ${short(data.dates[data.dates.length - 1])}`
  return (
    <>
      {draftDays.length > 0 && !editing && (
        <Alert type="warning">
          <span className="draft-bar">
            <History size={16} aria-hidden />
            <span>You have <strong>unsaved entries</strong> for {draftDays.sort().map(short).join(', ')} from {fmtDateTime(draft.at.replace(/Z$/, ''))}.</span>
            <button className="btn btn-sm btn-primary" onClick={restore}>Restore</button>
            <button className="btn btn-sm btn-ghost" onClick={() => { draftStore.clear(draftKey); setDraft(null) }}>Discard</button>
          </span>
        </Alert>
      )}
      <DraftClash clash={dv.clash} metaOf={(d) => byDate[d] && { ...byDate[d], saved_by: byDate[d].saved_by || byDate[d].updated_by, saved_at: byDate[d].saved_at || byDate[d].updated_at }} onKeepMine={dv.keepMine} onTakeTheirs={takeTheirs} />
      {saveError && <Alert type="error">{saveError} Nothing was saved – your entries are still here.</Alert>}
      {invalid.length > 0 && <Alert type="error">{invalid.map((r) => `${short(r.date)}: ${r.errors.join('; ')}`).join(' · ')}</Alert>}
      <div className={`card print-sheet paper ${loading ? 'is-loading' : ''}`}>
        <div className="sheet-actions no-print">
          {editing && <span className={`sheet-mode is-${kind}`}>{kind === 'enter' ? 'Entering dates not filled yet' : 'Editing saved dates'}</span>}
          <div className="toolbar-right">
            {!editing && <SheetFile form="footfall" mallId={mallId} dates={data.dates} canEdit={can('footfall', 'edit')} onUploaded={() => { reload(); onSaved?.() }} />}
            {!editing && <button className="btn btn-sm" onClick={exportCsv}><Download size={15} /> CSV</button>}
            {!editing && <button className="btn btn-sm" onClick={() => window.print()}><Printer size={15} /> Print</button>}
            {!editing && mayType && (
              <button className="btn btn-primary" onClick={() => startEdit('enter')} disabled={!enterDays.length}
                title={enterDays.length ? `Fill ${enterDays.length} date(s) that have no entry yet` : 'Every editable ticked date is already filled – use Edit'}>
                <PencilLine size={15} /> Enter{enterDays.length ? ` (${enterDays.length})` : ''}
              </button>
            )}
            {!editing && mayType && (
              <button className="btn" onClick={() => startEdit('edit')} disabled={!editDays.length}
                title={editDays.length ? `Change ${editDays.length} date(s) already filled` : 'No editable ticked date is filled yet – use Enter'}>
                <Pencil size={15} /> Edit{editDays.length ? ` (${editDays.length})` : ''}
              </button>
            )}
            {editing && <button className="btn btn-ghost" onClick={cancel}><X size={15} /> Cancel</button>}
            {editing && (
              <button className="btn btn-primary" onClick={() => save()} disabled={busy || !dirty.size || invalid.length > 0 || dv.clash.length > 0}>
                {busy ? <span className="spinner spinner-light" /> : <Save size={15} />} Save {dirty.size ? `${dirty.size} date(s)` : ''}
              </button>
            )}
          </div>
        </div>
        {editing && askBlank && gaps.length > 0 && (
          <div ref={blankRef}>
            <Alert type="warning">
              <span>
                <strong>Some boxes are blank</strong> – {gaps.map((g) => `${short(g.d)}: ${g.fields.map((k) => NAME_OF[k]).join(', ')}`).join(' · ')}.
                {' '}Blank boxes are saved as <strong>0</strong>. Fill them (they are marked in amber), or save them as 0 if that is right.
              </span>
              <button className="btn btn-sm" onClick={() => setAskBlank(false)}>Go back and fill</button>
              <button className="btn btn-sm btn-primary" onClick={() => save(true)} disabled={busy || invalid.length > 0 || dv.clash.length > 0}>Save, blanks = 0</button>
            </Alert>
          </div>
        )}
        <div className="table-scroll">
          <table className="paper-table ff-paper ff-sheet" onKeyDown={editing ? gridKeyDown : undefined}>
            <thead>
              <tr className="paper-top">
                <th colSpan={5} className="paper-unit">UNIT : <span>{data.mall.name}</span></th>
                <th colSpan={10} className="paper-title">DSR <Tip k="DSR" /> - MALL FOOT FALL &amp; PARKING COLLECTION</th>
                <th colSpan={3} className="paper-datehead">DATE: <span>{range}</span></th>
              </tr>
              <tr>
                <th rowSpan={2} className="paper-grp">DATE</th>
                <th colSpan={2} className="paper-grp">FOOT FALL</th>
                <th colSpan={3} className="paper-grp">2 WHEELER <Tip k="tw" /></th>
                <th colSpan={3} className="paper-grp">4 WHEELER <Tip k="fw" /></th>
                <th colSpan={3} className="paper-grp paper-calc-h">TOTAL</th>
                <th colSpan={5} className="paper-grp paper-calc-h">DATA RATIO WITH</th>
                <th rowSpan={2} className="paper-grp">ANALYSIS NOTE OF ANOMALY</th>
              </tr>
              <tr>
                {INPUTS.map(([k, l]) => <th key={k}>{l} <Tip k={TIP_OF[k]} /></th>)}
                {CALC.map(([k, l]) => <th key={k} className="paper-calc-h">{l} <Tip k={k} /></th>)}
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => {
                const wd = fromISO(r.date).toLocaleDateString('en-IN', { weekday: 'short' })
                const locked = editing && !r.editable
                const other = editing && r.editable && !r.input // the other kind (filled / not filled) - read-only now
                return (
                  <tr key={r.date} className={`${other ? 'row-other' : ''} ${r.input ? 'row-editing' : ''} ${dirty.has(r.date) ? 'row-dirty' : ''} ${!r.has && !r.input ? 'row-missing' : ''} ${r.errors.length ? 'row-invalid' : ''}`}>
                    <td className="paper-date-cell" title={locked ? r.lock_reason : other ? (kind === 'enter' ? 'Already filled – use Edit to change it' : 'Not filled yet – use Enter') : r.updated_by ? `Updated by ${r.updated_by} · ${fmtDateTime(r.updated_at)}` : 'Not filled yet'}>
                      {locked && <Lock size={11} aria-label="Locked" />} <strong>{fmtDate(r.date, { day: '2-digit', month: 'short' })}</strong>
                      <span className="wd">{wd}</span>
                    </td>
                    {INPUTS.map(([k, l, step]) => (r.input ? (
                      <td key={k} className="cell-input">
                        <NumInput value={r.v[k]} onChange={(val) => set(r.date, k, val)} step={step || 1} aria-label={`${short(r.date)} ${l}`}
                          invalid={(k === 'tw_free' && n0(r.v.tw_free) > n0(r.v.tw_nos)) || (k === 'fw_free' && n0(r.v.fw_free) > n0(r.v.fw_nos))}
                          warn={gapOf(r.date, k)} />
                      </td>
                    ) : <td key={k} className="num">{r.has ? fmtNum(r[k], step ? 2 : 0) : ''}</td>))}
                    {CALC.map(([k, , dg]) => <td key={k} className="num paper-calc">{r.calc ? fmtNum(r.calc[k], dg) : ''}</td>)}
                    <td className={r.input ? 'cell-input ff-note-cell' : 'note-cell ff-note-cell'}>
                      {r.input
                        ? <input type="text" className="ff-note-input" value={r.v.anomaly_note} onChange={(e) => set(r.date, 'anomaly_note', e.target.value)} placeholder="Festival, rain, system down…" aria-label={`${short(r.date)} anomaly note`} />
                        : r.has ? (r.anomaly_note || <span className="muted">—</span>) : <em className="muted">Not filled</em>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
            {totals && (
              <tfoot>
                <tr>
                  <th>TOTAL</th>
                  {INPUTS.map(([k, , step]) => <td key={k} className="num">{fmtNum(totals[k], step ? 2 : 0)}</td>)}
                  {CALC.map(([k, , dg]) => <td key={k} className="num">{fmtNum(totals[k], dg)}</td>)}
                  <td />
                </tr>
              </tfoot>
            )}
          </table>
        </div>
        <div className="paper-foot muted small">
          <span>One row per ticked date · TOTAL is over the dates shown that have figures · TOTAL and DATA RATIO columns are calculated automatically · Collection in ₹</span>
        </div>
      </div>
    </>
  )
}
