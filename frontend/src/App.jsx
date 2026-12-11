import { Component, Suspense, lazy, useEffect } from 'react'
import { Navigate, Route, Routes, useLocation, useParams, useSearchParams } from 'react-router-dom'
import Layout from './components/Layout'
import { Spinner } from './components/ui'
import { useApp } from './lib/context'
import CalendarPage from './pages/CalendarPage'
import DayPage from './pages/DayPage'
import Login from './pages/Login'
import Account, { ForcePasswordChange } from './pages/Account'

// Less-frequently used screens are code-split so the first screen loads fast; once the app is open
// they are fetched quietly in the background (see usePrefetchPages) so the first visit is instant too.
const PAGES = {
  Dashboard: () => import('./pages/Dashboard'),
  Compare: () => import('./pages/Compare'),
  Maintenance: () => import('./pages/maintenance/Maintenance'),
  FootfallRegister: () => import('./pages/reports/FootfallRegister'),
  ManpowerReport: () => import('./pages/reports/ManpowerReport'),
  EquipmentReport: () => import('./pages/reports/EquipmentReport'),
  Malls: () => import('./pages/admin/Malls'),
  Segments: () => import('./pages/admin/Segments'),
  MasterEditor: () => import('./pages/admin/MasterEditor'),
  MallConfig: () => import('./pages/admin/MallConfig'),
  Roles: () => import('./pages/admin/Roles'),
  Users: () => import('./pages/admin/Users'),
  AuditLog: () => import('./pages/admin/AuditLog'),
  SystemPage: () => import('./pages/admin/System'),
  EmailReports: () => import('./pages/admin/EmailReports'),
  EntryAlerts: () => import('./pages/admin/EntryAlerts'),
  AiAssistant: () => import('./pages/admin/AiAssistant'),
  BulkUpload: () => import('./pages/admin/BulkUpload'),
  PastData: () => import('./pages/PastData'),
  Companies: () => import('./pages/admin/Companies'),
  ComplianceRequirements: () => import('./pages/admin/ComplianceRequirements'),
  Compliance: () => import('./pages/compliance/Compliance'),
  Escalation: () => import('./pages/compliance/Escalation'),
}
const Dashboard = lazy(PAGES.Dashboard)
const Compare = lazy(PAGES.Compare)
const Maintenance = lazy(PAGES.Maintenance)
const FootfallRegister = lazy(PAGES.FootfallRegister)
const ManpowerReport = lazy(PAGES.ManpowerReport)
const EquipmentReport = lazy(PAGES.EquipmentReport)
const Malls = lazy(PAGES.Malls)
const Segments = lazy(PAGES.Segments)
const MasterEditor = lazy(PAGES.MasterEditor)
const MallConfig = lazy(PAGES.MallConfig)
const Roles = lazy(PAGES.Roles)
const Users = lazy(PAGES.Users)
const AuditLog = lazy(PAGES.AuditLog)
const SystemPage = lazy(PAGES.SystemPage)
const EmailReports = lazy(PAGES.EmailReports)
const EntryAlerts = lazy(PAGES.EntryAlerts)
const AiAssistant = lazy(PAGES.AiAssistant)
const BulkUpload = lazy(PAGES.BulkUpload)
const PastData = lazy(PAGES.PastData)
const Companies = lazy(PAGES.Companies)
const ComplianceRequirements = lazy(PAGES.ComplianceRequirements)
const Compliance = lazy(PAGES.Compliance)
const Escalation = lazy(PAGES.Escalation)

class ErrorBoundary extends Component {
  constructor(props) { super(props); this.state = { error: null } }
  static getDerivedStateFromError(error) { return { error } }
  componentDidCatch(error, info) { console.error('UI error', error, info) }
  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="empty">
        <div className="empty-title">Something went wrong on this screen</div>
        <p className="muted">{String(this.state.error.message || this.state.error)}</p>
        <button className="btn btn-primary" onClick={() => { this.setState({ error: null }); window.location.reload() }}>Reload</button>
      </div>
    )
  }
}

function RequireAuth({ children }) {
  const { user, ready } = useApp()
  const loc = useLocation()
  if (!ready) return <div className="center-screen"><Spinner /></div>
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />
  if (user.must_change_password) return <ForcePasswordChange />
  return children
}

/** Old /day/<date>?tab=<form> links open that form in Daily entry. */
function OldDayLink() {
  const { date } = useParams()
  const [sp] = useSearchParams()
  const { can } = useApp()
  const form = ['footfall', 'manpower', 'equipment'].find((f) => f === sp.get('tab') && can(f)) || ['footfall', 'manpower', 'equipment'].find((f) => can(f))
  return <Navigate to={form ? `/entry/${form}?date=${date}` : '/'} replace />
}

/** Old /maintenance?date=<d> links open that day's jobs on the Calendar; plain /maintenance → PPM schedules. */
function OldMaintenanceLink() {
  const [sp] = useSearchParams()
  const d = sp.get('date')
  return <Navigate to={d ? `/calendar?m=${d.slice(0, 7)}&jobs=${d}` : '/maintenance/schedules'} replace />
}

/**
 * First page: the Dashboard for people with the Dashboard right, the Calendar for everyone else.
 * Older links to the Calendar (/?m=…&jobs=…) still open the Calendar.
 */
function Home() {
  const { has } = useApp()
  const { search } = useLocation()
  return <Navigate to={!search && has('dashboard.view') ? '/dashboard' : `/calendar${search}`} replace />
}

function Guard({ allow, children }) {
  return allow ? children : <Navigate to="/" replace />
}

function Page({ children }) {
  const loc = useLocation()
  return (
    <ErrorBoundary key={loc.pathname}>
      <Suspense fallback={<Spinner />}>{children}</Suspense>
    </ErrorBoundary>
  )
}

/** After sign-in, download the other screens' code while the browser is idle (a few at a time). */
function usePrefetchPages(signedIn) {
  useEffect(() => {
    if (!signedIn) return undefined
    const timers = []
    const run = () => Object.values(PAGES).forEach((load, i) => timers.push(window.setTimeout(() => load().catch(() => { }), i * 150)))
    const idle = window.requestIdleCallback ? window.requestIdleCallback(run, { timeout: 4000 }) : window.setTimeout(run, 1500)
    return () => {
      if (window.cancelIdleCallback) window.cancelIdleCallback(idle)
      window.clearTimeout(idle)
      timers.forEach((t) => window.clearTimeout(t))
    }
  }, [signedIn])
}

export default function App() {
  const { has, can, user, isAdmin } = useApp()
  usePrefetchPages(!!user && !user.must_change_password)
  const need = (perm, el) => <Guard allow={has(perm)}><Page>{el}</Page></Guard>
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<RequireAuth><Layout /></RequireAuth>}>
        <Route index element={<Home />} />
        <Route path="calendar" element={<Page><CalendarPage /></Page>} />
        <Route path="day/:date" element={<OldDayLink />} />
        <Route path="entry/:form" element={<Page><DayPage /></Page>} />
        <Route path="dashboard" element={need('dashboard.view', <Dashboard />)} />
        {['requests', 'schedules'].map((tab) => (
          <Route key={tab} path={`maintenance/${tab}`}
            element={<Guard allow={can('maintenance')}><Page><Maintenance tab={tab} /></Page></Guard>} />
        ))}
        {/* removed pages: the PPM calendar's jobs are on Overview → Calendar, the annual plan is the Year planner */}
        <Route path="maintenance" element={<OldMaintenanceLink />} />
        <Route path="maintenance/plan" element={<Navigate to="/maintenance/schedules?view=planner" replace />} />
        <Route path="compare" element={need('compare.view', <Compare />)} />
        <Route path="reports/footfall" element={<Guard allow={can('footfall')}><Page><FootfallRegister /></Page></Guard>} />
        <Route path="reports/manpower-week" element={<Guard allow={can('manpower')}><Page><ManpowerReport /></Page></Guard>} />
        {/* the weekly sheet is now Daily entry → Outsourced manpower (this week ticked by default) */}
        <Route path="entry/manpower-week" element={<Navigate to="/entry/manpower" replace />} />
        <Route path="reports/equipment" element={<Guard allow={can('equipment')}><Page><EquipmentReport /></Page></Guard>} />
        <Route path="account" element={<Page><Account /></Page>} />
        <Route path="admin/segments" element={need('masters.manage', <Segments />)} />
        <Route path="admin/malls" element={need('masters.manage', <Malls />)} />
        <Route path="admin/manpower-master" element={need('masters.manage', <MasterEditor key="manpower" kind="manpower" />)} />
        <Route path="admin/equipment-master" element={need('masters.manage', <MasterEditor key="equipment" kind="equipment" />)} />
        <Route path="admin/mall-config" element={need('masters.manage', <MallConfig />)} />
        <Route path="admin/users" element={need('users.manage', <Users />)} />
        <Route path="admin/roles" element={need('roles.manage', <Roles />)} />
        <Route path="admin/audit" element={need('audit.view', <AuditLog />)} />
        <Route path="admin/system" element={need('system.manage', <SystemPage />)} />
        <Route path="admin/email-reports" element={need('email_reports.manage', <EmailReports />)} />
        <Route path="admin/entry-alerts" element={need('alerts.manage', <EntryAlerts />)} />
        <Route path="admin/ai-assistant" element={need('ai.manage', <AiAssistant />)} />
        <Route path="past-data" element={<Guard allow={isAdmin}><Page><PastData /></Page></Guard>} />
        <Route path="admin/bulk-upload" element={<Guard allow={has('bulk.upload', 'users.manage', 'roles.manage')}><Page><BulkUpload /></Page></Guard>} />
        <Route path="admin/companies" element={<Guard allow={has('renewals.manage', 'masters.manage')}><Page><Companies /></Page></Guard>} />
        <Route path="admin/compliance-requirements" element={<Guard allow={has('renewals.manage', 'masters.manage')}><Page><ComplianceRequirements /></Page></Guard>} />
        <Route path="compliance" element={<Page><Compliance /></Page>} />
        <Route path="compliance/escalation" element={<Page><Escalation /></Page>} />
        {/* the contracts module was replaced by Legal compliance */}
        <Route path="renewals" element={<Navigate to="/compliance" replace />} />
        <Route path="admin/contract-types" element={<Navigate to="/admin/compliance-requirements" replace />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
