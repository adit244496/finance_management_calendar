import { FREQUENCIES } from './maintenance'

/** Pure helpers of the PPM year planner, shared by the desktop grid (PpmPlanner) and the phone cards (PlannerPhone). */
export const FREQ_LABEL = Object.fromEntries(FREQUENCIES)
export const PERIOD_MONTHS = { monthly: 1, quarterly: 3, half_yearly: 6, yearly: 12 }
export const PERIOD_WORD = { monthly: 'month', quarterly: 'quarter', half_yearly: 'half-year', yearly: 'year' }
export const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

export const pad = (n) => String(n).padStart(2, '0')
export const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
export const parse = (s) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d) }
export const fyOf = (s) => (Number(s.slice(5, 7)) >= 4 ? Number(s.slice(0, 4)) : Number(s.slice(0, 4)) - 1)
export const monthIdx = (s) => (Number(s.slice(5, 7)) + 8) % 12 // April = 0
/** Index of the period (within the FY) that contains date s. */
export const periodOf = (freq, s) => Math.floor(monthIdx(s) / PERIOD_MONTHS[freq])
/** [startISO, endISO] of period p of the FY. */
export function periodRange(fy, freq, p) {
  const len = PERIOD_MONTHS[freq]
  const start = new Date(fy, 3 + p * len, 1)
  const end = new Date(fy, 3 + (p + 1) * len, 0)
  return [iso(start), iso(end)]
}
export const periodLabel = (fy, freq, p) => {
  const [a, b] = periodRange(fy, freq, p).map(parse)
  return freq === 'monthly' ? `${MON[a.getMonth()]} ${a.getFullYear()}` : `${MON[a.getMonth()]}–${MON[b.getMonth()]} ${b.getFullYear()}`
}

/** Plan state of one row: original from the server, or the user's draft. */
export function rowState(row, draft) {
  if (draft) return draft
  const s = row.schedule
  if (!s) return { frequency: row.asset.no_ppm ? 'none' : '', weeks: [], assigned_user_id: null }
  const closed = new Set(row.cells.filter((c) => c.id && (c.s === 'done' || c.s === 'cancelled')).map((c) => c.w))
  // An unplanned year shows its automatic dates as the starting point for planning.
  const weeks = s.planned ? row.plan_weeks : s.frequency === 'weekly' ? [] : row.cells.filter((c) => !closed.has(c.w)).map((c) => c.w)
  return { frequency: s.frequency, weeks, assigned_user_id: s.assigned_user_id }
}

/** Period bookkeeping for a row in edit mode. */
export function analyse(row, st, data) {
  const { frequency: f } = st
  if (!f || f === 'weekly' || f === 'none') return null
  const fy = data.fy
  const n = 12 / PERIOD_MONTHS[f]
  const weekStart = (w) => data.weeks[w - 1].start
  let from = row.schedule?.start_date
  if (!row.schedule) {
    const [fs, fe] = [`${fy}-04-01`, `${fy + 1}-03-31`]
    from = data.today <= fs || data.today > fe ? fs : periodRange(fy, f, periodOf(f, data.today))[0]
  }
  const closed = new Map()
  row.cells.forEach((c) => { if (c.id && (c.s === 'done' || c.s === 'cancelled')) closed.set(periodOf(f, c.p < `${fy}-04-01` ? `${fy}-04-01` : c.p), c.w) })
  const ticks = new Map()
  st.weeks.forEach((w) => { const p = periodOf(f, weekStart(w)); ticks.set(p, [...(ticks.get(p) || []), w]) })
  const required = []
  for (let p = 0; p < n; p++) if (periodRange(fy, f, p)[1] >= from) required.push(p)
  const ok = required.filter((p) => closed.has(p) || (ticks.get(p) || []).length === 1).length
  const missing = required.filter((p) => !closed.has(p) && !(ticks.get(p) || []).length)
  return { n, from, closed, ticks, required, ok, missing, firstPeriodStart: from }
}


/** A job belongs to a window if its own window (start of period / planned Monday .. due Sunday) overlaps it. */
export const inWindow = (c, [a, b]) => (c.p || c.a || c.d) <= b && c.d >= a

export const STATUS_CLS = { done: 'pp-done', overdue: 'pp-overdue', due: 'pp-due', upcoming: 'pp-upcoming', cancelled: 'pp-cancelled' }
export const STATUS_TEXT = { done: 'Done', overdue: 'Overdue', due: 'Due this week', upcoming: 'Scheduled', cancelled: 'Skipped' }

