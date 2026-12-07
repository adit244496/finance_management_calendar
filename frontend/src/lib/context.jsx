import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { api, setUnauthorizedHandler, tokenStore } from './api'

const AppCtx = createContext(null)
const SESSION_KEY = 'fm_session' // last signed-in user + malls, so the installed app can open without internet
const readSaved = () => { try { const v = JSON.parse(localStorage.getItem(SESSION_KEY) || 'null'); return v?.user ? v : null } catch { return null } }
export const useApp = () => useContext(AppCtx)
/** Footfall & parking is kept only for projects whose segment has it ticked (malls); others: manpower & equipment. */
export const hasFootfall = (m) => !!m && m.footfall !== false

export function AppProvider({ children }) {
  const [user, setUser] = useState(null)
  const [malls, setMalls] = useState([])
  const [ready, setReady] = useState(false)
  const [mallId, setMallId] = useState(() => Number(localStorage.getItem('fm_mall')) || null)
  const [toasts, setToasts] = useState([])
  const toastId = useRef(0)

  const notify = useCallback((message, type = 'success') => {
    const id = ++toastId.current
    setToasts((t) => [...t, { id, message, type }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), type === 'error' ? 6000 : 3000)
  }, [])

  const loadSession = useCallback(async () => {
    // user and malls in parallel (one round-trip instead of two); malls are refused until a forced
    // password change is done, so they are fetched again after it
    const [me, first] = await Promise.all([api('/auth/me'), api('/malls').catch(() => null)])
    setUser(me)
    if (me.must_change_password) { setMalls([]); return }
    const ms = first ?? await api('/malls')
    setMalls(ms)
    setMallId((cur) => (ms.some((m) => m.id === cur) ? cur : ms[0]?.id ?? null))
    try { localStorage.setItem(SESSION_KEY, JSON.stringify({ user: me, malls: ms })) } catch { /* storage full */ }
  }, [])

  const logout = useCallback((reason) => {
    if (reason !== 'expired' && tokenStore.get()) api('/auth/logout', { method: 'POST' }).catch(() => {})
    if (reason === 'expired') sessionStorage.setItem('fm_logout_reason', 'Your session has expired. Please sign in again.')
    tokenStore.clear()
    localStorage.removeItem(SESSION_KEY)
    setUser(null)
    setMalls([])
  }, [])

  useEffect(() => {
    setUnauthorizedHandler(() => logout('expired'))
    if (!tokenStore.get()) { setReady(true); return }
    loadSession().catch((err) => {
      // No connection (installed app opened offline): carry on with the session saved on this device and
      // check it again once the connection is back. A refused session (401) signs out as before.
      const saved = !err.status && readSaved()
      if (saved) { setUser(saved.user); setMalls(saved.malls); return }
      tokenStore.clear(); setUser(null)
    }).finally(() => setReady(true))
    const back = () => { if (tokenStore.get()) loadSession().catch(() => {}) }
    window.addEventListener('online', back)
    return () => window.removeEventListener('online', back)
  }, [loadSession, logout])

  useEffect(() => { if (mallId) localStorage.setItem('fm_mall', String(mallId)) }, [mallId])

  const login = useCallback(async (username, password) => {
    const r = await api('/auth/login', { method: 'POST', body: { username, password } })
    tokenStore.set(r.token)
    await loadSession()
  }, [loadSession])

  const value = useMemo(() => ({
    user, malls, ready, mallId, setMallId, login, logout, notify, toasts,
    reloadSession: loadSession,
    mall: malls.find((m) => m.id === mallId) || null,
    // footfall also needs at least one assigned project that keeps it (a mall)
    can: (form, action = 'view') => !!user?.permissions?.[form]?.[action] && (form !== 'footfall' || malls.some(hasFootfall)),
    isAdmin: !!user?.permissions?.admin,
    /** Feature right, e.g. has('maintenance.schedules'); any of several: has('a', 'b'). Admins hold all. */
    has: (...perms) => !!user?.permissions?.admin || perms.some((p) => user?.permissions?.perms?.includes(p)),
    canDashboard: !!user?.permissions?.dashboard,
    /** On a project's escalation matrix (Level 1-4): sees that project's compliance register even without the right */
    compliance: !!user?.compliance_contact,
  }), [user, malls, ready, mallId, login, logout, notify, toasts, loadSession])

  return <AppCtx.Provider value={value}>{children}</AppCtx.Provider>
}
