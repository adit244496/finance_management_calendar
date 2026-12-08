import { Fragment, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CalendarClock, CalendarRange, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, Download, History, Printer, Sheet } from 'lucide-react'
import MallFilter, { useMallSelection } from '../../components/MallFilter'
import { Alert, Empty, ErrorBox, PageHeader, Spinner } from '../../components/ui'
import { apiDownload } from '../../lib/api'
import { hasFootfall, useApp } from '../../lib/context'
import { addDaysISO, fmtDate, fmtNum, todayISO } from '../../lib/format'
import { useFetch } from '../../lib/useFetch'

/**
 * The DSR reports (Footfall & parking, Outsourced manpower, Equipment status): every project the user
 * chooses (all, a segment, several or one), date-wise, in the layout of the organisation's Sample DSR
 * workbook - downloadable as that workbook for up to a year. The screen pages through long ranges.
 */
const META = {
  footfall: { title: 'DSR – Mall Footfall & Parking Collection', page: 31, file: 'Footfall_Parking' },
  manpower: { title: 'DSR – Outsourced Manpower', page: 7, file: 'Outsourced_Manpower' },
  equipment: { title: 'DSR – Equipment Status', page: 7, file: 'Equipment_Status' },
}
const MAX_DAYS = 366
const FF_COLS = [
  ['mall_ff', 'Mall'], ['inox_ff', 'INOX'],
  ['tw_nos', "No's"], ['tw_collection', 'Collection'], ['tw_free', 'Free no'],
  ['fw_nos', "No's"], ['fw_collection', 'Collection'], ['fw_free', 'Free no'],
  ['total_vehicles', 'Vehicle'], ['total_collection', 'Collection'], ['total_free', 'Free no'],
  ['ff_to_collection', 'FF to Clctn', 2], ['ff_to_vehicle', 'FF to vehicle', 2], ['tw_to_fw', '2W to 4W', 2],
  ['ff_to_inox', 'TFF to FF Inx', 2], ['inox_collection_impact', 'Inx Clctn impact', 2],
]
const SUBS = { equipment: ["Total NO's", 'S', 'U/S', 'U/S Frm'], manpower: ['G', 'A', 'B', 'C', 'Abs', 'Plan', 'Actual'] }  // Plan = planned MP (master), Actual = on duty
const short = (iso) => fmtDate(iso, { day: '2-digit', month: 'short' })
const dmy = (iso) => (iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)}` : '')
const daysBetween = (a, b) => Math.round((new Date(`${b}T00:00:00`) - new Date(`${a}T00:00:00`)) / 86400000) + 1
const fyStart = (iso) => { const y = Number(iso.slice(0, 4)); return Number(iso.slice(5, 7)) >= 4 ? `${y}-04-01` : `${y - 1}-04-01` }

/** Equipment views besides the date-wise sheet (passed in by the Equipment page). */
export const EQUIPMENT_VIEWS = [
  ['sheet', 'Date-wise sheet', Sheet], ['status', 'Status on date (KPIs)', CalendarClock],
  ['history', 'History', History], ['period', 'Period report', CalendarRange],
]

/** Page shell: title, view picker (equipment), project filter, and the chosen view. */
export default function ReportPage({ kind, views }) {
  const meta = META[kind]
  const [sp, setSp] = useSearchParams()
  // Footfall & parking: only projects whose segment records footfall and parking
  const selection = useMallSelection(kind === 'footfall' ? hasFootfall : null)
  const raw = sp.get('view')
  const view = views ? ({ date: 'status' }[raw] || (views[raw] ? raw : 'sheet')) : 'sheet'
  const setParam = (patch) => {
    const p = new URLSearchParams(sp)
    Object.entries(patch).forEach(([k, v]) => (v ? p.set(k, v) : p.delete(k)))
    setSp(p)
  }
  const scopeLabel = selection.malls.length === 1 ? selection.malls[0].name
    : selection.all ? 'All projects'
    : selection.ids.length === 1 ? (selection.malls.find((m) => m.id === selection.ids[0])?.name || '1 project')
      : `${selection.ids.length} projects`
  const View = views?.[view]
  const viewMeta = EQUIPMENT_VIEWS.find(([k]) => k === view)
  return (
    <>
      <PageHeader eyebrow={`Reports${views && view !== 'sheet' ? ` · ${viewMeta?.[1]}` : ''}`} title={meta.title} subtitle={scopeLabel}>
        {views && (
          <label className="view-pick">
            <span className="sr-only">Report view</span>
            <select value={view} onChange={(e) => setParam({ view: e.target.value === 'sheet' ? '' : e.target.value, page: '' })}>
              {EQUIPMENT_VIEWS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </label>
        )}
        <MallFilter selection={selection} />
      </PageHeader>
      {view === 'sheet'
        ? <DateSheet kind={kind} selection={selection} scopeLabel={scopeLabel} sp={sp} setParam={setParam} />
        : <View selection={selection} scopeLabel={scopeLabel} sp={sp} setParam={setParam} />}
    </>
  )
}

/** The Sample-DSR style sheet: range presets (up to a year), paging on screen, whole range in Excel. */
function DateSheet({ kind, selection, scopeLabel, sp, setParam }) {
  const meta = META[kind]
  const { notify } = useApp()
  const yesterday = addDaysISO(todayISO(), -1)
  const to = sp.get('to') || yesterday
  const from = sp.get('from') || (kind === 'footfall' ? `${to.slice(0, 7)}-01` : to)
  const span = from <= to ? daysBetween(from, to) : 0
  const tooLong = span > MAX_DAYS
  const pages = Math.max(1, Math.ceil(span / meta.page))
  const page = Math.min(pages, Math.max(1, Number(sp.get('page')) || 1))
  const pageFrom = addDaysISO(from, (page - 1) * meta.page)
  const pageTo = [addDaysISO(pageFrom, meta.page - 1), to].sort()[0]
  const params = { kind, from, to, mall_ids: selection.param }
  const { data, error, loading, reload } = useFetch(!tooLong && span > 0 ? '/reports/consolidated' : null,
    { ...params, page_from: pageFrom, page_to: pageTo })
  const [busy, setBusy] = useState(false)
  const setRange = (a, b) => setParam({ from: a, to: b, page: '' })

  const presets = [
    ['Yesterday', yesterday, yesterday],
    ['Last 7 days', addDaysISO(yesterday, -6), yesterday],
    ['This month', `${yesterday.slice(0, 7)}-01`, yesterday],
    ['Last 3 months', addDaysISO(yesterday, -90), yesterday],
    ['This FY', fyStart(yesterday), yesterday],
    ['Last 12 months', addDaysISO(yesterday, -364), yesterday],
  ]
  const download = async () => {
    setBusy(true)
    try {
      const who = selection.all ? 'All_Projects' : selection.ids.length === 1 ? (selection.malls.find((m) => m.id === selection.ids[0])?.code || 'Project') : `${selection.ids.length}_Projects`
      await apiDownload('/reports/consolidated.xlsx', params, `DSR_${meta.file}_${who}_${dmy(from)}${from !== to ? `_to_${dmy(to)}` : ''}.xlsx`)
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  const slow = kind !== 'footfall' && span > 92

  return (
    <>
      <div className="filter-bar cx-filters">
        <div className="seg" role="group" aria-label="Quick range">
          {presets.map(([label, a, b]) => (
            <button key={label} className={from === a && to === b ? 'active' : ''} onClick={() => setRange(a, b)}>{label}</button>
          ))}
        </div>
        <label className="filter">From <input type="date" value={from} max={to} onChange={(e) => e.target.value && setRange(e.target.value, to)} /></label>
        <label className="filter">To <input type="date" value={to} min={from} max={todayISO()} onChange={(e) => e.target.value && setRange(from, e.target.value)} /></label>
        <span className="toolbar-right">
          <button className="btn btn-primary" onClick={download} disabled={busy || tooLong || !span} title={slow ? 'A long range can take up to half a minute' : ''}>
            {busy ? <span className="spinner spinner-light" /> : <Download size={15} />} {busy ? 'Preparing Excel…' : `Download Excel${span > 1 ? ` (${span} days)` : ''}`}
          </button>
          <button className="btn" onClick={() => window.print()} disabled={!data}><Printer size={15} /> Print</button>
        </span>
      </div>
      {tooLong && <Alert type="warning">Choose at most one year ({MAX_DAYS} days) – {span} days are chosen.</Alert>}
      {from > to && <Alert type="warning">“From” must be on or before “To”.</Alert>}
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Spinner />}
      {data && !data.malls.length && <Empty title="No projects">No projects match this filter.</Empty>}
      {data && data.malls.length > 0 && (
        <div className={`card print-sheet cx-card ${loading ? 'is-stale' : ''}`}>
          <div className="print-only print-title">{meta.title} — {scopeLabel} — {fmtDate(data.page_from)}{data.page_from !== data.page_to ? ` to ${fmtDate(data.page_to)}` : ''}</div>
          {pages > 1 && <Pager page={page} pages={pages} from={from} size={meta.page} to={to} setPage={(n) => setParam({ page: n > 1 ? String(n) : '' })} />}
          {kind === 'footfall' ? <FootfallAll data={data} /> : <GridAll data={data} kind={kind} />}
          {pages > 1 && <Pager page={page} pages={pages} from={from} size={meta.page} to={to} setPage={(n) => { setParam({ page: n > 1 ? String(n) : '' }); window.scrollTo({ top: 0 }) }} bottom />}
        </div>
      )}
    </>
  )
}

function Pager({ page, pages, from, to, size, setPage, bottom }) {
  const range = (n) => {
    const a = addDaysISO(from, (n - 1) * size)
    const b = [addDaysISO(a, size - 1), to].sort()[0]
    return a === b ? short(a) : `${short(a)} – ${short(b)}`
  }
  return (
    <div className={`cx-pager no-print ${bottom ? 'is-bottom' : ''}`}>
      <button className="icon-btn" onClick={() => setPage(1)} disabled={page === 1} aria-label="First page"><ChevronsLeft size={16} /></button>
      <button className="btn btn-sm" onClick={() => setPage(page - 1)} disabled={page === 1}><ChevronLeft size={15} /> Earlier</button>
      <select value={page} onChange={(e) => setPage(Number(e.target.value))} aria-label="Page">
        {Array.from({ length: pages }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{range(n)} ({n} of {pages})</option>)}
      </select>
      <button className="btn btn-sm" onClick={() => setPage(page + 1)} disabled={page === pages}>Later <ChevronRight size={15} /></button>
      <button className="icon-btn" onClick={() => setPage(pages)} disabled={page === pages} aria-label="Last page"><ChevronsRight size={16} /></button>
      <span className="muted cx-pager-note">The screen shows {size === 7 ? 'a week' : 'a month'} at a time · the Excel download has the whole range</span>
    </div>
  )
}

// --------------------------------------------------------------------------- footfall & parking
function FootfallAll({ data }) {
  const malls = data.malls
  const fmt = (v, d) => (v === null || v === undefined ? '' : fmtNum(v, d || 0))
  return (
    <div className="table-scroll cx-scroll">
      <table className="table sheet-table register cx-table">
        <thead>
          <tr>
            <th rowSpan={2} className="cx-date-h">Date</th>
            <th rowSpan={2}>Unit</th>
            <th colSpan={2} className="th-group">Foot fall</th>
            <th colSpan={3} className="th-group">2 Wheeler</th>
            <th colSpan={3} className="th-group">4 Wheeler</th>
            <th colSpan={3} className="th-group">Total</th>
            <th colSpan={5} className="th-group">Data ratio with</th>
            <th rowSpan={2}>Analysis note of anomaly</th>
          </tr>
          <tr>{FF_COLS.map(([k, l]) => <th key={k} className="num">{l}</th>)}</tr>
        </thead>
        <tbody>
          {data.days.map((day) => malls.map((m, i) => {
            const r = day.rows[m.id]
            return (
              <tr key={`${day.date}-${m.id}`} className={`${i === 0 ? 'cx-first' : ''} ${r ? '' : 'cx-missing'}`}>
                {i === 0 && <th rowSpan={malls.length} className="cx-date" scope="rowgroup">{dmy(day.date)}<span>{fmtDate(day.date, { weekday: 'short' })}</span></th>}
                <td className="cx-unit">{m.code}</td>
                {FF_COLS.map(([k, , d]) => <td key={k} className="num">{r ? fmt(r[k], d) : ''}</td>)}
                <td className="note-cell">{r ? r.note : <em className="cx-nr">Not reported</em>}</td>
              </tr>
            )
          }))}
        </tbody>
        {data.days_in_range > 1 && (
          <tfoot>
            {malls.map((m, i) => {
              const t = data.totals[m.id]
              return (
                <tr key={m.id}>
                  {i === 0 && <th rowSpan={malls.length} className="cx-date">Period total<span>{short(data.from)} – {short(data.to)}</span></th>}
                  <td className="cx-unit">{m.code}</td>
                  {FF_COLS.map(([k, , d]) => <td key={k} className="num">{t ? fmt(t[k], d) : ''}</td>)}
                  <td className="note-cell muted">{data.reported_days[m.id]} of {data.days_in_range} days reported</td>
                </tr>
              )
            })}
          </tfoot>
        )}
      </table>
    </div>
  )
}

// --------------------------------------------------------------------------- equipment / manpower: one block per date
function GridAll({ data, kind }) {
  const equipment = kind === 'equipment'
  const subs = SUBS[kind]
  const per = subs.length
  const byId = useMemo(() => Object.fromEntries(data.malls.map((m) => [m.id, m])), [data])
  const order = data.groups.flatMap((g) => g.mall_ids)
  const segStart = new Set(data.groups.map((g) => g.mall_ids[0]))
  const configured = useMemo(() => Object.fromEntries(Object.entries(data.configured).map(([k, v]) => [k, new Set(v)])), [data])
  // category spans
  const cats = useMemo(() => {
    const out = []
    data.items.forEach((it) => {
      const last = out[out.length - 1]
      if (last && last.name === it.category) last.count += 1
      else out.push({ name: it.category, count: 1, first: it.id })
    })
    return out
  }, [data])
  const catOf = useMemo(() => Object.fromEntries(cats.map((c) => [c.first, c])), [cats])
  const itemName = useMemo(() => Object.fromEntries(data.items.map((i) => [i.id, i.name])), [data])
  const rowsPerDay = data.items.length + 1

  const cell = (day, mid, it) => {
    const reported = day.reported.includes(mid)
    const cls = segStart.has(mid) ? 'cx-seg' : ''
    if (!reported) return subs.map((s, i) => <td key={s} className={`num cx-off ${i === 0 ? cls : ''}`} />)
    const v = day.cells[mid]?.[it.id]
    if (!v) {
      const na = configured[mid]?.has(it.id) ? '' : (equipment ? 'NA' : '–')
      return subs.map((s, i) => <td key={s} className={`num cx-na ${i === 0 ? cls : ''}`}>{i === 0 ? na : ''}</td>)
    }
    if (equipment) {
      const us = v[2] > 0
      return [
        <td key="t" className={`num ${cls}`}>{v[0]}</td>,
        <td key="s" className="num">{v[1]}</td>,
        <td key="u" className={`num ${us ? 'cx-us' : ''}`}>{us ? v[2] : ''}</td>,
        <td key="f" className={`num ${us ? 'cx-us' : ''}`}>{us && v[3] ? dmy(v[3]) : ''}</td>,
      ]
    }
    return v.slice(0, 7).map((x, i) => <td key={i} className={`num ${i === 0 ? cls : ''} ${i === 4 && x ? 'cx-abs' : ''} ${i === 5 ? 'mp-plan' : ''}`}>{x}</td>)
  }

  // equipment: unserviceable remarks below the sheet (manpower has no notes section)
  const notes = equipment ? data.days.flatMap((d) => (d.unserviceable || []).map((n) => ({ ...n, date: d.date }))) : []

  return (
    <>
      <div className="table-scroll cx-scroll">
        <table className="table sheet-table cx-table cx-grid">
          <thead>
            <tr>
              <th rowSpan={3} className="cx-date-h cx-stick0">Date</th>
              <th rowSpan={2} colSpan={2} className="cx-stick1 cx-unit-h">Unit</th>
              {data.groups.map((g) => <th key={g.segment} colSpan={g.mall_ids.length * per} className="th-group cx-seg cx-seghead">{g.segment}</th>)}
            </tr>
            <tr>{order.map((mid) => <th key={mid} colSpan={per} className="cx-seg cx-code">{byId[mid].code}</th>)}</tr>
            <tr>
              <th className="cx-stick1">Service</th>
              <th className="cx-stick2">{equipment ? 'Equipment' : 'Post'}</th>
              {order.map((mid) => subs.map((s, i) => <th key={`${mid}-${s}`} className={`num cx-sub ${i === 0 ? 'cx-seg' : ''}`}>{s}</th>))}
            </tr>
          </thead>
          {data.days.map((day) => (
            <tbody key={day.date} className="cx-block">
              {data.items.map((it, idx) => (
                <tr key={it.id}>
                  {idx === 0 && (
                    <th rowSpan={rowsPerDay} className="cx-date cx-vdate cx-stick0" scope="rowgroup">
                      <span>{dmy(day.date)}</span><small>{fmtDate(day.date, { weekday: 'short' })}</small>
                    </th>
                  )}
                  {catOf[it.id] && <th rowSpan={catOf[it.id].count} className="cat-cell cx-stick1">{catOf[it.id].name}</th>}
                  <td className="cx-item cx-stick2">{it.name}</td>
                  {order.map((mid) => <Fragment key={mid}>{cell(day, mid, it)}</Fragment>)}
                </tr>
              ))}
              <tr className="cx-total">
                {!data.items.length && <th className="cx-date cx-vdate cx-stick0"><span>{dmy(day.date)}</span></th>}
                <th colSpan={2} className="cx-stick1">Total</th>
                {order.map((mid) => {
                  const t = day.totals[mid]
                  if (!t) return <td key={mid} colSpan={per} className="cx-seg cx-nr-cell"><em className="cx-nr">Not reported</em></td>
                  const vals = equipment ? [t[0], t[1], t[2] || '', ''] : t.slice(0, 7)
                  return vals.map((x, i) => <td key={`${mid}-${i}`} className={`num ${i === 0 ? 'cx-seg' : ''}`}>{x}</td>)
                })}
              </tr>
            </tbody>
          ))}
        </table>
      </div>
      {equipment && (
        <div className="cx-notes">
          <h3>Unserviceable equipment – remarks</h3>
          {notes.length ? (
            <table className="table cx-notes-table">
              <thead>
                <tr>
                  <th>Date</th><th>Unit</th>
                  <th>Equipment</th><th className="num">U/S</th><th>U/S from</th><th>Target date</th><th>Reason / remarks</th>
                </tr>
              </thead>
              <tbody>
                {notes.map((n, i) => (
                  <tr key={i}>
                    <td>{short(n.date)}</td><td><strong>{byId[n.mall_id]?.code}</strong></td>
                    <td>{itemName[n.item_id]}</td><td className="num cx-us">{n.us}</td><td>{n.us_from ? fmtDate(n.us_from) : ''}</td><td>{n.target ? fmtDate(n.target) : ''}</td><td className="note-cell">{n.remarks}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <p className="muted">All equipment serviceable.</p>}
        </div>
      )}
    </>
  )
}
