import { useEffect, useMemo, useState } from 'react'
import { Building2, Check, Crown, Footprints, Plus, Scale, UsersRound, Wrench } from 'lucide-react'
import AnalyticsTabs from '../components/AnalyticsTabs'
import { CATEGORICAL, ChartCard, usePalette } from '../components/Charts'
import { Empty, ErrorBox, PageHeader, Spinner } from '../components/ui'
import { useApp } from '../lib/context'
import {
  addDaysISO, downloadCSV, fmtCompact, fmtDate, fmtDay, fmtINR, fmtNum, fmtPct, startOfMonthISO, todayISO,
} from '../lib/format'
import { useFetch } from '../lib/useFetch'

const MAX = 8
const STORE = 'fm_compare_malls'
const PRESETS = [
  { key: '7', label: '7 days', range: (t) => [addDaysISO(t, -6), t] },
  { key: '30', label: '30 days', range: (t) => [addDaysISO(t, -29), t] },
  { key: '90', label: '90 days', range: (t) => [addDaysISO(t, -89), t] },
  { key: 'mtd', label: 'Month to date', range: (t) => [startOfMonthISO(t), t] },
]
const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const pctFmt = (v) => (v == null ? '—' : `${Number(v).toFixed(1)}%`)
const num1 = (v) => fmtNum(v, 1)
const num2 = (v) => fmtNum(v, 2)

/** Scorecard rows. `better`: 'high' | 'low' | null (no winner – descriptive metric). */
const SCORECARD = [
  { group: 'Footfall & parking', form: 'footfall', icon: Footprints, rows: [
    { label: 'Mall footfall', get: (m) => m.footfall?.kpis.total_footfall, fmt: fmtNum, better: 'high' },
    { label: 'Average footfall / day', get: (m) => m.footfall?.kpis.avg_daily_footfall, fmt: fmtNum, better: 'high' },
    { label: 'INOX footfall', get: (m) => m.footfall?.kpis.total_inox, fmt: fmtNum, better: 'high' },
    { label: 'INOX share of footfall', get: (m) => m.footfall?.kpis.inox_share_pct, fmt: pctFmt, better: null },
    { label: 'Parking collection', get: (m) => m.footfall?.kpis.total_collection, fmt: (v) => fmtINR(v), better: 'high' },
    { label: 'Average collection / day', get: (m) => m.footfall?.kpis.avg_daily_collection, fmt: (v) => fmtINR(v), better: 'high' },
    { label: 'Collection per 1,000 visitors', get: (m) => m.footfall?.kpis.collection_per_1000_ff, fmt: (v) => fmtINR(v, 0), better: 'high' },
    { label: 'Vehicles parked', get: (m) => m.footfall?.kpis.total_vehicles, fmt: fmtNum, better: 'high' },
    { label: 'Footfall per vehicle', get: (m) => m.footfall?.kpis.ff_per_vehicle, fmt: num2, better: null },
    { label: '2W : 4W ratio', get: (m) => m.footfall?.kpis.tw_to_fw, fmt: num2, better: null },
    { label: 'Free vehicles', get: (m) => m.footfall?.kpis.free_pct, fmt: pctFmt, better: 'low' },
  ] },
  { group: 'Outsourced manpower', form: 'manpower', icon: UsersRound, rows: [
    { label: 'Attendance', get: (m) => m.manpower?.kpis.attendance_pct, fmt: pctFmt, better: 'high' },
    { label: 'Planned MP / day', get: (m) => m.manpower?.kpis.avg_planned_per_day, fmt: fmtNum, better: null },
    { label: 'Present / day', get: (m) => m.manpower?.kpis.avg_present_per_day, fmt: fmtNum, better: null },
    { label: 'Shortfall (man-days)', get: (m) => m.manpower?.kpis.shortfall_man_days, fmt: fmtNum, better: 'low' },
    { label: 'Absent (man-days)', get: (m) => m.manpower?.kpis.absent, fmt: fmtNum, better: 'low' },
  ] },
  { group: 'Equipment status', form: 'equipment', icon: Wrench, rows: [
    { label: 'Equipment availability', get: (m) => m.equipment?.kpis.availability_pct, fmt: pctFmt, better: 'high' },
    { label: 'Total units', get: (m) => m.equipment?.kpis.total_units, fmt: fmtNum, better: null },
    { label: 'Unserviceable units', get: (m) => m.equipment?.kpis.unserviceable, fmt: fmtNum, better: 'low' },
    { label: 'Equipment types down', get: (m) => m.equipment?.kpis.items_down, fmt: fmtNum, better: 'low' },
    { label: 'Overdue repairs', get: (m) => m.equipment?.kpis.overdue, fmt: fmtNum, better: 'low' },
  ] },
  { group: 'Report submission', form: null, icon: Check, rows: [
    { label: 'Footfall reports', get: (m) => m.footfall?.kpis.compliance_pct, fmt: pctFmt, better: 'high', form: 'footfall' },
    { label: 'Manpower reports', get: (m) => m.manpower?.kpis.compliance_pct, fmt: pctFmt, better: 'high', form: 'manpower' },
    { label: 'Equipment reports', get: (m) => m.equipment?.kpis.compliance_pct, fmt: pctFmt, better: 'high', form: 'equipment' },
  ] },
]

const TRENDS = [
  { key: 'footfall', label: 'Footfall', form: 'footfall', get: (m) => m.footfall?.series.mall_ff, fmt: fmtNum },
  { key: 'inox', label: 'INOX', form: 'footfall', get: (m) => m.footfall?.series.inox_ff, fmt: fmtNum },
  { key: 'collection', label: 'Collection', form: 'footfall', get: (m) => m.footfall?.series.collection, fmt: (v) => fmtINR(v) },
  { key: 'vehicles', label: 'Vehicles', form: 'footfall', get: (m) => m.footfall?.series.vehicles, fmt: fmtNum },
  { key: 'attendance', label: 'Attendance %', form: 'manpower', get: (m) => m.manpower?.series.attendance_pct, fmt: pctFmt, pct: true },
  { key: 'present', label: 'Manpower present', form: 'manpower', get: (m) => m.manpower?.series.present, fmt: fmtNum },
  { key: 'availability', label: 'Equipment availability %', form: 'equipment', get: (m) => m.equipment?.series.availability_pct, fmt: pctFmt, pct: true },
  { key: 'us', label: 'U/S units', form: 'equipment', get: (m) => m.equipment?.series.unserviceable, fmt: fmtNum },
]

function winners(values, better) {
  if (!better) return new Set()
  const vals = values.filter((v) => v != null)
  if (vals.length < 2 || Math.min(...vals) === Math.max(...vals)) return new Set()
  const target = better === 'high' ? Math.max(...vals) : Math.min(...vals)
  return new Set(values.map((v, i) => (v === target ? i : -1)).filter((i) => i >= 0))
}

const Swatch = ({ color }) => <span className="swatch" style={{ background: color }} aria-hidden />

export default function Compare() {
  const { malls, can } = useApp()
  const [selected, setSelected] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(STORE) || '[]').filter((id) => malls.some((m) => m.id === id))
      if (saved.length >= 2) return saved.slice(0, MAX)
    } catch { /* ignore */ }
    return malls.slice(0, Math.min(3, malls.length)).map((m) => m.id)
  })
  // Colour follows the mall: a slot is kept while the mall stays selected.
  const [slots, setSlots] = useState(() => Object.fromEntries(selected.map((id, i) => [id, i])))
  const [preset, setPreset] = useState('30')
  const [custom, setCustom] = useState(() => PRESETS[1].range(todayISO()))
  const [trend, setTrend] = useState('footfall')
  const [indexed, setIndexed] = useState(false)
  const [from, to] = preset === 'custom' ? custom : PRESETS.find((p) => p.key === preset).range(todayISO())

  useEffect(() => { localStorage.setItem(STORE, JSON.stringify(selected)) }, [selected])

  const toggle = (id) => {
    if (selected.includes(id)) {
      setSelected((s) => s.filter((x) => x !== id))
      setSlots((s) => { const n = { ...s }; delete n[id]; return n })
    } else if (selected.length < MAX) {
      const used = new Set(Object.values(slots))
      const free = CATEGORICAL.findIndex((_, i) => !used.has(i))
      setSelected((s) => [...s, id])
      setSlots((s) => ({ ...s, [id]: free }))
    }
  }
  const palette = usePalette()
  const colorOf = (id) => palette[slots[id] ?? 0]

  const ready = selected.length >= 2
  const { data, error, loading, reload } = useFetch(ready ? '/reports/compare' : null, { mall_ids: selected.join(','), from, to })
  const rows = useMemo(() => (data ? data.malls.map((m) => ({ ...m, color: colorOf(m.mall.id) })) : []), [data, slots, palette]) // eslint-disable-line react-hooks/exhaustive-deps
  const labels = useMemo(() => (data ? data.dates.map(fmtDay) : []), [data])
  const trends = TRENDS.filter((t) => can(t.form))
  const activeTrend = trends.find((t) => t.key === trend) || trends[0]

  const trendSets = useMemo(() => {
    if (!activeTrend) return []
    return rows.map((m) => {
      let series = activeTrend.get(m) || []
      if (indexed && !activeTrend.pct) {
        const vals = series.filter((v) => v != null)
        const avg = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0
        series = series.map((v) => (v == null || !avg ? null : Math.round((v / avg) * 1000) / 10))
      }
      return { label: m.mall.name, shortLabel: m.mall.code, data: series, color: m.color }
    })
  }, [rows, activeTrend, indexed])
  const trendMin = useMemo(() => {
    if (!activeTrend?.pct) return undefined
    const vals = trendSets.flatMap((d) => d.data).filter((v) => v != null)
    return vals.length ? Math.max(0, Math.floor((Math.min(...vals) - 2) / 5) * 5) : undefined
  }, [trendSets, activeTrend])

  const share = useMemo(() => {
    const metrics = [
      can('footfall') && ['Footfall', (m) => m.footfall?.kpis.total_footfall],
      can('footfall') && ['Parking collection', (m) => m.footfall?.kpis.total_collection],
      can('footfall') && ['Vehicles', (m) => m.footfall?.kpis.total_vehicles],
      can('manpower') && ['Manpower present / day', (m) => m.manpower?.kpis.avg_present_per_day],
      can('equipment') && ['Equipment units', (m) => m.equipment?.kpis.total_units],
    ].filter(Boolean)
    const totals = metrics.map(([, get]) => rows.reduce((s, m) => s + (get(m) || 0), 0))
    return {
      labels: metrics.map(([l]) => l),
      datasets: rows.map((m) => ({
        label: m.mall.name, color: m.color,
        data: metrics.map(([, get], i) => (totals[i] ? Math.round(((get(m) || 0) / totals[i]) * 1000) / 10 : null)),
      })),
    }
  }, [rows, can])

  const weekday = useMemo(() => rows.map((m) => ({ label: m.mall.name, color: m.color, data: m.footfall?.weekday_avg || [] })), [rows])
  const mpCats = useMemo(() => (data ? rows.map((m) => ({ label: m.mall.name, color: m.color, data: data.mp_categories.map((c) => m.manpower?.by_category[c] ?? null) })) : []), [rows, data])

  const leaders = useMemo(() => {
    if (!rows.length) return []
    const pick = (get, better = 'high') => {
      const vals = rows.map(get)
      const w = [...winners(vals, better)][0]
      if (w == null) return null
      return { mall: rows[w], value: vals[w] }
    }
    return [
      can('footfall') && { title: 'Highest footfall', ...pick((m) => m.footfall?.kpis.total_footfall), fmt: fmtCompact },
      can('footfall') && { title: 'Best collection per 1,000 visitors', ...pick((m) => m.footfall?.kpis.collection_per_1000_ff), fmt: (v) => fmtINR(v) },
      can('manpower') && { title: 'Best manpower attendance', ...pick((m) => m.manpower?.kpis.attendance_pct), fmt: pctFmt },
      can('equipment') && { title: 'Best equipment availability', ...pick((m) => m.equipment?.kpis.availability_pct), fmt: pctFmt },
    ].filter(Boolean)
  }, [rows, can])

  const exportCsv = () => {
    const header = ['Metric', ...rows.map((m) => m.mall.name)]
    const out = []
    SCORECARD.forEach((g) => g.rows.forEach((r) => {
      if (!can(r.form || g.form)) return
      out.push([`${g.group} – ${r.label}`, ...rows.map((m) => r.get(m) ?? '')])
    }))
    downloadCSV(`mall_comparison_${from}_${to}.csv`, header, out)
  }

  if (malls.length < 2) return <Empty icon={Scale} title="Comparison needs at least two projects">You currently have access to {malls.length} project.</Empty>

  return (
    <>
      <PageHeader eyebrow="Analytics" title="Project comparison"
        subtitle={data ? `${fmtDate(data.from)} – ${fmtDate(data.to)} · ${rows.length} projects side by side` : 'Compare two or more projects side by side'}>
        <AnalyticsTabs />
        {data && <button className="btn" onClick={exportCsv}>Export CSV</button>}
      </PageHeader>

      <section className="card compare-picker">
        <div className="picker-head">
          <div>
            <h3><Building2 size={16} /> Projects to compare</h3>
            <div className="card-sub">Select 2 to {MAX} projects · {selected.length} selected</div>
          </div>
          <div className="picker-dates">
            <div className="seg seg-lg" role="group" aria-label="Date range">
              {PRESETS.map((p) => <button key={p.key} className={preset === p.key ? 'active' : ''} onClick={() => setPreset(p.key)}>{p.label}</button>)}
              <button className={preset === 'custom' ? 'active' : ''} onClick={() => setPreset('custom')}>Custom</button>
            </div>
            {preset === 'custom' && (
              <div className="filter-dates">
                <input type="date" value={custom[0]} max={custom[1]} onChange={(e) => setCustom([e.target.value, custom[1]])} aria-label="From" />
                <span className="muted">to</span>
                <input type="date" value={custom[1]} min={custom[0]} max={todayISO()} onChange={(e) => setCustom([custom[0], e.target.value])} aria-label="To" />
              </div>
            )}
          </div>
        </div>
        <div className="mall-chips">
          {malls.map((m) => {
            const on = selected.includes(m.id)
            const disabled = !on && selected.length >= MAX
            return (
              <button key={m.id} className={`mall-chip ${on ? 'on' : ''}`} disabled={disabled} onClick={() => toggle(m.id)}
                style={on ? { '--chip': colorOf(m.id) } : undefined} aria-pressed={on}>
                {on ? <Swatch color={colorOf(m.id)} /> : <Plus size={14} />}
                <span className="mc-name">{m.name}</span>
                <span className="mc-code">{m.code}</span>
                {on && <Check size={14} className="mc-check" />}
              </button>
            )
          })}
        </div>
      </section>

      {!ready && <Empty icon={Scale} title="Select at least two projects">Pick the projects above to see them side by side.</Empty>}
      <ErrorBox error={error} onRetry={reload} />
      {ready && !data && loading && <Spinner />}

      {ready && data && (
        <div className={loading ? 'is-loading' : ''}>
          {leaders.length > 0 && (
            <div className="leader-row">
              {leaders.map((l) => (
                <div key={l.title} className="leader-card">
                  <div className="kpi-top">
                    <span className="kpi-label">{l.title}</span>
                  </div>
                  {l.mall ? (
                    <>
                      <div className="leader-mall"><Crown size={16} className="crown" /><Swatch color={l.mall.color} />{l.mall.mall.name}</div>
                      <div className="leader-value">{l.fmt(l.value)}</div>
                    </>
                  ) : <div className="muted small leader-none">Not enough data</div>}
                </div>
              ))}
            </div>
          )}

          <section className="card scorecard-card">
            <div className="card-head">
              <div>
                <h3>Head-to-head scorecard</h3>
                <div className="card-sub">Bars are scaled to the highest value in each row · <Crown size={12} className="crown" /> marks the best project where higher or lower is clearly better</div>
              </div>
            </div>
            <div className="table-scroll">
              <table className="scorecard">
                <thead>
                  <tr>
                    <th className="sc-metric">Metric</th>
                    {rows.map((m) => (
                      <th key={m.mall.id} className="sc-mall" style={{ '--mall': m.color }}>
                        <span className="sc-mall-name"><Swatch color={m.color} />{m.mall.name}</span>
                        <span className="sc-mall-sub">{m.mall.code}{m.mall.city ? ` · ${m.mall.city}` : ''}</span>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {SCORECARD.map((g) => {
                    const visible = g.rows.filter((r) => can(r.form || g.form))
                    if (!visible.length) return null
                    return [
                      <tr key={g.group} className="sc-group"><th colSpan={rows.length + 1}><g.icon size={14} /> {g.group}</th></tr>,
                      ...visible.map((r) => {
                        const vals = rows.map(r.get)
                        const best = winners(vals, r.better)
                        const max = Math.max(...vals.filter((v) => v != null).map(Math.abs), 0)
                        return (
                          <tr key={g.group + r.label}>
                            <td className="sc-metric">{r.label}{!r.better && <span className="sc-info" title="Descriptive metric – no better/worse">·</span>}</td>
                            {vals.map((v, i) => (
                              <td key={i} className={`sc-cell ${best.has(i) ? 'is-best' : ''}`}>
                                <div className="sc-val">{best.has(i) && <Crown size={13} className="crown" aria-label="Best" />}{v == null ? <span className="muted">—</span> : r.fmt(v)}</div>
                                {v != null && max > 0 && <div className="sc-bar"><span style={{ width: `${(Math.abs(v) / max) * 100}%`, background: rows[i].color }} /></div>}
                              </td>
                            ))}
                          </tr>
                        )
                      }),
                    ]
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {activeTrend && (
            <ChartCard className="trend-card" title={`Trend comparison · ${activeTrend.label}${indexed && !activeTrend.pct ? ' (indexed)' : ''}`}
              subtitle={indexed && !activeTrend.pct ? 'Each project’s own period average = 100, so projects of different size can be compared by pattern' : 'Daily values · gaps mean no report that day'}
              type="line" labels={labels} datasets={trendSets} height={380} yMin={trendMin} yMax={activeTrend.pct ? 100 : undefined}
              valueFormat={indexed && !activeTrend.pct ? num1 : activeTrend.fmt}
              actions={(
                <div className="trend-controls">
                  <div className="seg" role="group" aria-label="Metric">
                    {trends.map((t) => <button key={t.key} className={t.key === activeTrend.key ? 'active' : ''} onClick={() => setTrend(t.key)}>{t.label}</button>)}
                  </div>
                  {!activeTrend.pct && (
                    <div className="seg" role="group" aria-label="Scale">
                      <button className={!indexed ? 'active' : ''} onClick={() => setIndexed(false)}>Actual</button>
                      <button className={indexed ? 'active' : ''} onClick={() => setIndexed(true)}>Indexed</button>
                    </div>
                  )}
                </div>
              )} />
          )}

          <div className="chart-grid">
            {share.labels.length > 0 && (
              <ChartCard title="Share of total" subtitle="Each project’s share of the combined total" type="bar" horizontal stacked
                labels={share.labels} datasets={share.datasets} valueFormat={(v) => `${v}%`} yMax={100}
                height={Math.max(220, share.labels.length * 54)} />
            )}
            {can('footfall') && (
              <ChartCard title="Footfall by day of week" subtitle="Average daily footfall" type="bar"
                labels={WEEKDAYS} datasets={weekday} valueFormat={(v) => fmtCompact(v)} height={Math.max(220, share.labels.length * 54)} />
            )}
          </div>

          <div className="chart-grid">
            {can('manpower') && (
              <ChartCard title="Manpower attendance by service" subtitle="Present ÷ planned over the period" type="bar" horizontal
                labels={data.mp_categories} datasets={mpCats} valueFormat={(v) => `${v}%`} yMax={100}
                height={Math.max(260, data.mp_categories.length * rows.length * 13 + 70)} emptyText="No manpower reports in this period" />
            )}
            {can('equipment') && <EquipmentHeat rows={rows} categories={data.eq_categories} />}
          </div>
        </div>
      )}
    </>
  )
}

function EquipmentHeat({ rows, categories }) {
  const tone = (p) => (p == null ? 'none' : p >= 98 ? 'good' : p >= 90 ? 'warning' : 'critical')
  return (
    <section className="card chart-card">
      <div className="card-head">
        <div>
          <h3>Equipment availability by service</h3>
          <div className="card-sub">Latest report on or before the end date · U/S = unserviceable units</div>
        </div>
      </div>
      {!categories.length ? <div className="chart-empty">No equipment reports</div> : (
        <div className="table-scroll">
          <table className="heat-table">
            <thead>
              <tr>
                <th>Service</th>
                {rows.map((m) => (
                  <th key={m.mall.id}><span className="sc-mall-name"><Swatch color={m.color} />{m.mall.code}</span>
                    <span className="sc-mall-sub">{m.equipment?.kpis.as_of ? `as of ${fmtDate(m.equipment.kpis.as_of, { day: 'numeric', month: 'short' })}` : 'no report'}</span></th>
                ))}
              </tr>
            </thead>
            <tbody>
              {categories.map((c) => (
                <tr key={c}>
                  <th>{c}</th>
                  {rows.map((m) => {
                    const v = m.equipment?.by_category[c]
                    return (
                      <td key={m.mall.id} className={`heat heat-${tone(v?.availability_pct)}`}>
                        {v ? <><strong>{fmtPct(v.availability_pct)}</strong>{v.unserviceable > 0 && <span>{v.unserviceable} U/S</span>}</> : <span className="muted">—</span>}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th>Overall</th>
                {rows.map((m) => <td key={m.mall.id} className={`heat heat-${tone(m.equipment?.kpis.availability_pct)}`}><strong>{fmtPct(m.equipment?.kpis.availability_pct)}</strong></td>)}
              </tr>
            </tfoot>
          </table>
          <div className="heat-legend heat-key">
            <span><i className="hk hk-good" /> ≥ 98%</span><span><i className="hk hk-warning" /> 90–98%</span><span><i className="hk hk-critical" /> &lt; 90%</span>
          </div>
        </div>
      )}
    </section>
  )
}

