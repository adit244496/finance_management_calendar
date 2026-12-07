import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Bell, CheckCheck } from 'lucide-react'
import { api } from '../lib/api'
import { fmtDateTime } from '../lib/format'

/** Bell in the top bar: in-app notifications (licence / compliance reminders, missed / half-filled entry alerts …). */
export default function NotificationBell() {
  const nav = useNavigate()
  const [data, setData] = useState({ unread: 0, items: [] })
  const [open, setOpen] = useState(false)
  const [prefs, setPrefs] = useState(null) // {reminder_digest, email}
  const ref = useRef(null)
  const load = useCallback(() => api('/notifications').then(setData).catch(() => {}), [])

  useEffect(() => {
    load()
    const t = window.setInterval(() => { if (!document.hidden) load() }, 60000) // new reminders arrive by themselves
    return () => window.clearInterval(t)
  }, [load])
  useEffect(() => {
    if (!open) return undefined
    const away = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false)
    const esc = (e) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) }
  }, [open])

  useEffect(() => { if (open && !prefs) api('/notifications/settings').then(setPrefs).catch(() => {}) }, [open, prefs])
  const setDigest = async (on) => {
    try { setPrefs(await api('/notifications/settings', { method: 'PUT', body: { reminder_digest: on } })) } catch { /* keep the old choice */ }
  }
  const read = async (body) => { await api('/notifications/read', { method: 'POST', body }).catch(() => {}); load() }
  const pick = (n) => {
    if (!n.read) read({ ids: [n.id] })
    setOpen(false)
    if (n.link) nav(n.link)
  }

  return (
    <div className="bell" ref={ref}>
      <button type="button" className="icon-btn bell-btn" onClick={() => { setOpen((o) => !o); if (!open) load() }}
        aria-label={`Notifications${data.unread ? ` (${data.unread} unread)` : ''}`} aria-expanded={open}>
        <Bell size={18} />
        {data.unread > 0 && <span className="bell-count">{data.unread > 99 ? '99+' : data.unread}</span>}
      </button>
      {open && (
        <div className="bell-pop" role="dialog" aria-label="Notifications">
          <div className="bell-head">
            <strong>Notifications</strong>
            {data.unread > 0 && <button type="button" className="btn btn-sm btn-ghost" onClick={() => read({ all: true })}><CheckCheck size={14} /> Mark all read</button>}
          </div>
          <div className="bell-list">
            {data.items.map((n) => (
              <button key={n.id} type="button" className={`bell-item ${n.read ? '' : 'is-unread'}`} onClick={() => pick(n)}>
                <span className="bell-title">{n.title}</span>
                {n.body && <span className="bell-body">{n.body.split('\n')[0]}</span>}
                <span className="bell-time">{fmtDateTime(n.created_at)}</span>
              </button>
            ))}
            {!data.items.length && <div className="muted bell-empty">No notifications yet. Compliance reminders and missed-entry alerts appear here.</div>}
          </div>
          {prefs && (
            <div className="bell-foot">
              <span className="muted small">Compliance reminder emails{prefs.email ? ` to ${prefs.email}` : ' – no email address on your user'}:</span>
              <label className="check"><input type="radio" name="digest" checked={!prefs.reminder_digest} onChange={() => setDigest(false)} /> each one</label>
              <label className="check"><input type="radio" name="digest" checked={prefs.reminder_digest} onChange={() => setDigest(true)} /> one email a day</label>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
