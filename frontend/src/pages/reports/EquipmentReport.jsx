import { Fragment, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Building2, CalendarClock, ChevronLeft, ChevronRight, CircleCheck, Download, Pencil, Printer } from 'lucide-react'
import { COLORS, ChartCard } from '../../components/Charts'
import { Empty, ErrorBox, Kpi, Meter, Spinner, UnitsInfo } from '../../components/ui'
import { useApp } from '../../lib/context'
import {
  addDaysISO, downloadCSV, fmtDate, fmtDateTime, fmtDay, fmtNum, fmtPct, fromISO, groupByCategory, todayISO,
} from '../../lib/format'
import { useFetch } from '../../lib/useFetch'
import ReportPage from './AllProjects'

const toneFor = (pct) => (pct == null ? '' : pct >= 98 ? 'good' : pct >= 90 ? 'warning' : 'critical')
const slug = (s) => (s || 'projects').replace(/[^A-Za-z0-9]+/g, '_')

/** Project-wise availability per column (history days / period steps) - shown when several projects are chosen. */
function ByProject({ title, sub, columns, rows, onPick }) {
  return (
    <section className="card print-sheet">
      <div className="card-head"><div><h3>{title}</h3>{sub && <div className="card-sub">{sub}</div>}</div></div>
      <div className="table-scroll">
        <table className="table heatmap by-project">
          <thead>
            <tr><th>Project</th>{columns.map((c, i) => <th key={i} className="hm-day">{c}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <th className="nowrap"><button type="button" className="proj-link" onClick={() => onPick(r.id)} title={`Show only ${r.name}`}>{r.code}</button></th>
                {r.cells.map((c, i) => (
                  <td key={i} className="hm-td" title={c ? `${fmtPct(c.availability_pct)} available · ${c.unserviceable} U/S` : 'No report'}>
                    <span className={`hm-cell hm-pct ${c ? `tone-${toneFor(c.availability_pct)}` : 'hm-none'}`}>{c ? Math.round(c.availability_pct ?? 0) : ''}</span>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function StatusOnDate({ selection, scopeLabel, sp, setParam }) {
  const { can, setMallId } = useApp()
  const nav = useNavigate()
  const date = sp.get('date') || addDaysISO(todayISO(), -1) // the DSR is filled for the previous day
  const setDate = (d) => setParam({ date: d })
  // ?only= from the dashboard's KPI cards: down (unserviceable), overdue (target date passed), notarget (down, no target date)
  const only = ['down', 'overdue', 'notarget'].includes(sp.get('only')) ? sp.get('only') : ''
  const [onlyDown, setOnlyDown] = useState(only === 'down')
  const { data, error, loading, reload } = useFetch('/reports/equipment-status', { mall_ids: selection.param, date })
  const single = data?.single
  const shown = useMemo(() => (data ? data.rows.filter((r) => (!onlyDown || r.unserviceable > 0)
    && (only !== 'overdue' || r.overdue) && (only !== 'notarget' || (r.unserviceable > 0 && !r.target_date))) : []), [data, onlyDown, only])
  const groups = useMemo(() => groupByCategory(shown), [shown])

  const exportCsv = () => {
    const head = ['Service', 'Equipment', "Total No's", 'S', 'U/S', 'Availability %', 'U/S from', 'Days down', 'Reason / Remarks', 'Target date', 'Overdue']
    const rows = data.rows.map((r) => [r.category, r.item, r.total_nos, r.serviceable, r.unserviceable,
      r.total_nos ? Math.round((r.serviceable / r.total_nos) * 1000) / 10 : '', r.us_from, r.days_down, r.remarks, r.target_date, r.overdue ? 'Yes' : ''])
    if (!single) {
      rows.push([], ['Project', 'Reported', "Total No's", 'S', 'U/S', 'Availability %', 'Types down', 'Overdue targets'])
      data.by_mall.forEach((m) => rows.push([m.code, m.exists ? 'Yes' : 'No', m.total, m.serviceable, m.unserviceable, m.availability_pct ?? '', m.items_down, m.overdue]))
    }
    downloadCSV(`equipment_status_${slug(single ? data.mall.code : scopeLabel)}_${date}.csv`, head, rows)
  }
  const fill = () => {
    if (single) setMallId(data.mall.id)
    nav(`/entry/equipment?date=${date}`)
  }

  const stepper = (
    <div className="filter-bar">
      <div className="date-stepper">
        <button className="icon-btn" onClick={() => setDate(addDaysISO(date, -1))} aria-label="Previous day">‹</button>
        <input type="date" value={date} max={todayISO()} onChange={(e) => e.target.value && setDate(e.target.value)} aria-label="Date" />
        <button className="icon-btn" onClick={() => setDate(addDaysISO(date, 1))} disabled={date >= todayISO()} aria-label="Next day">›</button>
      </div>
      {date !== todayISO() && <button className="btn btn-sm" onClick={() => setDate(todayISO())}>Today</button>}
      {data && !single && data.exists && (
        <span className={`muted ${data.missing.length ? 'text-warning' : ''}`}>
          {data.reported} of {data.by_mall.length} projects reported{data.missing.length ? ` · not reported: ${data.missing.join(', ')}` : ''}
        </span>
      )}
    </div>
  )

  if (error) return <>{stepper}<ErrorBox error={error} onRetry={reload} /></>
  if (!data) return <>{stepper}<Spinner /></>
  if (!data.exists) {
    return (
      <>
        {stepper}
        <div className="card">
          <Empty icon={CalendarClock} title={`No equipment report for ${fmtDate(date)}${single ? '' : ` from ${scopeLabel.toLowerCase()}`}`}>
            <div className="empty-actions">
              {data.last_report_date && <button className="btn btn-primary" onClick={() => setDate(data.last_report_date)}>View last report ({fmtDate(data.last_report_date)})</button>}
              {single && can('equipment', 'edit') && <button className="btn" onClick={fill}><Pencil size={15} /> Fill this date</button>}
            </div>
          </Empty>
        </div>
      </>
    )
  }
  const t = data.totals
  return (
    <div className={loading ? 'is-loading' : ''}>
      {stepper}
      <div className="kpi-row">
        <Kpi label="Availability" value={fmtPct(t.availability_pct)} />
        <Kpi label="Total units" value={fmtNum(t.total)} />
        <Kpi label="Serviceable units" value={fmtNum(t.serviceable)} status="good" />
        <Kpi label="Unserviceable units" value={fmtNum(t.unserviceable)} status={t.unserviceable ? 'critical' : 'good'} />
        <Kpi label="Equipment types" value={fmtNum(t.items)} />
        <Kpi label="Types affected" value={fmtNum(t.items_down)} status={t.items_down ? 'warning' : null} />
        <Kpi label="Overdue targets" value={fmtNum(t.overdue)} status={t.overdue ? 'critical' : 'good'} hint="Target date has passed" />
      </div>

      {!single && (
        <section className="card print-sheet">
          <div className="card-head">
            <div>
              <h3><Building2 size={16} aria-hidden /> Project-wise status · {fmtDate(date)}</h3>
              <div className="card-sub">Click a project to see only that project</div>
            </div>
          </div>
          <div className="table-scroll">
            <table className="table table-compact proj-status">
              <thead><tr><th>Project</th><th>Segment</th><th className="num">Total No's</th><th className="num">S</th><th className="num">U/S</th><th>Availability</th><th className="num">Types down</th><th className="num">Overdue</th></tr></thead>
              <tbody>
                {data.by_mall.map((m) => (
                  <tr key={m.id} className={m.exists ? (m.unserviceable ? 'row-us' : '') : 'row-missing'}>
                    <td><button type="button" className="proj-link strong" onClick={() => selection.setIds([m.id])}>{m.code}</button> <span className="muted">{m.name}</span></td>
                    <td className="muted">{m.segment}</td>
                    {m.exists ? (
                      <>
                        <td className="num">{fmtNum(m.total)}</td><td className="num">{fmtNum(m.serviceable)}</td>
                        <td className={`num ${m.unserviceable ? 'text-critical strong' : 'muted'}`}>{m.unserviceable}</td>
                        <td className="avail-cell"><Meter value={m.availability_pct} tone={toneFor(m.availability_pct)} /><span>{fmtPct(m.availability_pct)}</span></td>
                        <td className="num">{m.items_down}</td>
                        <td className={`num ${m.overdue ? 'text-critical strong' : 'muted'}`}>{m.overdue}</td>
                      </>
                    ) : <td colSpan={6} className="muted"><em>No report on this date</em></td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <div className="cat-cards">
        {data.categories.map((c) => (
          <div key={c.category} className="cat-card">
            <div className="cat-card-top"><span>{c.category}</span><strong className={`text-${toneFor(c.availability_pct)}`}>{fmtPct(c.availability_pct)}</strong></div>
            <Meter value={c.availability_pct} tone={toneFor(c.availability_pct)} />
            <div className="cat-card-foot">
              <span>{c.serviceable} S</span>
              <span className={c.unserviceable ? 'text-critical' : ''}>{c.unserviceable} U/S</span>
              <span className="muted">{c.items} types · {c.total} units</span>
            </div>
          </div>
        ))}
      </div>

      <section className="card print-sheet">
        <div className="card-head">
          <div>
            <h3>DSR – Equipment Status · {fmtDate(date)}{single ? '' : ` · ${scopeLabel} combined`}</h3>
            <div className="card-sub">{single
              ? <>Updated by {data.audit.updated_by} · {fmtDateTime(data.audit.updated_at)}</>
              : 'Units added up over the chosen projects · the reason column names the project'}</div>
          </div>
          <div className="toolbar-right no-print">
            {(only === 'overdue' || only === 'notarget') && (
              <button type="button" className="btn btn-sm" onClick={() => setParam({ only: '' })} title="Show every equipment again">
                {only === 'overdue' ? 'Only overdue target dates' : 'Only down with no target date'} ✕
              </button>
            )}
            <label className="check"><input type="checkbox" checked={onlyDown} onChange={(e) => setOnlyDown(e.target.checked)} /> Only unserviceable</label>
            <button className="btn btn-sm" onClick={exportCsv}><Download size={15} /> CSV</button>
            <button className="btn btn-sm" onClick={() => window.print()}><Printer size={15} /> Print</button>
          </div>
        </div>
        <div className="print-only print-title">UNIT: {scopeLabel} — DSR Equipment Status — {fmtDate(date)}</div>
        <div className="table-scroll">
          <table className="table sheet-table eq-report">
            <thead>
              <tr>
                <th colSpan={2} className="th-group">Inventory</th>
                <th rowSpan={2} className="num">Total No's</th>
                <th colSpan={4} className="th-group">Status</th>
                <th rowSpan={2}>Reason / Remarks</th>
                <th rowSpan={2}>Target date</th>
              </tr>
              <tr>
                <th>Service</th><th>Equipment</th>
                <th className="num">S</th><th className="num">U/S</th><th>Availability</th><th>U/S from</th>
              </tr>
            </thead>
            <tbody>
              {groups.map((g) => g.rows.map((r, i) => {
                const pct = r.total_nos ? (r.serviceable / r.total_nos) * 100 : null
                return (
                  <tr key={r.item_id} className={r.unserviceable ? 'row-us' : ''}>
                    {i === 0 && <th rowSpan={g.rows.length} className="cat-cell">{g.category}</th>}
                    <td>{r.item}<UnitsInfo item={r.item} units={r.units} /></td>
                    <td className="num strong">{r.total_nos}</td>
                    <td className="num">{r.serviceable}</td>
                    <td className={`num ${r.unserviceable ? 'text-critical strong' : 'muted'}`}>{r.unserviceable}</td>
                    <td className="avail-cell">{r.unserviceable ? <><Meter value={pct} tone={toneFor(pct)} /><span>{Math.round(pct)}%</span></> : <span className="muted">{pct == null ? '—' : '100%'}</span>}</td>
                    <td className="nowrap">{r.us_from ? <>{fmtDate(r.us_from)}{r.days_down != null && <span className="muted small"> · {r.days_down}d</span>}</> : <span className="muted">—</span>}</td>
                    <td className="note-cell">{single ? (r.remarks || <span className="muted">—</span>) : r.down.length ? (
                      <ul className="down-list">{r.down.map((d) => (
                        <li key={d.mall}><strong>{d.mall}</strong> {d.unserviceable} U/S{d.us_from ? ` since ${fmtDate(d.us_from)}` : ''}{d.remarks ? ` – ${d.remarks}` : ''}{d.target_date ? ` · target ${fmtDate(d.target_date)}` : ''}{d.overdue ? ' (overdue)' : ''}</li>
                      ))}</ul>
                    ) : <span className="muted">—</span>}</td>
                    <td className="nowrap">
                      {r.target_date ? fmtDate(r.target_date) : <span className="muted">—</span>}
                      {r.overdue && <span className="pill pill-critical">Overdue</span>}
                    </td>
                  </tr>
                )
              }))}
              {!groups.length && <tr><td colSpan={9} className="center muted">All equipment serviceable on this date.</td></tr>}
            </tbody>
            <tfoot>
              <tr>
                <th colSpan={2}>Total</th>
                <td className="num">{t.total}</td><td className="num">{t.serviceable}</td><td className="num">{t.unserviceable}</td>
                <td>{fmtPct(t.availability_pct)}</td><td colSpan={3}></td>
              </tr>
            </tfoot>
          </table>
        </div>
        {data.notes && <div className="muted small">Notes: {data.notes}</div>}
      </section>
    </div>
  )
}

const RANGES = [[7, '7 days'], [14, '14 days'], [30, '30 days'], [91, '3 months'], [365, '1 year']]

function HistoryView({ selection, scopeLabel, sp, setParam }) {
  const to = [sp.get('date') || todayISO(), todayISO()].sort()[0]
  const setTo = (d) => setParam({ date: d })
  const days = RANGES.some(([n]) => n === Number(sp.get('days'))) ? Number(sp.get('days')) : 14
  const setDays = (n) => setParam({ days: n === 14 ? '' : String(n) })
  const [onlyDown, setOnlyDown] = useState(true)
  const from = addDaysISO(to, -(days - 1))
  const { data, error, loading, reload } = useFetch('/reports/equipment-history', { mall_ids: selection.param, from, to })
  const rows = useMemo(() => (data ? data.rows.filter((r) => !onlyDown || r.us_days > 0) : []), [data, onlyDown])
  const groups = useMemo(() => groupByCategory(rows), [rows])
  const labels = useMemo(() => (data ? data.days.map(fmtDay) : []), [data])
  const availability = useMemo(() => (data ? [{ label: 'Availability %', data: data.day_summary.map((s) => s?.availability_pct ?? null) }] : []), [data])
  // Zoom the axis to the data (availability usually sits in the high 90s).
  const availMin = useMemo(() => {
    const vals = availability[0]?.data.filter((v) => v != null) || []
    return vals.length ? Math.max(0, Math.floor((Math.min(...vals) - 2) / 5) * 5) : 0
  }, [availability])
  const usUnits = useMemo(() => (data ? [{ label: 'U/S units', data: data.day_summary.map((s) => s?.unserviceable ?? null), color: COLORS.critical }] : []), [data])

  const exportCsv = () => downloadCSV(`equipment_history_${slug(data.single ? data.mall.code : scopeLabel)}_${from}_${to}.csv`,
    ['Service', 'Equipment', "Total No's", ...data.days, 'Days U/S'],
    data.rows.map((r) => [r.category, r.item, r.total_nos, ...r.cells.map((c) => (c == null ? '' : c)), r.us_days]))

  return (
    <>
      <div className="filter-bar">
        <div className="seg seg-lg" role="group" aria-label="Range">
          {RANGES.map(([n, l]) => <button key={n} className={days === n ? 'active' : ''} onClick={() => setDays(n)}>{l}</button>)}
        </div>
        <label className="filter">Ending <input type="date" value={to} max={todayISO()} onChange={(e) => e.target.value && setTo(e.target.value)} /></label>
        <label className="check"><input type="checkbox" checked={onlyDown} onChange={(e) => setOnlyDown(e.target.checked)} /> Only equipment that was unserviceable</label>
        <span className="toolbar-right">
          <button className="btn btn-sm" onClick={exportCsv} disabled={!data}><Download size={15} /> CSV</button>
          <button className="btn btn-sm" onClick={() => window.print()}><Printer size={15} /> Print</button>
        </span>
      </div>
      <ErrorBox error={error} onRetry={reload} />
      {!data && loading && <Spinner />}
      {data && (
        <div className={loading ? 'is-loading' : ''}>
          <div className="chart-grid">
            <ChartCard title="Availability by day" subtitle="Serviceable ÷ total units" type="line" labels={labels} datasets={availability} valueFormat={(v) => `${v}%`} yMin={availMin} yMax={100} height={220} />
            <ChartCard title="Unserviceable units by day" type="bar" labels={labels} datasets={usUnits} valueFormat={(v) => fmtNum(v)} height={220} emptyText="No unserviceable equipment in this period" />
          </div>
          {!data.single && (
            <ByProject title={`Availability by project · ${fmtDate(from)} – ${fmtDate(to)}`} sub="Each cell is that project's availability % on the day · blank = no report"
              columns={data.days.map((d) => { const dt = fromISO(d); return <><span>{dt.toLocaleDateString('en-IN', { weekday: 'narrow' })}</span>{dt.getDate()}</> })}
              rows={data.by_mall} onPick={(id) => selection.setIds([id])} />
          )}
          <section className="card print-sheet history-card">
            <div className="card-head">
              <div>
                <h3>Unserviceable units · {fmtDate(from)} – {fmtDate(to)}</h3>
                <div className="card-sub">{data.reported_days} of {data.days.length} days reported · numbers show U/S units on that day{data.single ? '' : ', added up over the chosen projects'}</div>
              </div>
              <div className="heat-legend">
                <span><i className="hm-cell hm-ok" /> Serviceable</span>
                <span><i className="hm-cell hm-us" /> Unserviceable</span>
                <span><i className="hm-cell hm-none" /> No report</span>
              </div>
            </div>
            <div className="print-only print-title">UNIT: {scopeLabel} — Equipment status history — {fmtDate(from)} to {fmtDate(to)}</div>
            {!rows.length ? <Empty icon={CircleCheck} title={onlyDown ? 'No equipment was unserviceable in this period' : 'No equipment reports in this period'} /> : (
              <div className="table-scroll">
                <table className="table heatmap">
                  <thead>
                    <tr>
                      <th>Service</th><th>Equipment</th><th className="num">Total</th>
                      {data.days.map((d) => {
                        const dt = fromISO(d)
                        return <th key={d} className={`hm-day ${dt.getDay() % 6 === 0 ? 'is-weekend' : ''}`}><span>{dt.toLocaleDateString('en-IN', { weekday: 'narrow' })}</span>{dt.getDate()}</th>
                      })}
                      <th className="num">Days U/S</th>
                    </tr>
                  </thead>
                  <tbody>
                    {groups.map((g) => g.rows.map((r, i) => (
                      <tr key={r.item_id}>
                        {i === 0 && <th rowSpan={g.rows.length} className="cat-cell">{g.category}</th>}
                        <td className="nowrap">{r.item}<UnitsInfo item={r.item} units={r.units} /></td>
                        <td className="num muted">{r.total_nos}</td>
                        {r.cells.map((c, ci) => (
                          <td key={ci} className="hm-td" title={`${data.days[ci]}: ${c == null ? 'no report' : c ? `${c} U/S` : 'serviceable'}`}>
                            <span className={`hm-cell ${c == null ? 'hm-none' : c ? 'hm-us' : 'hm-ok'}`}
                              style={c ? { opacity: 0.45 + 0.55 * Math.min(1, c / Math.max(1, r.total_nos)) } : undefined}>{c || ''}</span>
                          </td>
                        ))}
                        <td className={`num strong ${r.us_days ? 'text-critical' : 'muted'}`}>{r.us_days}</td>
                      </tr>
                    )))}
                  </tbody>
                  <tfoot>
                    <tr>
                      <th colSpan={3}>Availability</th>
                      {data.day_summary.map((s, i) => <td key={i} className="hm-foot">{s ? Math.round(s.availability_pct ?? 0) : '–'}</td>)}
                      <td />
                    </tr>
                  </tfoot>
                </table>
              </div>
            )}
          </section>
        </div>
      )}
    </>
  )
}

const PERIODS = [['weekly', 'Weekly'], ['monthly', 'Monthly'], ['quarterly', 'Quarterly'], ['half_yearly', 'Half-yearly'], ['yearly', 'Yearly']]
const STEP_WORD = { day: 'date', week: 'week', month: 'month' }

/** Date-wise equipment status: one Total / S / U/S block per date (week, month) or per
 *  week / month snapshot (quarter, half-year, year). Values are shown as entered - never summed. */
function PeriodView({ selection, scopeLabel, sp, setParam }) {
  const period = PERIODS.some(([k]) => k === sp.get('period')) ? sp.get('period') : 'monthly'
  const setPeriod = (k) => setParam({ period: k === 'monthly' ? '' : k })
  const anchor = [sp.get('date') || todayISO(), todayISO()].sort()[0]
  const setAnchor = (d) => setParam({ date: d })
  const [onlyDown, setOnlyDown] = useState(false)
  const { data, error, loading, reload } = useFetch('/reports/equipment-period', { mall_ids: selection.param, period, date: anchor })
  const rows = useMemo(() => (data ? data.rows.filter((r) => !onlyDown || r.ever_down) : []), [data, onlyDown])
  const groups = useMemo(() => groupByCategory(rows), [rows])
  const labels = useMemo(() => (data ? data.columns.map((c) => (data.step === 'day' ? `${c.weekday?.[0] || ''} ${c.label}` : c.label)) : []), [data])
  const availability = useMemo(() => (data ? [{ label: 'Availability %', data: data.columns.map((c) => c.availability_pct) }] : []), [data])
  const availMin = useMemo(() => {
    const vals = availability[0]?.data.filter((v) => v != null) || []
    return vals.length ? Math.max(0, Math.floor((Math.min(...vals) - 2) / 5) * 5) : 0
  }, [availability])
  const usUnits = useMemo(() => (data ? [{ label: 'U/S units', data: data.columns.map((c) => c.unserviceable), color: COLORS.critical }] : []), [data])
  const word = data ? STEP_WORD[data.step] : 'date'
  const snap = data && data.step !== 'day'

  /** ▲ / ▼ when U/S changed against the previous reported column for the same equipment. */
  const delta = (cells, i) => {
    if (!cells[i]) return null
    for (let j = i - 1; j >= 0; j--) {
      if (cells[j]) return cells[i].u > cells[j].u ? 'up' : cells[i].u < cells[j].u ? 'down' : null
    }
    return null
  }
  const tip = (c, col) => {
    if (!c) return col.future ? 'Not yet' : 'No report'
    const head = `${col.date ? fmtDate(col.date) : col.label}: ${c.s} of ${c.t} serviceable`
    if (!c.u) return head
    return [head, `${c.u} U/S${c.f ? ` since ${fmtDate(c.f)}` : ''}`, c.r && `Reason: ${c.r}`, c.tg && `Target: ${fmtDate(c.tg)}${c.o ? ' (overdue)' : ''}`].filter(Boolean).join('\n')
  }

  const exportCsv = () => {
    const head = ['Service', 'Equipment', ...data.columns.flatMap((c) => {
      const l = c.date || c.label
      return [`${l} Total`, `${l} S`, `${l} U/S`, `${l} Reason`]
    })]
    downloadCSV(`equipment_${period}_${slug(data.single ? data.mall.code : scopeLabel)}_${data.from}_${data.to}.csv`, head,
      data.rows.map((r) => [r.category, r.item, ...r.cells.flatMap((c) => (c ? [c.t, c.s, c.u, c.r] : ['', '', '', '']))]))
  }

  const s = data?.summary
  return (
    <>
      <div className="filter-bar">
        <div className="seg seg-lg" role="group" aria-label="Period">
          {PERIODS.map(([k, l]) => <button key={k} className={period === k ? 'active' : ''} onClick={() => setPeriod(k)}>{l}</button>)}
        </div>
        <div className="month-nav">
          <button className="icon-btn" onClick={() => data && setAnchor(data.prev)} aria-label="Previous period"><ChevronLeft size={18} /></button>
          <span className="month-title period-title">{data?.label || '…'}</span>
          <button className="icon-btn" onClick={() => data && setAnchor(data.next)} disabled={!data?.has_next} aria-label="Next period"><ChevronRight size={18} /></button>
        </div>
        <label className="check"><input type="checkbox" checked={onlyDown} onChange={(e) => setOnlyDown(e.target.checked)} /> Only equipment that was unserviceable</label>
        <span className="toolbar-right">
          <button className="btn btn-sm" onClick={exportCsv} disabled={!data}><Download size={15} /> CSV</button>
          <button className="btn btn-sm" onClick={() => window.print()}><Printer size={15} /> Print</button>
        </span>
      </div>
      <ErrorBox error={error} onRetry={reload} />
      {!data && loading && <Spinner />}
      {data && (
        <div className={loading ? 'is-loading' : ''}>
          <div className="kpi-row">
            <Kpi label={snap ? `${word[0].toUpperCase()}${word.slice(1)}s with a report` : 'Dates reported'}
              value={`${s.columns_reported} / ${s.columns_elapsed}`}
              status={s.columns_reported < s.columns_elapsed ? 'warning' : null}
              hint={snap ? `Each ${word} shows its last daily report` : undefined} />
            {snap && <Kpi label="Daily reports" value={fmtNum(s.reports)} />}
            {!snap && data.is_current && <Kpi label="Dates still to come" value={s.columns - s.columns_elapsed} />}
            <Kpi label="Last report" value={s.end ? fmtDate(s.end.date) : '—'} />
            <Kpi label="Availability at period end" value={s.end ? fmtPct(s.end.availability_pct) : '—'} />
            <Kpi label={s.lowest ? `Lowest ${word} · ${fmtDate(s.lowest.date)}` : `Lowest ${word}`} value={s.lowest ? fmtPct(s.lowest.availability_pct) : '—'} />
            <Kpi label="Down at period end" value={s.end ? fmtNum(s.end.unserviceable) : '—'} status={s.end?.unserviceable ? 'critical' : null} />
            <Kpi label="Types down at end" value={s.end ? fmtNum(s.end.items_down) : '—'} status={s.end?.items_down ? 'warning' : null} />
            <Kpi label="Targets overdue at end" value={fmtNum(s.overdue_end)} status={s.overdue_end ? 'critical' : null} />
            <Kpi label="Changed status" value={fmtNum(s.changed)} hint="Equipment that went down or came back during the period" />
          </div>
          {!s.columns_reported ? (
            <div className="card"><Empty icon={CalendarClock} title="No equipment reports in this period" /></div>
          ) : (
            <>
              <section className="card print-sheet">
                <div className="card-head">
                  <div>
                    <h3>DSR – Equipment Status · {data.period_label} · {data.label}</h3>
                    <div className="card-sub">
                      {snap ? `One block per ${word}: the last report of that ${word}, as entered. ` : 'One block per date, as entered. '}
                      {data.single ? '' : 'Units are added up over the chosen projects. '}
                      ▲ more U/S than the previous {word} · ▼ fewer · hover a cell for the reason and target date
                    </div>
                  </div>
                </div>
                <div className="print-only print-title">UNIT: {scopeLabel} — Equipment status — {data.period_label} — {data.label}</div>
                {!rows.length ? <Empty icon={CircleCheck} title="No equipment was unserviceable in this period" /> : (
                  <div className="table-scroll ep-scroll">
                    <table className="table sheet-table ep-table">
                      <thead>
                        <tr>
                          <th rowSpan={2} className="ep-cat-h">Service</th>
                          <th rowSpan={2} className="ep-item-h">Equipment</th>
                          {data.columns.map((c, i) => (
                            <th key={i} colSpan={3} className={`th-group ep-col ${c.date ? '' : 'ep-nodata'} ${c.weekday === 'Sun' ? 'ep-sun' : ''}`}
                              title={c.date ? `Report of ${fmtDate(c.date)}` : c.future ? 'Not yet' : 'No report'}>
                              {data.step === 'day' ? <><span className="ep-wd">{c.weekday}</span> {c.label}</> : c.label}
                              {snap && c.date && <span className="ep-asof">as of {fmtDate(c.date, { day: 'numeric', month: 'short' })}</span>}
                            </th>
                          ))}
                        </tr>
                        <tr>
                          {data.columns.map((c, i) => (
                            <Fragment key={i}><th className="num ep-first">Tot</th><th className="num">S</th><th className="num">U/S</th></Fragment>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {groups.map((g) => g.rows.map((r, ri) => (
                          <tr key={r.item_id}>
                            {ri === 0 && <th rowSpan={g.rows.length} className="cat-cell ep-cat">{g.category}</th>}
                            <td className="nowrap strong ep-item">{r.item}<UnitsInfo item={r.item} units={r.units} /></td>
                            {r.cells.map((c, i) => {
                              const col = data.columns[i]
                              if (!c) return <td key={i} colSpan={3} className={`ep-first ep-empty ${col.future ? 'ep-future' : 'no-data'}`} title={tip(c, col)} />
                              const d = delta(r.cells, i)
                              return (
                                <Fragment key={i}>
                                  <td className="num ep-first" title={tip(c, col)}>{c.t}</td>
                                  <td className="num" title={tip(c, col)}>{c.s}</td>
                                  <td className={`num ep-us ${c.u ? 'is-down' : ''} ${c.o ? 'is-overdue' : ''}`} title={tip(c, col)}>
                                    {c.u}{d === 'up' && <span className="ep-up" aria-label="increased">▲</span>}{d === 'down' && <span className="ep-down" aria-label="decreased">▼</span>}
                                  </td>
                                </Fragment>
                              )
                            })}
                          </tr>
                        )))}
                      </tbody>
                      <tfoot>
                        <tr>
                          <th colSpan={2}>Availability</th>
                          {data.columns.map((c, i) => (
                            <td key={i} colSpan={3} className={`num ep-first strong ${c.date ? `text-${toneFor(c.availability_pct)}` : 'muted'}`}>
                              {c.date ? fmtPct(c.availability_pct) : '—'}
                            </td>
                          ))}
                        </tr>
                        <tr>
                          <th colSpan={2}>U/S units</th>
                          {data.columns.map((c, i) => (
                            <td key={i} colSpan={3} className={`num ep-first ${c.unserviceable ? 'text-critical strong' : 'muted'}`}>{c.date ? c.unserviceable : '—'}</td>
                          ))}
                        </tr>
                      </tfoot>
                    </table>
                  </div>
                )}
              </section>

              {!data.single && (
                <ByProject title={`Availability by project · ${data.label}`} sub={snap ? `Each project's last report of the ${word}` : 'Each project as reported on the date'}
                  columns={data.columns.map((c) => (data.step === 'day' ? <><span>{c.weekday?.[0]}</span>{c.label.slice(0, 2)}</> : c.label))}
                  rows={data.by_mall} onPick={(id) => selection.setIds([id])} />
              )}

              {data.down_at_end.length > 0 && (
                <section className="card print-sheet">
                  <h3>Unserviceable at period end · {fmtDate(s.end.date)}</h3>
                  <div className="table-scroll">
                    <table className="table table-compact">
                      <thead><tr>{!data.single && <th>Project</th>}<th>Service</th><th>Equipment</th><th className="num">U/S</th><th>U/S from</th><th>Reason / remarks</th><th>Target date</th></tr></thead>
                      <tbody>
                        {data.down_at_end.map((d) => (
                          <tr key={`${d.mall}-${d.item}`} className="row-us">
                            {!data.single && <td className="strong">{d.mall}</td>}
                            <td>{d.category}</td><td className="strong">{d.item}</td>
                            <td className="num text-critical strong">{d.unserviceable} / {d.total}</td>
                            <td className="nowrap">{d.us_from ? fmtDate(d.us_from) : '—'}</td>
                            <td>{d.remarks || <span className="muted">No reason given</span>}</td>
                            <td className={`nowrap ${d.overdue ? 'text-critical strong' : ''}`}>{d.target_date ? fmtDate(d.target_date) : '—'}{d.overdue ? ' (overdue)' : ''}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

              <div className="chart-grid">
                <ChartCard title={`Availability per ${word}`} subtitle={snap ? `Last report of each ${word}` : 'Each date as reported'} type="line" labels={labels}
                  datasets={availability} valueFormat={(v) => `${v}%`} yMin={availMin} yMax={100} height={220} />
                <ChartCard title={`Unserviceable units per ${word}`} subtitle={snap ? `Last report of each ${word}` : 'Each date as reported'} type="bar" labels={labels}
                  datasets={usUnits} valueFormat={(v) => fmtNum(v)} height={220} emptyText="No unserviceable equipment in this period" />
              </div>
              {data.categories_at_end.length > 0 && (
                <div className="cat-cards">
                  {data.categories_at_end.map((c) => (
                    <div key={c.category} className="cat-card">
                      <div className="cat-card-top"><span>{c.category}</span><strong className={`text-${toneFor(c.availability_pct)}`}>{fmtPct(c.availability_pct)}</strong></div>
                      <Meter value={c.availability_pct} tone={toneFor(c.availability_pct)} />
                      <div className="cat-card-foot">
                        <span>{c.serviceable} S</span>
                        <span className={c.unserviceable ? 'text-critical' : ''}>{c.unserviceable} U/S</span>
                        <span className="muted">at period end</span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </>
  )
}

/** Equipment status report: date-wise sheet (Sample DSR layout), status on date (KPIs), history and
 *  period report - all for the projects chosen in the filter (all, a segment, several or one). */
const VIEWS = { status: StatusOnDate, history: HistoryView, period: PeriodView }

export default function EquipmentReport() {
  return <ReportPage kind="equipment" views={VIEWS} />
}
