import { NavLink } from 'react-router-dom'
import { useApp } from '../lib/context'
import { canCompare } from './Layout'

/** Tabs at the top of the Dashboard: Mall comparison lives here (no longer a separate menu item). */
export default function AnalyticsTabs() {
  const app = useApp()
  if (!app.has('dashboard.view') || !canCompare(app)) return null // a single tab would be noise
  return (
    <nav className="seg analytics-tabs" aria-label="Dashboard views">
      <NavLink to="/dashboard" className={({ isActive }) => (isActive ? 'active' : '')}>Dashboard</NavLink>
      <NavLink to="/compare" className={({ isActive }) => (isActive ? 'active' : '')}>Project comparison</NavLink>
    </nav>
  )
}
