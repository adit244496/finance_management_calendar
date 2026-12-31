import { Lock } from 'lucide-react'

/** Same implications as the server: edit ⇒ view, any maintenance right ⇒ view, override ⇒ schedules,
 *  delete compliance records ⇒ manage + view compliance. */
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
      if (k === 'renewals.delete') add.push('renewals.manage', 'renewals.view')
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
 *   removed / onRemovedChange   optional: rights of `fixed` taken away from this user only. When given,
 *              fixed rights can be unticked (rights that need them go too) and ticked again.
 * Rights marked admin_only in the catalogue are locked for non-administrators (mine !== null).
 */
export default function RightsPicker({ catalogue, value, onChange, fixed = new Set(), mine = null, disabled = false,
  removed = null, onRemovedChange = null }) {
  const needed = impliedBy(value)
  const canRemove = !!onRemovedChange
  const gone = removed || new Set()
  const adminOnly = new Set(mine ? catalogue.groups.flatMap((g) => g.items.filter((i) => i.admin_only).map((i) => i.key)) : [])
  // rights (fixed or extra) that need `key`, so they go when it is taken away
  const dependants = (key, pool) => [...pool].filter((k) => k !== key && expandRights([k]).has(key))
  const toggle = (key, on) => {
    if (canRemove && fixed.has(key)) {
      const nextGone = new Set(gone)
      if (on) expandRights([key]).forEach((k) => nextGone.delete(k))
      else {
        nextGone.add(key)
        dependants(key, fixed).forEach((k) => nextGone.add(k))
        const nextVal = new Set(value)
        dependants(key, value).forEach((k) => nextVal.delete(k))
        if (nextVal.size !== value.size) onChange(nextVal)
      }
      onRemovedChange(nextGone)
      return
    }
    const next = new Set(value)
    if (on) {
      expandRights([key]).forEach((k) => { if (!fixed.has(k)) next.add(k) })
      if (canRemove && [...expandRights([key])].some((k) => gone.has(k))) {
        const nextGone = new Set(gone)
        expandRights([key]).forEach((k) => nextGone.delete(k))
        onRemovedChange(nextGone)
      }
    } else next.delete(key)
    onChange(next)
  }
  const setGroup = (items, on) => {
    const editable = items.filter((i) => !fixed.has(i.key) && !(mine && !mine.has(i.key)) && !adminOnly.has(i.key)).map((i) => i.key)
    const fixedHere = canRemove ? items.filter((i) => fixed.has(i.key) && !adminOnly.has(i.key)).map((i) => i.key) : []
    if (on) {
      const next = new Set(value)
      editable.forEach((k) => expandRights([k]).forEach((x) => { if (!fixed.has(x)) next.add(x) }))
      onChange(next)
      if (fixedHere.length) {
        const nextGone = new Set(gone)
        fixedHere.forEach((k) => expandRights([k]).forEach((x) => nextGone.delete(x)))
        onRemovedChange(nextGone)
      }
    } else {
      // drop the group's rights, but keep any that rights in other groups still need
      const rest = [...value].filter((k) => !editable.includes(k))
      onChange(new Set([...expandRights(rest)].filter((k) => !fixed.has(k))))
      if (fixedHere.length) {
        const nextGone = new Set(gone)
        fixedHere.forEach((k) => { nextGone.add(k); dependants(k, fixed).forEach((x) => nextGone.add(x)) })
        onRemovedChange(nextGone)
      }
    }
  }
  return (
    <div className="rights">
      {catalogue.groups.map((g) => {
        const count = g.items.filter((i) => value.has(i.key) || (fixed.has(i.key) && !gone.has(i.key))).length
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
              const isGone = fromFixed && gone.has(i.key)
              const notMine = mine && !mine.has(i.key)
              const onlyAdmin = adminOnly.has(i.key)
              const locked = onlyAdmin || (fromFixed ? !canRemove : notMine || (needed.has(i.key) && value.has(i.key)))
              return (
                <label key={i.key} className={`rights-item ${fromFixed ? 'is-fixed' : ''} ${isGone ? 'is-removed' : ''} ${notMine || onlyAdmin ? 'is-not-mine' : ''}`}
                  title={onlyAdmin ? 'Only an administrator can give or take away this right'
                    : fromFixed ? (canRemove ? (isGone ? 'Comes from the role – taken away from this user only. Tick to give it back' : 'Comes from the role – untick to take it away from this user only') : 'Comes from the role')
                      : notMine ? 'You can only give rights you have yourself' : needed.has(i.key) ? 'Needed by another ticked right' : ''}>
                  <input type="checkbox" checked={(fromFixed && !isGone) || value.has(i.key)} disabled={locked}
                    onChange={(e) => toggle(i.key, e.target.checked)} />
                  <span>{i.label}</span>
                  {fromFixed && <span className="rights-tag">{isGone ? 'removed' : 'role'}</span>}
                  {(onlyAdmin || (notMine && !fromFixed)) && <Lock size={12} aria-hidden className="muted" />}
                </label>
              )
            })}
          </fieldset>
        )
      })}
    </div>
  )
}
