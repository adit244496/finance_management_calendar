import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { useBlocker } from 'react-router-dom'
import { Modal } from '../components/ui'

/**
 * "Leave without saving?" protection.
 *
 * Pages register what is unsaved with useLeaveGuard(). <LeaveGuard/> (mounted once in the layout)
 * then asks before: menu / link navigation, the browser Back button, closing or reloading the tab.
 * Pages call confirmLeave() before in-page switches (another week, another year, another mall).
 */
const guards = new Map()
let seq = 0
let request = null
let confirmed = false // the user just chose "Leave without saving": let the page's own change through
const listeners = new Set()
const emit = () => listeners.forEach((l) => l())

/** isDirty(): boolean, describe(): e.g. "unsaved entries for Mon 2 Nov", draft: kept as a local draft? */
export function useLeaveGuard(isDirty, describe, draft = false) {
  const ref = useRef(null)
  ref.current = { isDirty, describe, draft }
  useEffect(() => {
    const id = ++seq
    guards.set(id, ref)
    return () => { guards.delete(id) }
  }, [])
}

function pending() {
  for (const r of guards.values()) {
    const g = r.current
    if (g?.isDirty()) return { text: g.describe?.() || 'unsaved changes', draft: g.draft }
  }
  return null
}

/** Resolves true when there is nothing unsaved or the user chose to leave. */
export function confirmLeave() {
  const p = pending()
  if (!p) return Promise.resolve(true)
  return new Promise((resolve) => {
    request = { ...p, resolve }
    emit()
  })
}

// Pages such as Daily entry keep the open date in the history entry, not in the address – a Back
// that only changes that state still leaves the page's current days.
const sameState = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null)

const subscribe = (l) => { listeners.add(l); return () => listeners.delete(l) }
const snapshot = () => request

export function LeaveGuard() {
  const blocker = useBlocker(({ currentLocation: a, nextLocation: b }) =>
    !confirmed && (a.pathname !== b.pathname || a.search !== b.search || !sameState(a.state, b.state)) && !!pending())
  const req = useSyncExternalStore(subscribe, snapshot)
  const [blocked, setBlocked] = useState(null)

  useEffect(() => {
    if (blocker.state === 'blocked') setBlocked(pending() || { text: 'unsaved changes', draft: false })
  }, [blocker.state])
  useEffect(() => {
    const warn = (e) => { if (pending()) { e.preventDefault(); e.returnValue = '' } }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [])

  const info = blocker.state === 'blocked' ? blocked : req
  if (!info) return null
  const finish = (leave) => {
    if (blocker.state === 'blocked') (leave ? blocker.proceed : blocker.reset)()
    if (req) {
      if (leave) { confirmed = true; window.setTimeout(() => { confirmed = false }, 0) } // covers the navigation that follows
      req.resolve(leave); request = null; emit()
    }
    setBlocked(null)
  }
  return (
    <Modal title="Leave without saving?" onClose={() => finish(false)}
      footer={(
        <>
          <button type="button" className="btn btn-primary" onClick={() => finish(false)} autoFocus>Keep editing</button>
          <button type="button" className="btn btn-danger-ghost" onClick={() => finish(true)}>Leave without saving</button>
        </>
      )}>
      <div className="leave-body">
        <div>
          <p className="leave-main">You have <strong>{info.text}</strong>.</p>
          <p className="muted">
            {info.draft
              ? 'If you leave, they are kept as a draft on this computer – you can restore them when you come back to this page.'
              : 'If you leave now, these changes are lost.'}
          </p>
        </div>
      </div>
    </Modal>
  )
}

/** Small helpers for per-page drafts kept in this browser. */
export const draftStore = {
  get(key) {
    try { return JSON.parse(localStorage.getItem(key) || 'null') } catch { return null }
  },
  set(key, value) {
    try { localStorage.setItem(key, JSON.stringify({ ...value, at: new Date().toISOString() })) } catch { /* storage full */ }
  },
  clear(key) { localStorage.removeItem(key) },
}
