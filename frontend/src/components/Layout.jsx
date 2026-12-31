import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  BellRing, Boxes, Building2, CalendarDays, CalendarRange, ChevronDown, ClipboardList, ClipboardPen, Database, Download,
  Ellipsis, FileSignature, FileSpreadsheet, FileUp, Footprints, Gauge, Hammer, History, KeyRound, Layers, LayoutDashboard, LogOut,
  Mail, Network, Plus, RefreshCw, Scale, ScrollText, Settings2, ShieldCheck, Sparkles, Store, TriangleAlert, Users, UsersRound,
  WifiOff, Wrench, X,
} from 'lucide-react'
import { hasFootfall, useApp } from '../lib/context'
import { api } from '../lib/api'
import { onFitChange } from '../lib/fitScreen'
import { useFetch } from '../lib/useFetch'
import { defaultScheduleView } from '../lib/ppmView'
import { fmtDate } from '../lib/format'
import { LeaveGuard, confirmLeave } from '../lib/leaveGuard'
import { watchTables } from '../lib/stackTables'
import { Wordmark } from './Brand'
import { HeaderSlot } from './ui'
import { ScreenChoice, ThemeChoice, ThemeToggle } from './ThemeToggle'
import HelpPanel, { HelpButton } from './HelpPanel'
import NotificationBell from './NotificationBell'
import Assistant from './Assistant'

/** Mall comparison needs the right and more than one mall. */
export const canCompare = (a) => a.has('compare.view') && a.malls.length > 1

export const PRODUCT_NAME = 'Facility Management Software'
// mall dots: the chart palette's first hues (kept here so the frame does not load the chart library)
const MALL_DOTS = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948']

/** Today's Daily entry forms (the orange New entry button and the phone's Entry button). */
const ENTRY = [
  { to: '/entry/footfall', icon: Footprints, label: 'Footfall & parking', hint: 'Footfall, vehicles & collection', show: (a) => a.can('footfall') },
  { to: '/entry/manpower', icon: UsersRound, label: 'Outsourced manpower', hint: 'G / A / B / C / Abs per post', show: (a) => a.can('manpower') },
  { to: '/entry/equipment', icon: Gauge, label: 'Equipment status', hint: 'Serviceable / unserviceable units', show: (a) => a.can('equipment') },
]
// Dashboard modules that have their own tab in the top bar (opened as /dashboard?module=<key>)
const MODULE_DASH = ['footfall', 'manpower', 'equipment', 'maintenance']
const dashLink = (key, hint) => ({ to: `/dashboard?module=${key}`, dash: key, icon: LayoutDashboard, label: 'Dashboard', hint,
  show: (a) => a.has('dashboard.view') && a.can(key) })

// The top bar, left to right: Calendar · Dashboard · one tab per module (Daily entry · Dashboard · Reports) · PPM ·
// Compliance · Masters · Admin.
const NAV = [
  { group: 'Overview', flat: true, items: [
    { to: '/calendar', icon: CalendarDays, label: 'Calendar', show: () => true },
    // Mall comparison opens from a tab on the Dashboard (it stays in the menu only for people without the Dashboard)
    { to: '/dashboard', also: ['/compare'], icon: LayoutDashboard, label: 'Dashboard', show: (a) => a.has('dashboard.view') },
    { to: '/compare', icon: Scale, label: 'Project comparison', show: (a) => canCompare(a) && !a.has('dashboard.view') },
  ] },
  { group: 'Footfall & parking', short: 'Footfall', icon: Footprints, items: [
    { ...ENTRY[0], icon: ClipboardPen, label: 'Daily entry' },
    dashLink('footfall', 'Footfall, vehicles & collection charts'),
    { to: '/reports/footfall', icon: FileSpreadsheet, label: 'Reports', hint: 'Register & period reports', show: (a) => a.can('footfall') },
  ] },
  { group: 'Outsourced manpower', short: 'Manpower', icon: UsersRound, items: [
    { ...ENTRY[1], icon: ClipboardPen, label: 'Daily entry' },
    dashLink('manpower', 'Deployment & shortfall charts'),
    { to: '/reports/manpower-week', icon: FileSpreadsheet, label: 'Reports', hint: 'Weekly sheets & shortfall', show: (a) => a.can('manpower') },
  ] },
  { group: 'Equipment status', short: 'Equipment', icon: Gauge, items: [
    { ...ENTRY[2], icon: ClipboardPen, label: 'Daily entry' },
    dashLink('equipment', 'Serviceable / unserviceable charts'),
    { to: '/reports/equipment', icon: FileSpreadsheet, label: 'Reports', hint: 'Status, history & remarks', show: (a) => a.can('equipment') },
  ] },
  { group: 'PPM', icon: Wrench, badge: 'ppm_overdue', items: [
    { to: '/maintenance/schedules', icon: ClipboardList, label: 'PPM schedules', hint: 'Schedules, planner & compliance', show: (a) => a.can('maintenance') },
    { to: '/maintenance/requests', icon: Hammer, label: 'Breakdowns & servicing', hint: 'Report and track repairs', show: (a) => a.can('maintenance') },
    dashLink('maintenance', 'Overdue, due & done PPM jobs'),
  ] },
  { group: 'Compliance', icon: FileSignature, badge: 'compliance_due', badgeTone: 'amber', items: [
    { to: '/compliance', icon: FileSignature, label: 'Compliance register', hint: 'Licences, approvals & insurance', show: (a) => a.has('renewals.view', 'renewals.manage') || a.compliance },
    { to: '/compliance/escalation', icon: Network, label: 'Escalation matrix', hint: 'Levels 1–4 & reminder ladder', show: (a) => a.has('renewals.view', 'renewals.manage') || a.compliance },
  ] },
  { group: 'Masters', icon: Database, sep: true, items: [
    { to: '/admin/segments', icon: Layers, label: 'Segments', show: (a) => a.has('masters.manage') },
    { to: '/admin/malls', icon: Building2, label: 'Projects', show: (a) => a.has('masters.manage') },
    { to: '/admin/manpower-master', icon: Users, label: 'Manpower master', show: (a) => a.has('masters.manage') },
    { to: '/admin/equipment-master', icon: Boxes, label: 'Equipment master', show: (a) => a.has('masters.manage') },
    { to: '/admin/mall-config', icon: Network, label: 'Project configuration', show: (a) => a.has('masters.manage') },
    { to: '/admin/companies', icon: Building2, label: 'Companies', show: (a) => a.has('masters.manage') },
    { to: '/admin/compliance-requirements', icon: FileSignature, label: 'Compliance requirements', show: (a) => a.has('masters.manage') },
    { to: '/admin/bulk-upload', icon: FileUp, label: 'Bulk upload', show: (a) => a.has('bulk.upload') },
    // right "Past data (Excel)" (administrators have it): blank Excel templates for past dates (DSRs + monthly PPM)
    // shared with every project, uploaded back - for the user's own projects
    { to: '/past-data', icon: History, label: 'Past data (Excel)', hint: 'Templates for past dates · DSR & PPM', show: (a) => a.has('past_data.upload') },
  ] },
  { group: 'Admin', icon: ShieldCheck, items: [
    { to: '/admin/users', icon: KeyRound, label: 'Users', show: (a) => a.has('users.manage') },
    { to: '/admin/roles', icon: ShieldCheck, label: 'Roles & permissions', show: (a) => a.has('roles.manage') },
    { to: '/admin/audit', icon: ScrollText, label: 'Audit log', show: (a) => a.has('audit.view') },
    { to: '/admin/email-reports', icon: Mail, label: 'Email reports', show: (a) => a.has('email_reports.manage') },
    { to: '/admin/entry-alerts', icon: BellRing, label: 'Alert control centre', show: (a) => a.has('alerts.manage') },
    { to: '/admin/ai-assistant', icon: Sparkles, label: 'AI assistant', show: (a) => a.has('ai.manage') },
    { to: '/admin/system', icon: Settings2, label: 'System & data', show: (a) => a.has('system.manage') },
  ] },
]


const under = (pathname, to) => pathname === to || pathname.startsWith(`${to}/`)
/** The module whose Dashboard link was followed (/dashboard?module=footfall …), if it has its own tab. */
const dashOf = (search) => {
  const m = new URLSearchParams(search || '').get('module')
  return MODULE_DASH.includes(m) ? m : null
}
/** A menu item is current on its own page and on the pages it holds (Dashboard → Mall comparison). A module's
 *  Dashboard link is current while that module's dashboard is open from it; the Dashboard tab the rest of the time. */
const isCurrent = (i, pathname, search) => {
  if (i.dash) return pathname === '/dashboard' && dashOf(search) === i.dash
  if (i.to === '/dashboard' && pathname === '/dashboard' && dashOf(search)) return false
  return under(pathname, i.to) || (i.also || []).some((t) => under(pathname, t))
}

/** The menu as tabs: flat groups (Overview) give one tab per page; one-page groups link straight to it. */
function useTabs(app) {
  return useMemo(() => {
    const tabs = []
    NAV.forEach((g) => {
      const items = g.items.filter((i) => i.show(app))
      if (!items.length) return
      if (g.flat) items.forEach((i, k) => tabs.push({ key: i.to, label: i.label, icon: i.icon, to: i.to, items: [i], sep: g.sep && k === 0 }))
      else if (items.length === 1) tabs.push({ key: g.group, label: g.group, short: g.short, icon: g.icon, to: items[0].to, items, badge: g.badge, badgeTone: g.badgeTone, sep: g.sep })
      else tabs.push({ key: g.group, label: g.group, short: g.short, icon: g.icon, items, badge: g.badge, badgeTone: g.badgeTone, sep: g.sep })
    })
    return tabs
  }, [app])
}
const tabActive = (t, pathname, search) => t.items.some((i) => isCurrent(i, pathname, search)) || (t.to === '/calendar' && (pathname === '/' || pathname.startsWith('/day/')))

/** Closes a popup on an outside click or Escape. */
function useDismiss(open, close) {
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const away = (e) => ref.current && !ref.current.contains(e.target) && close()
    const esc = (e) => e.key === 'Escape' && close()
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) }
  }, [open, close])
  return ref
}

/** Footfall & parking pages (entry and register) - only for projects that keep footfall. */
const footfallPage = (pathname) => /^\/(entry|reports)\/footfall(\/|$)/.test(pathname)

/** Mall switch in the top band: chips for a few malls, a list for many, the plain name for one. */
export function MallPicker({ dark = true }) {
  const { malls: all, mallId, setMallId } = useApp()
  const { pathname } = useLocation()
  // footfall & parking pages: only the projects that keep it (malls)
  const malls = footfallPage(pathname) ? all.filter(hasFootfall) : all
  const pick = async (id) => { if (id !== mallId && await confirmLeave()) setMallId(id) }
  if (!malls.length) return <span className="deck-mall-none">No projects assigned</span>
  if (malls.length === 1) {
    return <span className="mall-picker is-single"><Store size={15} aria-hidden /> <strong>{malls[0].name} · {malls[0].code}</strong></span>
  }
  if (malls.length <= 6) {
    return (
      <div className={`mall-chips ${dark ? '' : 'is-light'}`} role="radiogroup" aria-label="Project">
        {malls.map((m) => (
          <button key={m.id} type="button" role="radio" aria-checked={m.id === mallId} title={m.name}
            className={`mall-chip ${m.id === mallId ? 'on' : ''}`} onClick={() => pick(m.id)}>
            <i style={{ background: MALL_DOTS[all.indexOf(m) % MALL_DOTS.length] }} aria-hidden />{m.code}
          </button>
        ))}
      </div>
    )
  }
  return (
    <label className="mall-picker">
      <Store size={15} aria-hidden />
      <span className="sr-only">Project</span>
      <select value={mallId ?? ''} onChange={(e) => pick(Number(e.target.value))}>
        {malls.map((m) => <option key={m.id} value={m.id}>{m.name} · {m.code}</option>)}
      </select>
      <ChevronDown size={15} className="mall-caret" aria-hidden />
    </label>
  )
}

/** "Install app" in the user menu (when the browser offers it), or how to add it on an iPhone / iPad.
 *  Hidden while offline - installing needs the connection. */
function InstallItem() {
  const [prompt, setPrompt] = useState(() => window.__fmInstallPrompt || null)
  const [help, setHelp] = useState(false)
  const offline = useOffline()
  useEffect(() => {
    const on = () => setPrompt(window.__fmInstallPrompt || null)
    window.addEventListener('fm:installable', on)
    return () => window.removeEventListener('fm:installable', on)
  }, [])
  const standalone = window.matchMedia?.('(display-mode: standalone)').matches || window.navigator.standalone
  const ios = /iphone|ipad|ipod/i.test(window.navigator.userAgent)
  if (offline || standalone || (!prompt && !ios)) return null
  if (prompt) {
    return (
      <button className="menu-item" role="menuitem" onClick={async () => { prompt.prompt(); await prompt.userChoice.catch(() => {}); window.__fmInstallPrompt = null; setPrompt(null) }}>
        <Download size={16} /> Install app
      </button>
    )
  }
  return (
    <>
      <button className="menu-item" role="menuitem" onClick={(e) => { e.stopPropagation(); setHelp((h) => !h) }}><Download size={16} /> Install app</button>
      {help && <div className="menu-help">In Safari tap <strong>Share</strong>, then <strong>Add to Home Screen</strong>.</div>}
    </>
  )
}

function UserMenu() {
  const { user, logout } = useApp()
  const [open, setOpen] = useState(false)
  const close = useCallback(() => setOpen(false), [])
  const ref = useDismiss(open, close)
  const name = user.full_name || user.username
  const initials = name.split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase()
  return (
    <div className="user-menu" ref={ref}>
      <button className="user-chip" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-label="Account menu">
        <span className="avatar">{initials}</span>
        <span className="user-meta">
          <span className="user-name">{name}</span>
          <span className="user-role">{user.role_name}</span>
        </span>
        <ChevronDown size={15} className="user-caret" aria-hidden />
      </button>
      {open && (
        <div className="menu" role="menu" onClick={() => setOpen(false)}>
          <div className="menu-head">
            <div className="strong">{name}</div>
            <div className="muted small">@{user.username} · {user.mall_names.length === 1 ? user.mall_names[0] : `${user.mall_names.length} projects`}</div>
          </div>
          <div className="menu-section">
            <div className="menu-label">Appearance</div>
            <ThemeChoice />
          </div>
          <ScreenChoice />
          <NavLink to="/account" className="menu-item" role="menuitem"><KeyRound size={16} /> My account</NavLink>
          <InstallItem />
          <button className="menu-item danger" role="menuitem" onClick={() => logout()}><LogOut size={16} /> Sign out</button>
          <div className="menu-foot">v{user.app?.version || '—'} · {user.app?.env || ''}</div>
        </div>
      )}
    </div>
  )
}

/** One module tab; groups with several pages open a menu panel. */
function ModuleTab({ t, pathname, search, status, open, setOpen }) {
  const active = tabActive(t, pathname, search)
  const Icon = t.icon
  const badge = t.badge && status?.[t.badge] ? status[t.badge] : 0
  const inner = (
    <>
      <Icon size={16} className="tab-ic" aria-hidden />
      {/* the short name (Footfall, Manpower …) only when the full row does not fit (.modbar.fit-3) */}
      {t.short ? <><span className="tab-full">{t.label}</span><span className="tab-short" title={t.label}>{t.short}</span></> : <span>{t.label}</span>}
      {badge > 0 && <span className={`tab-badge ${t.badgeTone === 'amber' ? 'is-amber' : ''}`}>{badge}</span>}
    </>
  )
  if (t.to) return <Link to={t.to} className={`mod-tab ${active ? 'on' : ''}`}>{inner}</Link>
  const isOpen = open === t.key
  return (
    <div className="mod-drop">
      <button type="button" className={`mod-tab ${active ? 'on' : ''} ${isOpen ? 'open' : ''}`} aria-expanded={isOpen} aria-haspopup="menu"
        onClick={() => setOpen(isOpen ? null : t.key)}>
        {inner}<ChevronDown size={14} className="tab-car" aria-hidden />
      </button>
      {isOpen && (
        <div className={`mod-panel ${t.items.length > 4 ? 'is-wide' : ''}`} role="menu">
          <div className="mod-panel-h">{t.label}</div>
          <div className="mod-panel-grid">
            {t.items.map((i) => (
              <Link key={i.to} to={i.to} role="menuitem" className={`mod-item ${isCurrent(i, pathname, search) ? 'on' : ''}`}>
                <span className="mod-item-ic"><i.icon size={17} aria-hidden /></span>
                <span><b>{i.label}</b>{i.hint && <small>{i.hint}</small>}</span>
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

/** Orange "New entry" button: today's Daily entry forms the user may fill. */
function NewEntry({ app }) {
  const [open, setOpen] = useState(false)
  const close = useCallback(() => setOpen(false), [])
  const ref = useDismiss(open, close)
  const forms = ENTRY.filter((i) => i.show(app) && app.can(i.to.split('/').pop(), 'edit'))
  if (!forms.length) return null
  return (
    <div className="mod-drop new-entry" ref={ref}>
      <button type="button" className="btn btn-primary btn-new" onClick={() => setOpen((o) => !o)} aria-expanded={open}
        aria-label="New entry" title="New entry">
        <Plus size={16} aria-hidden /> <span className="btn-new-t">New entry</span>
      </button>
      {open && (
        <div className="mod-panel is-right" role="menu" onClick={close}>
          <div className="mod-panel-h">Enter today's figures</div>
          <div className="mod-panel-grid">
            {forms.map((i) => (
              <Link key={i.to} to={i.to} role="menuitem" className="mod-item">
                <span className="mod-item-ic"><i.icon size={17} aria-hidden /></span>
                <span><b>{i.label}</b><small>{i.hint}</small></span>
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

/** Steps the module bar takes, one at a time, while its tabs do not fit (see .modbar.fit-N in styles-deck.css):
 *  tighter spacing, smaller text, short module names, no date chip, then a second row. */
const FIT_STEPS = 5

function ModuleBar({ app, tabs, pathname, search, status }) {
  const [open, setOpen] = useState(null)
  const close = useCallback(() => setOpen(null), [])
  const ref = useDismiss(!!open, close)
  useEffect(() => setOpen(null), [pathname, search])
  // The tabs depend on the user's rights, so a fixed breakpoint cannot know when they collide with the date
  // and New entry: measure instead, and compact one step at a time until nothing overlaps.
  const [fit, setFit] = useState(0)
  const [, setPass] = useState(0) // forces a render (and so a new measurement) even when fit is already 0
  const tabsRef = useRef(null)
  useLayoutEffect(() => {
    const el = tabsRef.current
    if (el && fit < FIT_STEPS && el.scrollWidth > el.clientWidth + 1) setFit(fit + 1)
  })
  useEffect(() => {
    const bar = tabsRef.current?.parentElement
    if (!bar) return undefined
    let width = bar.clientWidth
    const again = () => { setFit(0); setPass((p) => p + 1) } // window resized: start over and measure again
    const ro = new ResizeObserver(() => { if (bar.clientWidth !== width) { width = bar.clientWidth; again() } })
    ro.observe(bar)
    document.fonts?.ready.then(again)
    const off = onFitChange(again)
    return () => { ro.disconnect(); off() }
  }, [])
  const today = new Date().toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })
  const fitCls = Array.from({ length: fit }, (_, i) => `fit-${i + 1}`).join(' ')
  return (
    <nav className={`modbar ${fitCls}`} aria-label="Main menu" ref={ref}>
      <div className="mod-tabs" ref={tabsRef}>
        {tabs.map((t) => (
          <div key={t.key} className="mod-slot">
            {t.sep && <span className="mod-sep" aria-hidden />}
            <ModuleTab t={t} pathname={pathname} search={search} status={status} open={open} setOpen={setOpen} />
          </div>
        ))}
      </div>
      <div className="mod-right">
        <span className="today-chip"><CalendarDays size={15} aria-hidden /> {today}</span>
        <NewEntry app={app} />
      </div>
    </nav>
  )
}

/** Live strip: overdue PPM, licences needing attention, open breakdowns (the per-project "Today's entries" chips were removed). */
function StatusStrip({ status, at, reload }) {
  if (!status) return <div className="tk-chips is-loading" aria-hidden />
  const counts = [
    status.ppm_overdue != null && { k: 'ppm', label: 'PPM overdue', n: status.ppm_overdue, tone: 'red', to: '/maintenance/schedules?view=list', icon: TriangleAlert },
    status.compliance_due != null && { k: 'ct', label: 'Licences due / expired', n: status.compliance_due, tone: 'amber', to: '/compliance?state=attention', icon: FileSignature },
    status.open_breakdowns != null && { k: 'bd', label: 'Open breakdowns', n: status.open_breakdowns, tone: 'blue', to: '/maintenance/requests', icon: Hammer },
  ].filter(Boolean)
  return (
    <div className="tk-chips" role="region" aria-label="Today's status">
      <span className="tk-live" title="Live"><i aria-hidden /><span className="tk-l">LIVE</span></span>
      {counts.map((c) => (
        <Link key={c.k} to={c.to} className={`tk-x is-${c.n ? c.tone : 'zero'}`} title={`${c.label}: ${c.n}`}>
          <c.icon size={14} aria-hidden /> <span className="tk-l">{c.label}</span> <b>{c.n}</b>
        </Link>
      ))}
      <button type="button" className="tk-sync" onClick={reload}
        title={at ? `Synced ${at.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })} – click to refresh` : 'Refresh'}
        aria-label="Refresh today's status">
        <RefreshCw size={13} aria-hidden />
      </button>
    </div>
  )
}

/** Phones: app-style bar at the bottom (Entry · Calendar · Dashboard · PPM · More); More holds the top bar's menus. */
function BottomBar({ app, tabs, pathname, search, status, onSheet }) {
  const entry = ENTRY.filter((i) => i.show(app))
  const maint = tabs.find((t) => t.key === 'PPM')
  const slots = [
    entry.length && { key: 'entry', label: 'Entry', icon: ClipboardPen, active: entry.some((i) => isCurrent(i, pathname)),
      ...(entry.length === 1 ? { to: entry[0].to } : { sheet: 'entry' }) },
    { key: 'cal', label: 'Calendar', icon: CalendarDays, to: '/calendar', active: pathname === '/calendar' || pathname === '/' },
    app.has('dashboard.view') && { key: 'dash', label: 'Dashboard', icon: LayoutDashboard, to: '/dashboard', active: (under(pathname, '/dashboard') && !dashOf(search)) || under(pathname, '/compare') },
    maint && { key: 'maint', label: 'PPM', icon: Wrench, sheet: 'maint', badge: status?.ppm_overdue, active: tabActive(maint, pathname, search) },
    { key: 'more', label: 'More', icon: Ellipsis, sheet: 'more', active: false },
  ].filter(Boolean)
  return (
    <nav className="bottom-bar" aria-label="Main menu">
      {slots.map((s) => {
        const inner = (
          <>
            <span className="bb-ic"><s.icon size={21} aria-hidden />{s.badge > 0 && <span className="bb-badge">{s.badge}</span>}</span>
            <span className="bb-l">{s.label}</span>
          </>
        )
        return s.to
          ? <Link key={s.key} to={s.to} className={`bb-item ${s.active ? 'on' : ''}`}>{inner}</Link>
          : <button key={s.key} type="button" className={`bb-item ${s.active ? 'on' : ''}`} onClick={() => onSheet(s.sheet)}>{inner}</button>
      })}
    </nav>
  )
}

/** Bottom sheet with a group of pages (Entry / PPM) or the whole menu, grouped like the top bar (More). */
function NavSheet({ which, app, tabs, pathname, search, onClose }) {
  if (!which) return null
  let groups
  if (which === 'entry') groups = [{ label: 'Daily entry', items: ENTRY.filter((i) => i.show(app)) }]
  else if (which === 'maint') groups = [{ label: 'PPM', items: tabs.find((t) => t.key === 'PPM')?.items || [] }]
  else {
    groups = NAV.map((g) => ({ label: g.flat ? 'Overview' : g.group, items: g.items.filter((i) => i.show(app)) })).filter((g) => g.items.length)
    groups.push({ label: 'You', items: [{ to: '/account', icon: KeyRound, label: 'My account' }] })
  }
  return (
    <div className="sheet-wrap" onClick={onClose}>
      <div className="sheet" role="dialog" aria-label="Menu" onClick={(e) => e.stopPropagation()}>
        <div className="sheet-grip" aria-hidden />
        <div className="sheet-head">
          <strong>{which === 'more' ? 'Menu' : groups[0].label}</strong>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>
        <div className="sheet-body">
          {groups.map((g) => (
            <div key={g.label} className="sheet-group">
              {which === 'more' && <div className="sheet-label">{g.label}</div>}
              <div className="sheet-grid">
                {g.items.map((i) => (
                  <Link key={i.to} to={i.to} className={`sheet-item ${isCurrent(i, pathname, search) ? 'on' : ''}`} onClick={onClose}>
                    <span className="mod-item-ic"><i.icon size={18} aria-hidden /></span>
                    <span>{i.label}</span>
                  </Link>
                ))}
              </div>
            </div>
          ))}
          {which === 'more' && (
            <div className="sheet-group">
              <div className="sheet-label">Appearance</div>
              <ThemeChoice />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

/** True while the device has no connection (follows the browser's online / offline events). */
function useOffline() {
  const [offline, setOffline] = useState(() => typeof navigator !== 'undefined' && navigator.onLine === false)
  useEffect(() => {
    const on = () => setOffline(false)
    const off = () => setOffline(true)
    window.addEventListener('online', on)
    window.addEventListener('offline', off)
    return () => { window.removeEventListener('online', on); window.removeEventListener('offline', off) }
  }, [])
  return offline
}

/** No connection: say so (the app itself keeps working from the cache; saving waits). */
function OfflineBanner() {
  const offline = useOffline()
  if (!offline) return null
  return (
    <div className="offline-banner" role="status">
      <WifiOff size={16} aria-hidden />
      <span><strong>You're offline.</strong> You can look around, but saving waits until you're back online – typed entries stay as drafts on this device.</span>
    </div>
  )
}

/** PPM plan reminders for the people responsible: overdue (not submitted by 1 Apr) and open for planning. */
function PlanAlerts({ pathname }) {
  const { has, setMallId } = useApp()
  const nav = useNavigate()
  const responsible = has('maintenance.schedules', 'ppm_plan.submit')
  const show = responsible && (['/', '/calendar', '/dashboard'].includes(pathname) || pathname.startsWith('/maintenance'))
  const { data } = useFetch(show ? '/maintenance/ppm-plan/alerts' : null, { p: pathname.startsWith('/maintenance') ? 'm' : 'c' })
  const [hidden, setHidden] = useState(() => sessionStorage.getItem('fm_plan_alerts_hidden') === '1')
  if (!show || !data?.length) return null
  const overdue = data.filter((a) => a.kind === 'overdue')
  const upcoming = data.filter((a) => a.kind === 'upcoming')
  if (hidden && !overdue.length) return null
  const open = (a) => { setMallId(a.mall_id); nav(`/maintenance/schedules?view=planner&fy=${a.fy}`) }
  return (
    <div className="plan-alerts">
      {overdue.length > 0 && (
        <div className="plan-alert is-overdue" role="alert">
          <div>
            <strong>PPM plan not submitted</strong> – {overdue[0].label} was due on {fmtDate(overdue[0].due)}:
            <span className="plan-alert-malls">
              {overdue.map((a) => <button key={a.mall_id} type="button" className="plan-alert-link" onClick={() => open(a)}>{a.mall}</button>)}
            </span>
          </div>
        </div>
      )}
      {upcoming.length > 0 && !hidden && (
        <div className="plan-alert is-upcoming">
          <CalendarRange size={18} aria-hidden />
          <div>
            Planning for <strong>{upcoming[0].label}</strong> is open – submit by {fmtDate(upcoming[0].due)}:
            <span className="plan-alert-malls">
              {upcoming.map((a) => <button key={a.mall_id} type="button" className="plan-alert-link" onClick={() => open(a)}>{a.mall}</button>)}
            </span>
          </div>
          <button type="button" className="icon-btn" aria-label="Hide for now" onClick={() => { sessionStorage.setItem('fm_plan_alerts_hidden', '1'); setHidden(true) }}>×</button>
        </div>
      )}
    </div>
  )
}

/** Today's status for the strip and the tab badges: loaded once, refreshed after saves and every few minutes. */
function useTodayStatus(pathname) {
  const [status, setStatus] = useState(null)
  const [at, setAt] = useState(null)
  const last = useRef(0)
  const load = useCallback(() => {
    last.current = Date.now()
    return api('/status/today').then((s) => { setStatus(s); setAt(new Date()) }).catch(() => {})
  }, [])
  useEffect(() => {
    load()
    const t = window.setInterval(() => { if (!document.hidden) load() }, 5 * 60000)
    let pending = null
    const changed = () => { window.clearTimeout(pending); pending = window.setTimeout(load, 1200) } // after any save
    window.addEventListener('fm:changed', changed)
    return () => { window.clearInterval(t); window.clearTimeout(pending); window.removeEventListener('fm:changed', changed) }
  }, [load])
  useEffect(() => { if (Date.now() - last.current > 60000) load() }, [pathname, load])
  return { status, at, reload: load }
}

export default function Layout() {
  const app = useApp()
  const { toasts } = app
  const loc = useLocation()
  const tabs = useTabs(app)
  const [sheet, setSheet] = useState(null)
  const { status, at, reload } = useTodayStatus(loc.pathname)
  const showMall = !loc.pathname.startsWith('/admin') && !loc.pathname.startsWith('/dashboard') && !loc.pathname.startsWith('/compare') && loc.pathname !== '/account'
    && loc.pathname !== '/past-data'  // one template for every project: no project picker
    && !loc.pathname.startsWith('/reports')  // reports have their own project filter on the page
    // the PPM schedule list has its own project filter (the year planner and monthly sheet keep the picker)
    && !(loc.pathname === '/maintenance/schedules' && (new URLSearchParams(loc.search).get('view') || defaultScheduleView()) === 'list')
  useEffect(() => setSheet(null), [loc.pathname, loc.search])
  const mainRef = useRef(null)
  const [headerSlot, setHeaderSlot] = useState(null) // the status line's title spot (PageHeader portals into it)
  useEffect(() => watchTables(mainRef.current), []) // phones: list tables become stacked cards
  // Footfall & parking is kept only for malls: opening it with another project picked switches to a mall
  const ffMall = app.malls.find(hasFootfall)
  const wrongMall = footfallPage(loc.pathname) && !loc.pathname.startsWith('/reports') && app.mall && !hasFootfall(app.mall) && ffMall
  const { setMallId } = app
  useEffect(() => { if (wrongMall) setMallId(ffMall.id) }, [wrongMall, ffMall, setMallId])
  // links from emails and the bell carry ?mall=<id>: open that project (if the user has it)
  const linkMall = Number(new URLSearchParams(loc.search).get('mall')) || null
  useEffect(() => {
    if (linkMall && linkMall !== app.mallId && app.malls.some((m) => m.id === linkMall)) setMallId(linkMall)
  }, [linkMall, app.malls]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="shell deck-shell">
      <header className="deck-head">
        <div className="deck">
          <Link to="/" className="deck-brand" aria-label={`${PRODUCT_NAME} – home`}>
            <Wordmark height={19} className="deck-word" />
            <span className="deck-div" aria-hidden />
            <span className="deck-prod"><b>{PRODUCT_NAME}</b><span>Ambuja Neotia · Facility operations</span></span>
          </Link>
          {showMall && <div className="deck-malls">{<MallPicker />}</div>}
          <div className="deck-right">
            <HelpButton className="deck-btn" />
            <ThemeToggle className="deck-btn" />
            <NotificationBell />
            <UserMenu />
          </div>
        </div>
        <ModuleBar app={app} tabs={tabs} pathname={loc.pathname} search={loc.search} status={status} />
      </header>
      {/* one line: the page title (+ the page's buttons, placed here by PageHeader) on the left, today's status on the right */}
      <div className="ticker">
        <div className="bar-slot" ref={setHeaderSlot} />
        <StatusStrip status={status} at={at} reload={reload} />
      </div>
      <OfflineBanner />

      <main className="content" ref={mainRef}>
        <div className="print-only print-brand"><Wordmark height={18} /><span>{PRODUCT_NAME}</span></div>
        <div className="no-print"><PlanAlerts pathname={loc.pathname} /></div>
        <HelpPanel pathname={loc.pathname} search={loc.search} />
        <HeaderSlot.Provider value={headerSlot}>{wrongMall ? null : <Outlet />}</HeaderSlot.Provider>
      </main>

      <BottomBar app={app} tabs={tabs} pathname={loc.pathname} search={loc.search} status={status} onSheet={setSheet} />
      <NavSheet which={sheet} app={app} tabs={tabs} pathname={loc.pathname} search={loc.search} onClose={() => setSheet(null)} />

      <LeaveGuard />
      <Assistant />
      <div className="toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${t.type}`}>
            <span>{t.message}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
