import { useEffect, useMemo, useState } from 'react'
import { ChevronDown, FileSignature, Footprints, Gauge, Scale, UsersRound, Wrench } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import AnalyticsTabs from '../components/AnalyticsTabs'
import { COLORS, ChartCard } from '../components/Charts'
import { Empty, ErrorBox, Kpi, PageHeader, Spinner, Tip } from '../components/ui'
import { useApp } from '../lib/context'
import { GLOSSARY } from '../lib/glossary'
import {
  addDaysISO, fmtCompact, fmtDate, fmtDay, fmtINR, fmtNum, fmtPct, startOfMonthISO, todayISO,
} from '../lib/format'
import { useFetch } from '../lib/useFetch'
import JobRow from './maintenance/JobRow'
import TaskModal from './maintenance/TaskModal'

const PRESETS = [
  { key: '7', label: '7 days', range: (t) => [addDaysISO(t, -6), t] },
  { key: '30', label: '30 days', range: (t) => [addDaysISO(t, -29), t] },
  { key: '90', label: '90 days', range: (t) => [addDaysISO(t, -89), t] },
  { key: 'mtd', label: 'Month to date', range: (t) => [startOfMonthISO(t), t] },
]
const pctFmt = (v) => `${v}%`
const inrFmt = (v) => fmtINR(v)
const numFmt = (v) => fmtNum(v)
const compactInr = (v) => `₹${fmtCompact(v)}`
/** '2026-11' -> 'Nov 26' */
const monthShort = (ym) => { const [y, m] = ym.split('-').map(Number); return new Date(y, m - 1, 1).toLocaleDateString('en-IN', { month: 'short', year: '2-digit' }) }

function MaintenanceCharts({ ch, many }) {
  const months = ch.months.map((m) => monthShort(m.month))
  const sys = ch.by_system.slice(0, 10)
  const malls = [...ch.by_mall].filter((m) => m.compliance != null).sort((a, b) => a.compliance - b.compliance)
  return (
    <div className="chart-grid dash-charts">
      <ChartCard values integer title="PPM jobs by month" subtitle="Jobs due each month: done on time, done late, not done" type="bar" stacked
        labels={months} valueFormat={numFmt} datasets={[
          { label: 'Done on time', data: ch.months.map((m) => m.on_time), color: COLORS.good },
          { label: 'Done late', data: ch.months.map((m) => m.late), color: COLORS.warning },
          { label: 'Not done', data: ch.months.map((m) => m.not_done), color: COLORS.critical }]} />
      <ChartCard values title="PPM compliance by month" subtitle="Done ÷ due" type="line" labels={months} valueFormat={pctFmt} yMax={100}
        datasets={[{ label: 'Compliance %', data: ch.months.map((m) => m.compliance) }]} />
      <ChartCard values integer title="PPM by equipment system" subtitle="Jobs due in the last 90 days" type="bar" horizontal stacked
        labels={sys.map((x) => x.system)} valueFormat={numFmt} height={Math.max(220, sys.length * 34)}
        emptyText="No PPM jobs due in the last 90 days" datasets={[
          { label: 'Done', data: sys.map((x) => x.done), color: COLORS.good },
          { label: 'Not done', data: sys.map((x) => x.not_done), color: COLORS.critical }]} />
      <ChartCard values integer title="Workload – next 4 weeks" subtitle="Open jobs due each week (from this Monday)" type="bar" stacked
        labels={ch.weeks.map((w) => `w/c ${fmtDate(w.week, { day: 'numeric', month: 'short' })}`)} valueFormat={numFmt}
        emptyText="Nothing due in the next four weeks" datasets={[
          { label: 'PPM', data: ch.weeks.map((w) => w.ppm) },
          { label: 'Breakdowns & extra servicing', data: ch.weeks.map((w) => w.other) }]} />
      <ChartCard values integer title="Breakdowns by month" subtitle="Breakdowns reported" type="bar" labels={months} valueFormat={numFmt}
        emptyText="No breakdowns reported" datasets={[{ label: 'Breakdowns', data: ch.months.map((m) => m.breakdowns), color: COLORS.critical }]} />
      {many && (
        <ChartCard values title="PPM compliance by project" subtitle="Last 90 days" type="bar" horizontal labels={malls.map((m) => m.mall)}
          valueFormat={pctFmt} yMax={100} datasets={[{ label: 'Compliance %', data: malls.map((m) => m.compliance) }]} />
      )}
      <ChartCard values integer title="Overdue jobs by equipment system" subtitle="Open jobs past their due date" type="bar" horizontal
        labels={(ch.overdue_by_system || []).map((x) => x.system)} valueFormat={numFmt} height={Math.max(220, (ch.overdue_by_system || []).length * 30)}
        emptyText="No overdue jobs" datasets={[{ label: 'Overdue jobs', data: (ch.overdue_by_system || []).map((x) => x.overdue), color: COLORS.critical }]} />
      <ChartCard values integer title="How long jobs are overdue" subtitle="Open overdue jobs by days past the due date" type="bar"
        labels={(ch.overdue_age || []).map((x) => x.age)} valueFormat={numFmt} emptyText="No overdue jobs"
        datasets={[{ label: 'Overdue jobs', data: (ch.overdue_age || []).map((x) => x.jobs), color: COLORS.critical }]} />
      <ChartCard values integer title="PPM by frequency" subtitle="Jobs due in the last 90 days" type="bar" stacked
        labels={(ch.by_frequency || []).map((x) => x.frequency)} valueFormat={numFmt} emptyText="No PPM jobs due in the last 90 days" datasets={[
          { label: 'Done', data: (ch.by_frequency || []).map((x) => x.done), color: COLORS.good },
          { label: 'Not done', data: (ch.by_frequency || []).map((x) => x.not_done), color: COLORS.critical }]} />
    </div>
  )
}

/** Where each KPI card leads: the module's report for the dashboard's projects and dates (a card about one day or
 *  one project narrows to it). Reports read ?malls=, ?from= / ?to= (Equipment: ?view=status&date=&only=). */
function reportLinks(mall, from, to, malls) {
  const one = mall === 'all' ? '' : String(mall)
  const eqDate = [to, addDaysISO(todayISO(), -1)].sort()[0]  // equipment status is reported for the previous day
  const url = (path, p) => {
    const s = new URLSearchParams()
    Object.entries(p).forEach(([k, v]) => v && s.set(k, v))
    const q = s.toString()
    return q ? `${path}?${q}` : path
  }
  return {
    ff: (x = {}) => url('/reports/footfall', { malls: one, from, to, ...x }),
    mp: (x = {}) => url('/reports/manpower-week', { malls: one, from, to, ...x }),
    eq: (x = {}) => url('/reports/equipment', { malls: one, from, to, ...x }),
    eqNow: (x = {}) => url('/reports/equipment', { malls: one, view: 'status', date: eqDate, ...x }),
    day: (d) => ({ from: d, to: d }),
    project: (name) => ({ malls: String((malls || []).find((m) => m.name === name)?.id || one) }),
  }
}

/** AMC / PPM KPIs and overdue jobs for the dashboard's mall choice (all my malls, or one). */
function MaintenanceSection({ mall, showKpis }) {
  const { user, setMallId } = useApp()
  const [v, setV] = useState(0)
  const [task, setTask] = useState(null)
  const { data } = useFetch('/maintenance/summary', { mall_id: mall, v })
  if (!data) return null
  const c = data.counts
  const many = Object.keys(data.malls || {}).length > 1
  // cards open the schedule list (all my projects or the chosen one), the monthly sheet or breakdowns (one project)
  const sch = (p) => `/maintenance/schedules?${new URLSearchParams(Object.entries({ view: 'list', malls: mall === 'all' ? '' : String(mall), ...p }).filter(([, x]) => x))}`
  const pickMall = mall === 'all' ? undefined : () => setMallId(Number(mall))
  return (
    <Section title={<>AMC / PPM maintenance <Tip text={`${GLOSSARY.AMC}. ${GLOSSARY.PPM}.`} /></>} note="Open a job to fill its PPM form · daily jobs are on the Calendar">
      {showKpis && <div className="kpi-row">
        <Kpi label="Overdue jobs" value={c.overdue} status={c.overdue ? 'critical' : 'good'} hint="Past due date, not done" to={sch({ status: 'overdue' })} />
        <Kpi label="Due this week" value={c.due_this_week} hint="Until Sunday" to={sch({ status: 'due' })} />
        <Kpi label="Waiting for me" value={c.mine} hint="Due / overdue jobs you can complete" to={sch({ status: 'open', person: user?.id ? String(user.id) : '' })} />
        <Kpi label="Done this month" value={c.done_this_month} to="/maintenance/schedules?view=month&show=done" onClick={pickMall} />
        <Kpi label="Open breakdowns" value={c.open_breakdowns} status={c.open_breakdowns ? 'warning' : null} to="/maintenance/requests" onClick={pickMall} />
        <Kpi label="PPM compliance (90 days)" value={fmtPct(c.compliance_90d)} hint="Done ÷ due" to="/maintenance/schedules?view=month" onClick={pickMall} />
      </div>}
      {data.charts && <MaintenanceCharts ch={data.charts} many={many} />}
      {data.overdue.length > 0 && (
        <div className="card overdue-card">
          <h3>Overdue jobs ({c.overdue})</h3>
          <div className="job-list">
            {data.overdue.slice(0, 15).map((t) => <JobRow key={t.key} t={t} onOpen={setTask} showDate mallCode={many ? data.malls[t.mall_id] : null} />)}
          </div>
          {data.overdue.length > 15 && <div className="muted small">+{data.overdue.length - 15} more – open the Calendar or PPM schedules to see them all.</div>}
        </div>
      )}
      {task && <TaskModal task={task} onClose={() => setTask(null)} onChanged={() => setV((x) => x + 1)} />}
    </Section>
  )
}

const RAG = (cell) => (!cell || !cell.total ? (cell?.na ? 'na' : 'none') : cell.expired ? 'red' : cell.attention ? 'amber' : 'green')

/** Legal compliance at a glance: KPIs, project x category grid (red / amber / green) and what needs attention. */
function ComplianceSection({ showKpis }) {
  const { data: k, error } = useFetch('/compliance/summary')
  if (error) return null
  if (!k) return <Spinner />
  const p = k.kpis
  return (
    <Section title="Legal compliance" note={<Link to="/compliance">Open the compliance register →</Link>}>
      {showKpis && <div className="kpi-row">
        <Kpi label="Compliance" value={p.pct == null ? '—' : `${p.pct}%`} status={p.pct == null ? null : p.pct >= 95 ? 'good' : p.pct >= 80 ? 'warning' : 'critical'} hint={`${p.compliant} of ${p.applicable} applicable`} to="/compliance" />
        <Kpi label="Expired" value={p.expired} status={p.expired ? 'critical' : null} to="/compliance?state=expired" />
        <Kpi label={`Due in ${k.due_window} days`} value={p.due} status={p.due ? 'warning' : null} to="/compliance?state=due" />
        <Kpi label="Renewal applied" value={p.applied} to="/compliance?state=applied" />
        <Kpi label="Not obtained" value={p.missing} status={p.missing ? 'critical' : null} to="/compliance?state=missing" />
        <Kpi label="Valid" value={p.valid} to="/compliance?state=valid" />
      </div>}
      {k.categories.length > 0 && <ComplianceCharts k={k} />}
      {!k.categories.length ? (
        <div className="card"><Empty title="No compliance records yet">Add the licences of each project in the compliance register.</Empty></div>
      ) : (
        <div className="card">
          <h3>Projects × categories</h3>
          <div className="table-scroll">
            <table className="table no-stack cp-grid">
              <thead><tr><th>Project</th><th className="num">Compliance</th>{k.categories.map((c) => <th key={c.id} className="center">{c.name}</th>)}</tr></thead>
              <tbody>
                {k.projects.map((m) => (
                  <tr key={m.id}>
                    <td><Link to={`/compliance?mall=${m.id}`}><strong>{m.code}</strong></Link> <span className="muted small">{m.name}</span></td>
                    <td className="num"><strong>{m.pct == null ? '—' : `${m.pct}%`}</strong></td>
                    {k.categories.map((c) => {
                      const cell = m.cells[c.id]
                      const tone = RAG(cell)
                      return (
                        <td key={c.id} className="center">
                          {tone === 'none' ? <span className="muted">·</span> : (
                            <span className={`cp-rag is-${tone}`} title={tone === 'na' ? 'Not applicable' : `${cell.ok} of ${cell.total} compliant${cell.attention ? ` · ${cell.attention} need attention` : ''}`}>
                              {tone === 'na' ? 'NA' : `${cell.ok}/${cell.total}`}
                            </span>
                          )}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="muted small">Green: all compliant · amber: due for renewal or renewal applied after expiry · red: expired or not obtained · NA: not applicable</div>
        </div>
      )}
      {k.urgent.length > 0 && (
        <div className="card overdue-card">
          <h3>Needs attention</h3>
          <ul className="event-list">
            {k.urgent.map((u) => (
              <li key={u.id}><span className="event-date">{u.mall} · {u.expiry_date ? fmtDate(u.expiry_date) : '—'}</span>
                <Link to={`/compliance?open=${u.id}`}>{u.particulars}{u.location ? ` – ${u.location}` : ''}</Link> <span className="muted small">{u.category} · {u.state_label}</span></li>
            ))}
          </ul>
        </div>
      )}
    </Section>
  )
}

// Licence states, in the order they are stacked, with their status colours (status colours always come with the state name)
const STATE_BARS = [['valid', 'Valid', COLORS.good], ['applied', 'Renewal applied', COLORS.s1], ['due', 'Due for renewal', COLORS.warning],
  ['missing', 'Not obtained', '#ef8a4f'], ['expired', 'Expired', COLORS.critical]]

/** Legal compliance graphs: status split, compliance by project and by category, status by project, expiries ahead. */
function ComplianceCharts({ k }) {
  const projects = k.projects.filter((p) => p.applicable)
  const byPct = [...projects].sort((a, b) => (a.pct ?? 0) - (b.pct ?? 0))
  const cats = k.categories.map((c) => {
    let total = 0, ok = 0
    k.projects.forEach((p) => { const cell = p.cells[c.id]; if (cell) { total += cell.total; ok += cell.ok } })
    return { name: c.name, total, pct: total ? Math.round((ok * 1000) / total) / 10 : null }
  }).filter((c) => c.total).sort((a, b) => (a.pct ?? 0) - (b.pct ?? 0))
  const months = (k.expiring || []).map((x) => monthShort(x.month))
  const many = projects.length > 1
  return (
    <div className="chart-grid dash-charts">
      <ChartCard values integer title="Licences by status" subtitle="All applicable records" type="bar" horizontal stacked height={190}
        labels={['All projects']} valueFormat={numFmt}
        datasets={STATE_BARS.map(([s, l, c]) => ({ label: l, data: [k.kpis[s] || 0], color: c }))} />
      <ChartCard values integer title="Licences expiring – next 12 months" subtitle="Licences in hand, by month of expiry" type="bar"
        labels={months} valueFormat={numFmt} emptyText="Nothing expires in the next 12 months"
        datasets={[{ label: 'Expiring', data: (k.expiring || []).map((x) => x.count) }]} />
      {many && (
        <ChartCard values title="Compliance by project" subtitle="Compliant ÷ applicable records – lowest first" type="bar" horizontal
          labels={byPct.map((p) => p.code)} valueFormat={pctFmt} yMax={100} height={Math.max(220, byPct.length * 28)}
          datasets={[{ label: 'Compliance %', data: byPct.map((p) => p.pct) }]} />
      )}
      <ChartCard values title="Compliance by category" subtitle="Compliant ÷ applicable records – lowest first" type="bar" horizontal
        labels={cats.map((c) => c.name)} valueFormat={pctFmt} yMax={100} height={Math.max(220, cats.length * 28)}
        datasets={[{ label: 'Compliance %', data: cats.map((c) => c.pct) }]} />
      <ChartCard values integer title="Status by category" subtitle="Applicable records of each category, by status" type="bar" horizontal stacked
        labels={(k.by_category_state || []).map((c) => c.category)} valueFormat={numFmt} height={Math.max(240, (k.by_category_state || []).length * 30)}
        datasets={STATE_BARS.map(([s, l, c]) => ({ label: l, data: (k.by_category_state || []).map((x) => x[s] || 0), color: c }))} />
      <ChartCard values integer title="Expiry outlook" subtitle="Licences in hand, by time left until expiry" type="bar"
        labels={(k.outlook || []).map((x) => x.label)} valueFormat={numFmt}
        datasets={[{ label: 'Licences', data: (k.outlook || []).map((x) => x.count) }]} />
      <ChartCard values title="Compliance by company" subtitle="Compliant ÷ applicable records – lowest first" type="bar" horizontal
        labels={(k.by_company || []).map((c) => c.company)} valueFormat={pctFmt} yMax={100} height={Math.max(200, (k.by_company || []).length * 30)}
        datasets={[{ label: 'Compliance %', data: (k.by_company || []).map((c) => c.pct) }]} />
      {many && (
        <ChartCard values integer className="span-all" title="Status by project" subtitle="Applicable records of each project, by status" type="bar" horizontal stacked
          labels={projects.map((p) => p.code)} valueFormat={numFmt} height={Math.max(240, projects.length * 30)}
          datasets={STATE_BARS.map(([s, l, c]) => ({ label: l, data: projects.map((p) => p.counts[s] || 0), color: c }))} />
      )}
    </div>
  )
}

function Section({ title, children, note }) {
  return (
    <section className="dash-section">
      <div className="dash-section-head"><h2>{title}</h2>{note && <span className="muted small">{note}</span>}</div>
      {children}
    </section>
  )
}

// The dashboard's modules, shown one at a time with a button for each (icons as in the top bar menus)
const MODULES = [['footfall', 'Footfall & parking', Footprints], ['manpower', 'Outsourced manpower', UsersRound],
  ['equipment', 'Equipment status', Gauge], ['compare', 'Project comparison', Scale],
  ['maintenance', 'AMC / PPM maintenance', Wrench], ['renewals', 'Legal compliance', FileSignature]]
const MODULE_KEY = 'fm_dash_module'

export default function Dashboard() {
  const { malls, can, has, compliance } = useApp()
  const [mall, setMall] = useState('all')
  // ?module=… (links in emails and each module's Dashboard in the top bar) opens that module; otherwise the one used last
  const [params, setParams] = useSearchParams()
  const urlModule = params.get('module')
  const [picked, setPicked] = useState(() => urlModule || localStorage.getItem(MODULE_KEY) || 'footfall')
  useEffect(() => { if (urlModule) { setPicked(urlModule); localStorage.setItem(MODULE_KEY, urlModule) } }, [urlModule])
  const [preset, setPreset] = useState('30')
  const [custom, setCustom] = useState(() => PRESETS[1].range(todayISO()))
  const [showKpis, setShowKpis] = useState(false)  // KPI cards start hidden: graphs come straight under the filters
  const [from, to] = preset === 'custom' ? custom : PRESETS.find((p) => p.key === preset).range(todayISO())

  const { data, error, loading, reload } = useFetch('/reports/dashboard', { mall_id: mall, from, to })
  const links = useMemo(() => reportLinks(mall, from, to, malls), [mall, from, to, malls])

  const labels = useMemo(() => (data ? data.dates.map(fmtDay) : []), [data])
  const charts = useMemo(() => buildCharts(data), [data])
  const multiMall = data && data.malls.length > 1
  const shown = {
    footfall: data ? !!data.footfall : can('footfall'), manpower: data ? !!data.manpower : can('manpower'),
    equipment: data ? !!data.equipment : can('equipment'), compare: !!multiMall,
    maintenance: can('maintenance'), renewals: has('renewals.view', 'renewals.manage') || compliance,
  }
  const modules = MODULES.filter(([k]) => shown[k])
  const mod = shown[picked] ? picked : modules[0]?.[0]  // the remembered module, or the first one available
  const pick = (k) => {
    setPicked(k)
    localStorage.setItem(MODULE_KEY, k)
    // opened from a module's menu: the address (and so the highlighted top bar tab) follows the module picked here
    if (urlModule) setParams((p) => { const n = new URLSearchParams(p); n.set('module', k); return n }, { replace: true })
  }
  const moduleBar = modules.length > 1 && (
    <div className="seg seg-lg dash-modules" role="tablist" aria-label="Dashboard modules">
      {modules.map(([k, l, Icon]) => (
        <button key={k} type="button" role="tab" aria-selected={mod === k} className={mod === k ? 'active' : ''} onClick={() => pick(k)}>
          <Icon size={16} aria-hidden="true" />{l}
        </button>
      ))}
    </div>
  )

  return (
    <>
      <PageHeader eyebrow="Analytics" title="Dashboard" subtitle={data ? `${fmtDate(data.from)} – ${fmtDate(data.to)} · ${data.malls.length} project${data.malls.length === 1 ? '' : 's'}` : ''}>
        <AnalyticsTabs />
      </PageHeader>

      <div className="filter-bar">
        {malls.length > 1 && (
          <label className="filter">
            <span>Project</span>
            <select value={mall} onChange={(e) => setMall(e.target.value)}>
              <option value="all">All my projects ({malls.length})</option>
              {malls.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          </label>
        )}
        <div className="seg seg-lg" role="group" aria-label="Date range">
          {PRESETS.map((p) => (
            <button key={p.key} className={preset === p.key ? 'active' : ''} onClick={() => setPreset(p.key)}>{p.label}</button>
          ))}
          <button className={preset === 'custom' ? 'active' : ''} onClick={() => setPreset('custom')}>Custom</button>
        </div>
        {preset === 'custom' && (
          <div className="filter-dates">
            <input type="date" value={custom[0]} max={custom[1]} onChange={(e) => setCustom([e.target.value, custom[1]])} aria-label="From" />
            <span className="muted">to</span>
            <input type="date" value={custom[1]} min={custom[0]} onChange={(e) => setCustom([custom[0], e.target.value])} aria-label="To" />
          </div>
        )}
        {loading && <span className="spinner" aria-label="Loading" />}
        <button type="button" className={`btn btn-sm kpi-toggle ${showKpis ? 'is-open' : ''}`} aria-expanded={showKpis}
          onClick={() => setShowKpis((v) => !v)} title={showKpis ? 'Hide the KPI cards' : 'Show the KPI cards'}>
          KPI cards <ChevronDown size={15} aria-hidden />
        </button>
      </div>

      <ErrorBox error={error} onRetry={reload} />
      {!data && loading && <Spinner />}
      {data && !data.malls.length && <Empty title="No projects available" />}

      {data && charts && (
        <>
          {showKpis && <div className="kpi-row">
            {data.footfall && (
              <>
                <Kpi label="Mall footfall" value={fmtNum(data.footfall.kpis.total_footfall)} to={links.ff()} />
                <Kpi label="Parking collection" value={fmtINR(data.footfall.kpis.total_collection)} to={links.ff()} />
                <Kpi label="Vehicles parked" value={fmtNum(data.footfall.kpis.total_vehicles)} to={links.ff()} />
              </>
            )}
            {data.manpower && (
              <Kpi label="Manpower attendance" value={fmtPct(data.manpower.kpis.attendance_pct)} to={links.mp()}
                status={data.manpower.kpis.attendance_pct != null && data.manpower.kpis.attendance_pct < 90 ? 'critical' : null} />
            )}
            {data.equipment && (
              <Kpi label="Equipment availability" value={fmtPct(data.equipment.kpis.availability_pct)} to={links.eq()}
                status={availStatus(data.equipment.kpis.availability_pct)}
                hint={data.equipment.kpis.overdue ? `${data.equipment.kpis.overdue} repair target date(s) overdue – see Equipment status` : 'Serviceable ÷ total units'} />
            )}
          </div>}

          {showKpis && <Compliance data={data} />}
          {moduleBar}

          {mod === 'footfall' && data.footfall && (
            <Section title="Footfall & parking">
              {showKpis && <FootfallKpis f={data.footfall} dates={data.dates} link={links} />}
              <div className="chart-grid dash-charts">
                <ChartCard values title="Daily footfall" subtitle="Mall vs INOX" type="line" labels={labels}
                  datasets={charts.footfall} valueFormat={numFmt} />
                <ChartCard values title="Parking collection" subtitle="2-wheeler and 4-wheeler, stacked" type="bar" stacked
                  labels={labels} datasets={charts.collection} valueFormat={inrFmt} />
                <ChartCard values title="Vehicles parked" subtitle="Daily count by type" type="line" labels={labels}
                  datasets={charts.vehicles} valueFormat={numFmt} />
                <ChartCard values title="Footfall by day of the week" subtitle="Average mall footfall per day" type="bar"
                  labels={['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']} datasets={charts.weekday} valueFormat={(v) => fmtCompact(v)} />
                <ChartCard values title="Collection per paid vehicle" subtitle="₹ collected ÷ vehicles that paid, per day" type="line"
                  labels={labels} datasets={charts.perVehicle} valueFormat={inrFmt} endLabel={false} />
                <ChartCard values integer title="Free vehicles" subtitle="Vehicles parked without paying, per day" type="bar" stacked
                  labels={labels} datasets={charts.free} valueFormat={numFmt} emptyText="No free vehicles in this period" />
                <RatioCard ratios={data.footfall.ratios} />
              </div>
            </Section>
          )}

          {mod === 'manpower' && data.manpower && (
            <Section title="Outsourced manpower">
              {showKpis && <ManpowerKpis m={data.manpower} dates={data.dates} multiMall={multiMall} link={links} />}
              <div className="chart-grid dash-charts">
                <ChartCard values title="Planned vs present" subtitle="Total headcount per day" type="line" labels={labels}
                  datasets={charts.mpTrend} valueFormat={numFmt} />
                <ChartCard values title="Attendance by service" subtitle="Present ÷ planned over the period" type="bar" horizontal
                  labels={charts.mpCatLabels} datasets={charts.mpCat} valueFormat={pctFmt} yMax={100} />
                <ChartCard values title="Biggest shortfalls" subtitle="Man-days short by post" type="bar" horizontal
                  labels={charts.shortLabels} datasets={charts.short} valueFormat={numFmt}
                  emptyText="No shortfall in this period" />
                <ChartCard values title="Deployment by shift" subtitle="Man-days present" type="bar"
                  labels={['General', 'Shift A', 'Shift B', 'Shift C']} datasets={charts.shifts} valueFormat={numFmt} />
                <ChartCard values title="Daily attendance" subtitle="Present ÷ planned each day" type="line" labels={labels}
                  datasets={charts.mpDaily} valueFormat={pctFmt} yMax={100} />
                <ChartCard values integer title="Absent and short each day" subtitle="Absent people and man-days short of the plan" type="bar"
                  labels={labels} datasets={charts.mpAbsent} valueFormat={numFmt} emptyText="Nobody absent or short in this period" />
                <ChartCard values integer title="Planned vs present by service" subtitle="Man-days over the period" type="bar" horizontal
                  labels={charts.mpCatLabels} datasets={charts.mpCatPP} valueFormat={(v) => fmtCompact(v)} height={Math.max(240, charts.mpCatLabels.length * 44)} />
              </div>
            </Section>
          )}

          {mod === 'equipment' && data.equipment && (
            <Section title="Equipment status" note="Based on the latest report on or before the end date">
              {showKpis && <EquipmentKpis e={data.equipment} dates={data.dates} mallCount={data.malls.length} link={links} />}
              <div className="chart-grid dash-charts">
                <ChartCard values title="Status by service" subtitle="Serviceable vs unserviceable units" type="bar" horizontal stacked
                  labels={charts.eqCatLabels} datasets={charts.eqCat} valueFormat={numFmt} height={300} />
                <ChartCard values title="Unserviceable units over time" type="line" labels={labels}
                  datasets={charts.usTrend} valueFormat={numFmt} emptyText="No unserviceable equipment in this period" />
                <ChartCard values title="Availability by service" subtitle="Serviceable ÷ total units – lowest first" type="bar" horizontal
                  labels={charts.eqAvailLabels} datasets={charts.eqAvail} valueFormat={pctFmt} yMax={100} height={Math.max(240, charts.eqAvailLabels.length * 30)} />
                <ChartCard values integer title="Unserviceable units by service" subtitle="As on the latest report" type="bar" horizontal
                  labels={charts.eqUsCatLabels} datasets={charts.eqUsCat} valueFormat={numFmt} height={Math.max(240, charts.eqUsCatLabels.length * 30)}
                  emptyText="All equipment serviceable" />
                <ChartCard values integer title="How long equipment has been down" subtitle="Equipment types not serviceable, by days down" type="bar"
                  labels={charts.downLabels} datasets={charts.down} valueFormat={numFmt} emptyText="All equipment serviceable" />
                <ChartCard values integer title="Repair targets by service" subtitle="Equipment types down: target date ahead, overdue or missing" type="bar" horizontal stacked
                  labels={charts.targetLabels} datasets={charts.target} valueFormat={numFmt} height={Math.max(220, charts.targetLabels.length * 32)}
                  emptyText="All equipment serviceable" />
                {multiMall && <ChartCard values title="Availability by project" subtitle="Serviceable ÷ total units" type="bar" horizontal
                  labels={charts.mallEqLabels} datasets={charts.mallAvailability} valueFormat={pctFmt} yMax={100} height={Math.max(240, charts.mallEqLabels.length * 26)} />}
              </div>
              <UsTable items={data.equipment.us_items} multiMall={multiMall} />
            </Section>
          )}

          {mod === 'compare' && multiMall && (
            <Section title="Project comparison">
              <div className="chart-grid dash-charts">
                {data.footfall && <ChartCard values title="Footfall by project" type="bar" horizontal labels={charts.mallLabels}
                  datasets={charts.mallFootfall} valueFormat={(v) => fmtCompact(v)} />}
                {data.footfall && <ChartCard values title="Parking collection by project" type="bar" horizontal labels={charts.mallLabels}
                  datasets={charts.mallCollection} valueFormat={compactInr} />}
                {data.manpower && <ChartCard values title="Manpower attendance by project" type="bar" horizontal labels={charts.mallMpLabels}
                  datasets={charts.mallAttendance} valueFormat={pctFmt} yMax={100} />}
                {data.equipment && <ChartCard values title="Equipment availability by project" type="bar" horizontal labels={charts.mallEqLabels}
                  datasets={charts.mallAvailability} valueFormat={pctFmt} yMax={100} />}
                {data.footfall && <ChartCard values title="Vehicles parked by project" type="bar" horizontal labels={charts.mallVehLabels}
                  datasets={charts.mallVehicles} valueFormat={(v) => fmtCompact(v)} />}
                {data.manpower && <ChartCard values title="Planned vs present man-days by project" type="bar" horizontal labels={charts.mallPPLabels}
                  datasets={charts.mallPP} valueFormat={(v) => fmtCompact(v)} height={Math.max(260, charts.mallPPLabels.length * 34)} />}
                {data.manpower && <ChartCard values integer title="Man-days short by project" type="bar" horizontal labels={charts.mallShortLabels}
                  datasets={charts.mallShort} valueFormat={numFmt} emptyText="No shortfall in this period" />}
                {data.manpower && <ChartCard values integer title="Absent man-days by project" type="bar" horizontal labels={charts.mallAbsentLabels}
                  datasets={charts.mallAbsent} valueFormat={numFmt} emptyText="Nobody absent in this period" />}
                {data.equipment && <ChartCard values integer title="Unserviceable units by project" type="bar" horizontal labels={charts.mallUsLabels}
                  datasets={charts.mallUs} valueFormat={numFmt} emptyText="All equipment serviceable" />}
              </div>
            </Section>
          )}

          {mod === 'footfall' && data.footfall?.anomalies.length > 0 && (
            <Section title="Anomaly notes">
              <div className="card">
                <ul className="event-list">
                  {data.footfall.anomalies.map((a, i) => (
                    <li key={i}><span className="event-date">{fmtDate(a.date)}{multiMall && ` · ${a.mall}`}</span>{a.note}</li>
                  ))}
                </ul>
              </div>
            </Section>
          )}
        </>
      )}
      {!(data && charts) && moduleBar}
      {mod === 'maintenance' && <MaintenanceSection mall={mall} showKpis={showKpis} />}
      {mod === 'renewals' && <ComplianceSection showKpis={showKpis} />}
    </>
  )
}

function buildCharts(data) {
  if (!data) return null
  const c = {}
  const f = data.footfall
  if (f) {
    c.footfall = [{ label: 'Mall', data: f.series.mall_ff }, { label: 'INOX', data: f.series.inox_ff }]
    c.collection = [{ label: '2 Wheeler', data: f.series.tw_collection }, { label: '4 Wheeler', data: f.series.fw_collection }]
    c.vehicles = [{ label: '2 Wheeler', data: f.series.tw_nos }, { label: '4 Wheeler', data: f.series.fw_nos }]
    const bm = [...f.by_mall].sort((a, b) => b.footfall - a.footfall)
    c.mallLabels = bm.map((m) => m.mall)
    c.mallFootfall = [{ label: 'Footfall', data: bm.map((m) => m.footfall) }]
    c.mallCollection = [{ label: 'Collection', data: bm.map((m) => m.collection) }]
    const bv = [...f.by_mall].sort((a, b) => b.vehicles - a.vehicles)
    c.mallVehLabels = bv.map((m) => m.mall)
    c.mallVehicles = [{ label: 'Vehicles', data: bv.map((m) => m.vehicles) }]
    // average mall footfall per weekday (Monday first)
    const wd = Array.from({ length: 7 }, () => [0, 0])
    data.dates.forEach((d, i) => {
      const v = f.series.mall_ff[i]
      if (v == null) return
      const k = (new Date(`${d}T00:00:00`).getDay() + 6) % 7
      wd[k][0] += v
      wd[k][1] += 1
    })
    c.weekday = [{ label: 'Average footfall', data: wd.map(([t, n]) => (n ? Math.round(t / n) : null)) }]
    const s = f.series
    c.perVehicle = [{ label: '₹ per paid vehicle', data: s.total_collection.map((v, i) => {
      const paid = (s.tw_nos[i] ?? 0) - (s.tw_free[i] ?? 0) + (s.fw_nos[i] ?? 0) - (s.fw_free[i] ?? 0)
      return v == null || paid <= 0 ? null : Math.round((v / paid) * 10) / 10
    }) }]
    c.free = [{ label: '2 Wheeler', data: s.tw_free }, { label: '4 Wheeler', data: s.fw_free }]
  }
  const m = data.manpower
  if (m) {
    c.mpTrend = [{ label: 'Planned', data: m.series.planned }, { label: 'Present', data: m.series.present }]
    c.mpCatLabels = m.by_category.map((x) => x.category)
    c.mpCat = [{ label: 'Attendance %', data: m.by_category.map((x) => x.attendance_pct) }]
    c.shortLabels = m.top_shortfall.map((x) => x.label)
    c.short = [{ label: 'Man-days short', data: m.top_shortfall.map((x) => x.shortfall) }]
    c.shifts = [{ label: 'Man-days', data: [m.by_shift.g, m.by_shift.a, m.by_shift.b, m.by_shift.c] }]
    const bm = m.by_mall.filter((x) => x.planned).sort((a, b) => b.attendance_pct - a.attendance_pct)
    c.mallMpLabels = bm.map((x) => x.mall)
    c.mallAttendance = [{ label: 'Attendance %', data: bm.map((x) => x.attendance_pct) }]
    c.mpDaily = [{ label: 'Attendance %', data: m.series.present.map((p, i) => (p == null || !m.series.planned[i] ? null : pctOf(p, m.series.planned[i]))) }]
    c.mpAbsent = [{ label: 'Absent', data: m.series.absent, color: COLORS.warning }, { label: 'Short of plan', data: m.series.shortfall, color: COLORS.critical }]
    c.mpCatPP = [{ label: 'Planned', data: m.by_category.map((x) => x.planned) }, { label: 'Present', data: m.by_category.map((x) => x.present) }]
    const mp = m.by_mall.filter((x) => x.planned).sort((a, b) => b.planned - a.planned)
    c.mallPPLabels = mp.map((x) => x.mall)
    c.mallPP = [{ label: 'Planned', data: mp.map((x) => x.planned) }, { label: 'Present', data: mp.map((x) => x.present) }]
    const ms = m.by_mall.filter((x) => x.planned).map((x) => ({ mall: x.mall, short: Math.max(x.planned - x.present, 0), absent: x.absent }))
    const msS = [...ms].sort((a, b) => b.short - a.short)
    c.mallShortLabels = msS.map((x) => x.mall)
    c.mallShort = [{ label: 'Man-days short', data: msS.map((x) => x.short), color: COLORS.critical }]
    const msA = [...ms].sort((a, b) => b.absent - a.absent)
    c.mallAbsentLabels = msA.map((x) => x.mall)
    c.mallAbsent = [{ label: 'Absent man-days', data: msA.map((x) => x.absent), color: COLORS.warning }]
  }
  const e = data.equipment
  if (e) {
    c.eqCatLabels = e.by_category.map((x) => x.category)
    c.eqCat = [
      { label: 'Serviceable', data: e.by_category.map((x) => x.serviceable), color: COLORS.good },
      { label: 'Unserviceable', data: e.by_category.map((x) => x.unserviceable), color: COLORS.critical },
    ]
    c.usTrend = [{ label: 'U/S units', data: e.us_trend }]
    const bm = [...e.by_mall].sort((a, b) => (b.availability_pct ?? 0) - (a.availability_pct ?? 0))
    c.mallEqLabels = bm.map((x) => x.mall)
    c.mallAvailability = [{ label: 'Availability %', data: bm.map((x) => x.availability_pct) }]
    const bu = [...e.by_mall].sort((a, b) => b.unserviceable - a.unserviceable)
    c.mallUsLabels = bu.map((x) => x.mall)
    c.mallUs = [{ label: 'Unserviceable units', data: bu.map((x) => x.unserviceable), color: COLORS.critical }]
    const ca = e.by_category.filter((x) => x.total).sort((a, b) => (a.availability_pct ?? 0) - (b.availability_pct ?? 0))
    c.eqAvailLabels = ca.map((x) => x.category)
    c.eqAvail = [{ label: 'Availability %', data: ca.map((x) => x.availability_pct) }]
    const cu = e.by_category.filter((x) => x.total).sort((a, b) => b.unserviceable - a.unserviceable)
    c.eqUsCatLabels = cu.map((x) => x.category)
    c.eqUsCat = [{ label: 'Unserviceable units', data: cu.map((x) => x.unserviceable), color: COLORS.critical }]
    // equipment types down: how long, and whether the repair target date is still ahead
    const DOWN = [['0–2 days', 2], ['3–7 days', 7], ['8–15 days', 15], ['16–30 days', 30], ['Over 30 days', Infinity]]
    const downN = DOWN.map(() => 0)
    let unknown = 0
    e.us_items.forEach((i) => {
      if (i.days_down == null) { unknown += 1; return }
      downN[DOWN.findIndex(([, lim]) => i.days_down <= lim)] += 1
    })
    c.downLabels = [...DOWN.map(([l]) => l), ...(unknown ? ['Not known'] : [])]
    c.down = [{ label: 'Equipment types down', data: [...downN, ...(unknown ? [unknown] : [])] }]
    const tg = {}
    e.us_items.forEach((i) => {
      const t = tg[i.category] || (tg[i.category] = { overdue: 0, ahead: 0, none: 0 })
      t[!i.target_date ? 'none' : i.overdue ? 'overdue' : 'ahead'] += 1
    })
    c.targetLabels = Object.keys(tg)
    c.target = [
      { label: 'Target ahead', data: c.targetLabels.map((k) => tg[k].ahead), color: COLORS.good },
      { label: 'Target overdue', data: c.targetLabels.map((k) => tg[k].overdue), color: COLORS.critical },
      { label: 'No target date', data: c.targetLabels.map((k) => tg[k].none), color: COLORS.muted },
    ]
  }
  return c
}

const pctOf = (a, b) => (b ? Math.round((a / b) * 1000) / 10 : null)
const sum = (xs) => (xs || []).reduce((s, v) => s + (v || 0), 0)
/** Highest (or lowest) value in a daily series with its date, or null. Lowest skips today: its reports may still be coming in. */
function peak(series, dates, lowest = false) {
  let best = null
  const today = todayISO()
  ;(series || []).forEach((v, i) => {
    if (v == null || (lowest && dates[i] >= today)) return
    if (best == null || (lowest ? v < best.v : v > best.v)) best = { v, d: dates[i] }
  })
  return best
}
const submitted = (k) => pctOf(k.reports, k.expected_reports)
/** Colour availability by its own value (high = good), not by overdue repair targets. */
const availStatus = (p) => (p == null ? null : p >= 95 ? 'good' : p >= 85 ? 'warning' : 'critical')
const submitStatus = (p) => (p == null ? null : p >= 95 ? 'good' : p >= 75 ? 'warning' : 'critical')

/** Everything the footfall & parking data can tell at a glance. */
function FootfallKpis({ f, dates, link }) {
  const K = (p) => <Kpi to={link.ff()} {...p} />
  const { kpis: k, totals: t, series: s } = f
  const high = peak(s.mall_ff, dates)
  const low = peak(s.mall_ff, dates, true)
  const bestCash = peak(s.total_collection, dates)
  const paid = (t.tw_nos - t.tw_free) + (t.fw_nos - t.fw_free)
  const sub = submitted(k)
  return (
    <div className="kpi-row kpi-row-dense">
      <K label="Avg footfall / day" value={fmtNum(k.avg_daily_footfall)} />
      <K label={high ? `Busiest day · ${fmtDay(high.d)}` : 'Busiest day'} value={high && fmtNum(high.v)} to={high ? link.ff(link.day(high.d)) : link.ff()} />
      <K label={low ? `Quietest day · ${fmtDay(low.d)}` : 'Quietest day'} value={low && fmtNum(low.v)} to={low ? link.ff(link.day(low.d)) : link.ff()} />
      <K label="INOX footfall" value={fmtNum(k.total_inox)} />
      <K label="INOX share" value={fmtPct(pctOf(k.total_inox, k.total_footfall))} hint="INOX ÷ mall footfall" />
      <K label="Avg collection / day" value={fmtINR(k.avg_daily_collection)} />
      <K label={bestCash ? `Best collection · ${fmtDay(bestCash.d)}` : 'Best collection day'} value={bestCash && fmtINR(bestCash.v)} to={bestCash ? link.ff(link.day(bestCash.d)) : link.ff()} />
      <K label="2W collection" value={fmtINR(t.tw_collection)} />
      <K label="4W collection" value={fmtINR(t.fw_collection)} />
      <K label="2-wheelers parked" value={fmtNum(t.tw_nos)} />
      <K label="4-wheelers parked" value={fmtNum(t.fw_nos)} />
      <K label="Free vehicles" value={fmtNum(k.total_free)} />
      <K label="Free share" value={fmtPct(pctOf(k.total_free, k.total_vehicles))} hint="Free ÷ all vehicles" />
      <K label="₹ per paid vehicle" value={paid > 0 ? fmtINR(k.total_collection / paid) : null} />
      <K label="₹ per 1,000 visitors" value={k.total_footfall ? fmtINR((k.total_collection * 1000) / k.total_footfall) : null} />
      <K label="Reports submitted" value={fmtPct(sub)} status={submitStatus(sub)} hint={`${k.reports} of ${k.expected_reports}`} />
    </div>
  )
}

function ManpowerKpis({ m, dates, multiMall, link }) {
  const K = (p) => <Kpi to={link.mp()} {...p} />
  const k = m.kpis
  const days = m.series.planned.filter((v) => v != null).length
  const cats = m.by_category.filter((c) => c.planned)
  const worst = cats.length ? cats.reduce((a, b) => ((b.attendance_pct ?? 100) < (a.attendance_pct ?? 100) ? b : a)) : null
  const malls = m.by_mall.filter((x) => x.planned)
  const worstMall = multiMall && malls.length ? malls.reduce((a, b) => (b.attendance_pct < a.attendance_pct ? b : a)) : null
  const lowDay = peak(m.series.present.map((p, i) => (p == null ? null : pctOf(p, m.series.planned[i]))), dates, true)
  const sub = submitted(k)
  return (
    <div className="kpi-row kpi-row-dense">
      <K label="Planned man-days" value={fmtNum(k.planned_man_days)} />
      <K label="Present man-days" value={fmtNum(k.present_man_days)} />
      <K label="Absent" value={fmtNum(k.absent)} />
      <K label="Man-days short" value={fmtNum(k.shortfall_man_days)} status={k.shortfall_man_days ? 'critical' : 'good'} />
      <K label="Avg present / day" value={fmtNum(k.avg_present_per_day)} />
      <K label="Avg planned / day" value={days ? fmtNum(Math.round(k.planned_man_days / days)) : null} />
      {lowDay && <K label={`Lowest attendance · ${fmtDay(lowDay.d)}`} value={fmtPct(lowDay.v)} to={link.mp(link.day(lowDay.d))} />}
      {worst && <K label={`Lowest service · ${worst.category}`} value={fmtPct(worst.attendance_pct)} />}
      {worstMall && <K label={`Lowest project · ${worstMall.mall}`} value={fmtPct(worstMall.attendance_pct)} to={link.mp(link.project(worstMall.mall))} />}
      <K label="Shift C (night) man-days" value={fmtNum(m.by_shift.c)} />
      <K label="Reports submitted" value={fmtPct(sub)} status={submitStatus(sub)} hint={`${k.reports} of ${k.expected_reports}`} />
    </div>
  )
}

function EquipmentKpis({ e, dates, mallCount, link }) {
  const K = (p) => <Kpi to={link.eqNow()} {...p} />
  const down = link.eqNow({ only: 'down' })
  const k = e.kpis
  const items = e.us_items
  const longest = items.reduce((a, i) => Math.max(a, i.days_down || 0), 0)
  const cats = e.by_category.filter((c) => c.total)
  const worst = cats.length ? cats.reduce((a, b) => ((b.availability_pct ?? 100) < (a.availability_pct ?? 100) ? b : a)) : null
  const peakUs = peak(e.us_trend, dates)
  return (
    <div className="kpi-row kpi-row-dense">
      <K label="Total units" value={fmtNum(k.total)} />
      <K label="Serviceable" value={fmtNum(k.serviceable)} status="good" />
      <K label="Unserviceable" value={fmtNum(k.unserviceable)} status={k.unserviceable ? 'critical' : 'good'} to={down} />
      <K label="Equipment types down" value={items.length} status={items.length ? 'warning' : null} to={down} />
      <K label="Overdue targets" value={k.overdue} status={k.overdue ? 'critical' : 'good'} to={link.eqNow({ only: 'overdue' })} />
      <K label="No target date" value={items.filter((i) => !i.target_date).length} to={link.eqNow({ only: 'notarget' })} />
      <K label="Longest down" value={items.length ? `${longest} days` : '—'} to={down} />
      {worst && <K label={`Lowest service · ${worst.category}`} value={fmtPct(worst.availability_pct)} to={down} />}
      {peakUs && peakUs.v > 0 && <K label={`Most U/S · ${fmtDay(peakUs.d)}`} value={fmtNum(peakUs.v)} to={link.eqNow({ date: peakUs.d, only: 'down' })} />}
      <K label="Projects reporting" value={`${k.malls_reporting} / ${mallCount}`} to={link.eq()} status={k.malls_reporting < mallCount ? 'warning' : null} />
    </div>
  )
}

function Compliance({ data }) {
  const items = [
    data.footfall && ['Footfall', data.footfall.kpis],
    data.manpower && ['Manpower', data.manpower.kpis],
  ].filter(Boolean)
  if (!items.length) return null
  return (
    <div className="compliance">
      <span className="muted small">Report submission</span>
      {items.map(([label, k]) => {
        const pct = k.expected_reports ? Math.round((k.reports / k.expected_reports) * 100) : 0
        return (
          <div key={label} className="compliance-item">
            <span>{label}</span>
            <div className="meter"><span style={{ width: `${Math.min(pct, 100)}%` }} /></div>
            <span className="small"><strong>{k.reports}</strong>/{k.expected_reports} ({pct}%)</span>
          </div>
        )
      })}
    </div>
  )
}

function RatioCard({ ratios }) {
  const rows = [
    ['FF to collection', fmtNum(ratios?.ff_to_collection, 2), 'Footfall per ₹ collected'],
    ['FF to vehicle', fmtNum(ratios?.ff_to_vehicle, 2), 'Footfall per vehicle parked'],
    ['2W to 4W', fmtNum(ratios?.tw_to_fw, 2), '2-wheelers per 4-wheeler'],
    ['TFF to FF INOX', fmtNum(ratios?.ff_to_inox, 2), 'Mall footfall per INOX visitor'],
    ['INOX collection impact', fmtINR(ratios?.inox_collection_impact), 'Collection share from INOX visitors'],
  ]
  return (
    <section className="card chart-card">
      <div className="card-head"><div><h3>Data ratios</h3><div className="card-sub">For the whole period</div></div></div>
      <table className="table">
        <tbody>
          {rows.map(([l, v, h]) => (
            <tr key={l}><td><div>{l}</div><div className="muted small">{h}</div></td><td className="num big">{v}</td></tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function UsTable({ items, multiMall }) {
  return (
    <div className="card">
      <h3>Unserviceable equipment <span className="muted small">({items.length})</span></h3>
      {items.length === 0 ? <div className="muted">All equipment serviceable. <span className="text-good" aria-hidden>✓</span></div> : (
        <div className="table-scroll">
          <table className="table table-compact">
            <thead>
              <tr>
                {multiMall && <th>Project</th>}<th>Service</th><th>Equipment</th><th className="num">U/S</th>
                <th>Since</th><th className="num">Days down</th><th>Target</th><th>Remarks</th>
              </tr>
            </thead>
            <tbody>
              {items.map((i, k) => (
                <tr key={k}>
                  {multiMall && <td>{i.mall}</td>}
                  <td>{i.category}</td><td>{i.item}</td>
                  <td className="num">{i.unserviceable}/{i.total_nos}</td>
                  <td>{fmtDate(i.us_from)}</td>
                  <td className="num">{i.days_down ?? '—'}</td>
                  <td>
                    {fmtDate(i.target_date)}
                    {i.overdue && <span className="pill pill-critical small"><span aria-hidden>!</span> Overdue</span>}
                  </td>
                  <td className="muted">{i.remarks}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
