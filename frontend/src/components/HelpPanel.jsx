import { CircleHelp, X } from 'lucide-react'
import { term } from '../lib/glossary'
import { setHelp, toggleHelp, useHelp } from '../lib/help'
import { helpFor } from '../lib/pageHelp'

/** The "?" button at the top right: shows / hides all help on every page. */
export function HelpButton({ className = '' }) {
  const on = useHelp()
  const click = () => { if (!on) window.scrollTo({ top: 0, behavior: 'smooth' }); toggleHelp() }
  return (
    <button type="button" className={`${className} help-toggle ${on ? 'is-on' : ''}`} onClick={click} aria-pressed={on}
      aria-label={on ? 'Hide help' : 'Show help for this page'} title={on ? 'Hide help' : 'Show help for this page'}>
      <CircleHelp size={18} aria-hidden />
    </button>
  )
}

/** Help for the open page (steps, good-to-know points and the meaning of every short form on it). */
export default function HelpPanel({ pathname, search }) {
  const on = useHelp()
  if (!on) return null
  const h = helpFor(pathname, search)
  const words = (h.terms || []).map(term).filter(Boolean)
  return (
    <section className="help-panel no-print" aria-label={`Help – ${h.title}`}>
      <div className="help-panel-head">
        <span className="help-panel-ic"><CircleHelp size={18} aria-hidden /></span>
        <h2>Help · {h.title}</h2>
        <button type="button" className="btn btn-sm btn-ghost" onClick={() => setHelp(false)}><X size={15} aria-hidden /> Hide help</button>
      </div>
      <div className="help-panel-cols">
        <div>
          <h3>How to use this page</h3>
          <ol>{h.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
        </div>
        {h.more?.length > 0 && (
          <div>
            <h3>Good to know</h3>
            <ul>{h.more.map((s, i) => <li key={i}>{s}</li>)}</ul>
          </div>
        )}
      </div>
      {words.length > 0 && (
        <div className="help-words">
          <h3>Words on this page</h3>
          <dl>{words.map((w) => <div key={w.label}><dt>{w.label}</dt><dd>{w.text}</dd></div>)}</dl>
          <p className="muted small">The small <b>?</b> marks next to column names show the same meanings where they are used.</p>
        </div>
      )}
    </section>
  )
}
