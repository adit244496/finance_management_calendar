import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'
import { Eye, EyeOff, Info, X } from 'lucide-react'
import { pageZoom } from '../lib/fitScreen'
import { GLOSSARY } from '../lib/glossary'
import { useHelp } from '../lib/help'

/**
 * Small "?" next to a short form (G, U/S, PPM …), shown only in help mode (the "?" button at the top right).
 * Hover, tap or click shows what it means.
 * `k` is a GLOSSARY key; `text` overrides it. The popup is drawn on the page body so scrolling
 * tables do not cut it off.
 */
export function Tip({ k, text }) {
  const body = text || GLOSSARY[k]
  const ref = useRef(null)
  const [pos, setPos] = useState(null)
  const helpMode = useHelp()
  useEffect(() => { if (!helpMode) setPos(null) }, [helpMode])
  useEffect(() => {
    if (!pos) return undefined
    const off = () => setPos(null)
    const outside = (e) => { if (!ref.current?.contains(e.target)) off() }
    window.addEventListener('scroll', off, true)
    window.addEventListener('resize', off)
    document.addEventListener('pointerdown', outside)
    return () => { window.removeEventListener('scroll', off, true); window.removeEventListener('resize', off); document.removeEventListener('pointerdown', outside) }
  }, [pos])
  if (!body || !helpMode) return null
  const show = () => {
    const r = ref.current.getBoundingClientRect()
    const z = pageZoom() // positions are set in page px; the rectangle is measured on screen
    const x = Math.min(Math.max((r.left + r.width / 2) / z, 130), window.innerWidth / z - 130)
    setPos({ x, y: r.bottom / z + 6 })
  }
  return (
    <>
      <button type="button" ref={ref} className="tip-btn no-print" tabIndex={-1} aria-label={body}
        onPointerEnter={(e) => e.pointerType === 'mouse' && show()} onPointerLeave={(e) => e.pointerType === 'mouse' && setPos(null)}
        onClick={(e) => { e.stopPropagation(); e.preventDefault(); if (pos) setPos(null); else show() }}>?</button>
      {pos && createPortal(<span className="tip-pop" role="tooltip" style={{ left: pos.x, top: pos.y }}>{body}</span>, document.body)}
    </>
  )
}

/**
 * Small "i" button that is always shown (not only in help mode). Click / tap shows `text`, or `lines`
 * one per line, in a popup drawn on the page body (scrolling tables do not cut it off). Click again,
 * click elsewhere or scroll closes it. `label` is read out by screen readers.
 */
export function InfoTip({ text, lines, heading, label }) {
  const ref = useRef(null)
  const popRef = useRef(null)
  const [pos, setPos] = useState(null)
  useEffect(() => {
    if (!pos) return undefined
    const off = () => setPos(null)
    const outside = (e) => { if (!ref.current?.contains(e.target) && !popRef.current?.contains(e.target)) off() }
    const esc = (e) => { if (e.key === 'Escape') off() }
    const scrolled = (e) => { if (!popRef.current?.contains(e.target)) off() } // scrolling the list itself keeps it open
    window.addEventListener('scroll', scrolled, true)
    window.addEventListener('resize', off)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', esc)
    return () => {
      window.removeEventListener('scroll', scrolled, true); window.removeEventListener('resize', off)
      document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', esc)
    }
  }, [pos])
  if (!text && !lines?.length) return null
  const show = () => {
    const r = ref.current.getBoundingClientRect()
    const z = pageZoom()
    const x = Math.min(Math.max((r.left + r.width / 2) / z, 170), window.innerWidth / z - 170)
    const below = window.innerHeight / z - r.bottom / z - 14
    const above = r.top / z - 14
    // long lists: open on the side with more room and scroll inside
    setPos(below >= 220 || below >= above ? { x, y: r.bottom / z + 6, max: below } : { x, bottom: window.innerHeight / z - r.top / z + 6, max: above })
  }
  return (
    <>
      <button type="button" ref={ref} className="info-btn no-print" aria-label={label || text || heading} aria-expanded={!!pos}
        onClick={(e) => { e.stopPropagation(); e.preventDefault(); if (pos) setPos(null); else show() }}>
        <Info size={11} strokeWidth={2.6} aria-hidden />
      </button>
      {pos && createPortal(
        <span ref={popRef} className="tip-pop info-pop" role="tooltip"
          style={{ left: pos.x, top: pos.y, bottom: pos.bottom, maxHeight: Math.max(120, pos.max) }}>
          {heading && <span className="info-pop-head">{heading}</span>}
          {text && <span className="info-pop-line">{text}</span>}
          {(lines || []).map((l, i) => <span key={i} className="info-pop-line">{l}</span>)}
        </span>, document.body)}
    </>
  )
}

/** "i" listing the units of one equipment with their actual names (PPM schedule Title), one unit per line. */
export function UnitsInfo({ item, units }) {
  if (!units?.some((u) => u.title)) return null
  const lines = units.map((u) => `${u.mall ? `${u.mall} · ` : ''}${u.name} – ${u.title || 'name not entered'}`)
  return <InfoTip heading={`${item} – actual names`} lines={lines} label={`Actual names of ${item}`} />
}

export function Spinner({ label = 'Loading…' }) {
  return <div className="spinner-wrap"><span className="spinner" aria-hidden /> {label}</div>
}

export function Alert({ type = 'info', children }) {
  return (
    <div className={`alert alert-${type}`} role={type === 'error' ? 'alert' : 'status'}>
      <div className="alert-body">{children}</div>
    </div>
  )
}

export function ErrorBox({ error, onRetry }) {
  if (!error) return null
  return (
    <Alert type="error">
      <span>{error.message || String(error)}</span>
      {onRetry && <button className="btn btn-sm" onClick={onRetry}>Retry</button>}
    </Alert>
  )
}

export function Empty({ title, children, icon: Icon }) {
  return (
    <div className="empty">
      {Icon && <div className="empty-icon"><Icon size={26} /></div>}
      <div className="empty-title">{title}</div>
      {children && <div className="muted">{children}</div>}
    </div>
  )
}

/** Where the page title goes: the start of the status line (set by Layout). undefined = no Layout (old header row). */
export const HeaderSlot = createContext(undefined)

export function PageHeader({ title, subtitle, children, eyebrow }) {
  const slot = useContext(HeaderSlot)
  if (slot !== undefined) {
    // Title (and the page's buttons) on the status line; the description is kept only as the title's hover text.
    // The status line is not printed, so a print-only copy of the title stays on the page.
    if (!slot) return null
    return (
      <>
        <h1 className="print-only print-page-title">{title}</h1>
        {createPortal(
          <div className="bar-title">
            <h1 title={typeof subtitle === 'string' ? subtitle : undefined}>{title}</h1>
            {children && <div className="page-actions bar-actions">{children}</div>}
          </div>, slot)}
      </>
    )
  }
  return (
    // One compact row: section · title │ description (shortened with … when space runs out; full text on hover) · actions
    <div className="page-header">
      <div className="page-title" title={typeof subtitle === 'string' ? subtitle : undefined}>
        {eyebrow && <span className="eyebrow">{eyebrow}</span>}
        <h1>{title}</h1>
        {subtitle && <span className="page-sub">{subtitle}</span>}
      </div>
      {children && <div className="page-actions">{children}</div>}
    </div>
  )
}

export function Modal({ title, onClose, children, footer, wide }) {
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? 'modal-wide' : ''}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  )
}

/** Password box with an eye button to show / hide what was typed. */
export function PasswordInput({ className = '', ...props }) {
  const [shown, setShown] = useState(false)
  return (
    <span className={`pw-wrap ${className}`}>
      <input {...props} type={shown ? 'text' : 'password'} />
      <button type="button" className="pw-eye" onClick={() => setShown((v) => !v)} aria-pressed={shown}
        aria-label={shown ? 'Hide password' : 'Show password'} title={shown ? 'Hide password' : 'Show password'}>
        {shown ? <EyeOff size={17} aria-hidden /> : <Eye size={17} aria-hidden />}
      </button>
    </span>
  )
}

export function Field({ label, hint, children, className = '' }) {
  return (
    <label className={`field ${className}`}>
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  )
}

/** Compact KPI card: a label and a value. `status` (good | warning | critical) colours the value;
 *  `hint` is shown on hover. `to` makes the card a link to the filtered report / list behind the number
 *  (`onClick` runs first, e.g. to pick the project); `onClick` alone filters the page it is on, and `active`
 *  marks the card whose filter is showing. */
export function Kpi({ label, value, status, hint, to, onClick, active }) {
  const cls = `kpi ${status ? `kpi-${status}` : ''}${to || onClick ? ' kpi-link' : ''}${active ? ' is-active' : ''}`
  const body = (
    <>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value ?? '—'}</div>
    </>
  )
  if (to) return <Link to={to} className={cls} onClick={onClick} title={`${hint ? `${hint} · ` : ''}Click to see these records`}>{body}</Link>
  if (onClick) {
    return (
      <button type="button" className={cls} onClick={onClick} aria-pressed={!!active}
        title={`${hint ? `${hint} · ` : ''}${active ? 'Click again to show everything' : 'Click to show only these'}`}>{body}</button>
    )
  }
  return <div className={cls} title={hint}>{body}</div>
}

/** Numeric input that keeps the raw string while typing. */
export function NumInput({ value, onChange, disabled, step = 1, invalid, warn, ...rest }) {
  return (
    <input
      type="number" inputMode={step === 1 ? 'numeric' : 'decimal'} min="0" step={step}
      className={`num-input ${invalid ? 'invalid' : ''} ${warn && !invalid ? 'warn' : ''}`}
      value={value ?? ''} disabled={disabled}
      onFocus={(e) => e.target.select()}
      onWheel={(e) => e.currentTarget.blur()}
      onChange={(e) => onChange(e.target.value)}
      {...rest}
    />
  )
}


/** Small horizontal meter (0-100). */
export function Meter({ value, tone }) {
  const v = Math.max(0, Math.min(100, value ?? 0))
  return <div className={`meter ${tone ? `meter-${tone}` : ''}`} role="img" aria-label={`${Math.round(v)}%`}><span style={{ width: `${v}%` }} /></div>
}
