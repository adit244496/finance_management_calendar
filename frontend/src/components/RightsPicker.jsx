import { Lock } from 'lucide-react'

/** Same implications as the server: edit ⇒ view, any maintenance right ⇒ view, override ⇒ schedules. */
export function expandRights(keys) {
  const out = new Set(keys)
  let grew = true
  while (grew) {
    grew = false
    for (const k of [...out]) {
      const add = []
      if (k.endsWith('.edit')) add.push(k.replace('.edit', '.view'))
      if ((k.startsWith('maintenance.') || k.startsWith('ppm_plan.')) && k !== 'maintenance.view') add.push('maintenance.view')
      if (k === 'ppm_plan.override') add.push('maintenance.schedules')
      for (const a of add) if (!out.has(a)) { out.add(a); grew = true }
    }
  }
  return out
}

/** Rights a ticked right depends on (so unticking them is blocked while it is ticked). */
const impliedBy = (value) => {
  const keep = new Set()
  for (const k of value) for (const i of expandRights([k])) if (i !== k) keep.add(i)
  return keep
}

/**
 * Grouped checkboxes for feature rights.
 *   value      Set of ticked rights
 *   fixed      Set of rights that come from elsewhere (e.g. the user's role) – shown ticked + locked
 *   mine       Set of rights the editor holds (others are disabled for non-administrators); null = all
 */
export default function RightsPicker({ catalogue, value, onChange, fixed = new Set(), mine = null, disabled = false }) {
  const needed = impliedBy(value)
  const toggle = (key, on) => {
    const next = new Set(value)
    if (on) expandRights([key]).forEach((k) => { if (!fixed.has(k)) next.add(k) })
    else next.delete(key)
    onChange(next)
  }
  const setGroup = (items, on) => {
    const editable = items.filter((i) => !fixed.has(i.key) && !(mine && !mine.has(i.key))).map((i) => i.key)
    if (on) {
      const next = new Set(value)
      editable.forEach((k) => expandRights([k]).forEach((x) => { if (!fixed.has(x)) next.add(x) }))
      onChange(next)
    } else {
      // drop the group's rights, but keep any that rights in other groups still need
      const rest = [...value].filter((k) => !editable.includes(k))
      onChange(new Set([...expandRights(rest)].filter((k) => !fixed.has(k))))
    }
  }
  return (
    <div className="rights">
      {catalogue.groups.map((g) => {
        const count = g.items.filter((i) => value.has(i.key) || fixed.has(i.key)).length
        return (
          <fieldset key={g.name} className="rights-group" disabled={disabled}>
            <legend>
              <span>{g.name}</span>
              <span className="rights-count">{count}/{g.items.length}</span>
              <span className="rights-bulk">
                <button type="button" className="link-btn" onClick={() => setGroup(g.items, true)}>All</button>
                <button type="button" className="link-btn" onClick={() => setGroup(g.items, false)}>None</button>
              </span>
            </legend>
            {g.items.map((i) => {
              const fromFixed = fixed.has(i.key)
              const notMine = mine && !mine.has(i.key)
              const locked = fromFixed || notMine || (needed.has(i.key) && value.has(i.key))
              return (
                <label key={i.key} className={`rights-item ${fromFixed ? 'is-fixed' : ''} ${notMine ? 'is-not-mine' : ''}`}
                  title={notMine ? 'You can only give rights you have yourself' : fromFixed ? 'Comes from the role' : needed.has(i.key) ? 'Needed by another ticked right' : ''}>
                  <input type="checkbox" checked={fromFixed || value.has(i.key)} disabled={locked}
                    onChange={(e) => toggle(i.key, e.target.checked)} />
                  <span>{i.label}</span>
                  {fromFixed && <span className="rights-tag">role</span>}
                  {notMine && !fromFixed && <Lock size={12} aria-hidden className="muted" />}
                </label>
              )
            })}
          </fieldset>
        )
      })}
    </div>
  )
}
