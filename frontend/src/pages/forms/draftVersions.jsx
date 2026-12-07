import { useCallback, useState } from 'react'
import { Alert } from '../../components/ui'
import { fmtDate, fmtDateTime } from '../../lib/format'

/**
 * Two people, one day: every saved day has a version number, and a save tells the server which version the
 * typed figures started from. If someone else saved the day in between, the server refuses (nothing is
 * overwritten silently).
 *
 * A draft restored after a reload must keep the version it STARTED from - not the latest one - otherwise its
 * save would replace the other person's figures without any warning. This hook remembers those versions,
 * finds the restored days that someone saved after the draft was made, and lets the user decide:
 * keep their own figures (replace) or take the saved ones.
 *
 * metaOf(date) → { version, saved_by, saved_at } of the day as loaded now.
 */
export function useDraftVersions(metaOf) {
  const [base, setBase] = useState({})    // date → version the restored figures started from
  const [clash, setClash] = useState([])  // restored dates saved by someone else after the draft
  const current = (d) => metaOf(d)?.version ?? null
  /** Version to send with a save (and to store in the draft). */
  const versionOf = (d) => (Object.prototype.hasOwnProperty.call(base, d) ? base[d] : current(d))
  const reset = useCallback(() => { setBase({}); setClash([]) }, [])
  /** After restoring a draft for `days`. Drafts made before this feature have no versions: nothing to compare. */
  const restored = (draft, days) => {
    const v = draft?.versions || {}
    const has = days.filter((d) => Object.prototype.hasOwnProperty.call(v, d))
    setBase(Object.fromEntries(has.map((d) => [d, v[d] ?? null])))
    setClash(has.filter((d) => (v[d] ?? null) !== current(d)))
  }
  /** Keep my figures: save over the newer version on purpose. */
  const keepMine = () => {
    setBase((b) => ({ ...b, ...Object.fromEntries(clash.map((d) => [d, current(d)])) }))
    setClash([])
  }
  /** Take theirs: forget the clashing days (the caller resets their boxes). Returns those days. */
  const takeTheirs = () => {
    const days = clash
    setBase((b) => Object.fromEntries(Object.entries(b).filter(([d]) => !days.includes(d))))
    setClash([])
    return days
  }
  return { versionOf, reset, restored, clash, keepMine, takeTheirs }
}

/** Warning shown while restored days clash with a newer save. */
export function DraftClash({ clash, metaOf, onKeepMine, onTakeTheirs }) {
  if (!clash.length) return null
  return (
    <Alert type="warning">
      <div className="draft-clash">
        <div>
          <strong>Saved by someone else after your draft</strong> – check before saving:
          <ul>
            {clash.map((d) => {
              const m = metaOf(d) || {}
              return <li key={d}>{fmtDate(d, { weekday: 'short', day: 'numeric', month: 'short' })}: saved by <strong>{m.saved_by || 'another user'}</strong>{m.saved_at ? ` on ${fmtDateTime(m.saved_at)}` : ''}</li>
            })}
          </ul>
          Saving now would replace their figures for {clash.length === 1 ? 'this day' : 'these days'}.
        </div>
        <div className="draft-clash-actions">
          <button type="button" className="btn btn-sm" onClick={onTakeTheirs}>Use their figures</button>
          <button type="button" className="btn btn-sm btn-primary" onClick={onKeepMine}>Keep mine (replace)</button>
        </div>
      </div>
    </Alert>
  )
}
