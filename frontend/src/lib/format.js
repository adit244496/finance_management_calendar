export const FORMS = ['footfall', 'manpower', 'equipment']
export const FORM_META = {
  footfall: { title: 'Mall Footfall & Parking Collection', short: 'Footfall', abbr: 'FF' },
  manpower: { title: 'Outsourced Manpower', short: 'Manpower', abbr: 'MP' },
  equipment: { title: 'Equipment Status', short: 'Equipment', abbr: 'EQ' },
}

const pad = (n) => String(n).padStart(2, '0')
export const toISO = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
export const fromISO = (s) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d) }
export const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x }
export const addDaysISO = (s, n) => toISO(addDays(fromISO(s), n))
export const todayISO = () => toISO(new Date())
export const startOfWeek = (d) => addDays(d, -((d.getDay() + 6) % 7)) // Monday
export const startOfMonthISO = (s = todayISO()) => `${s.slice(0, 7)}-01`

export const fmtDate = (s, opts = { day: 'numeric', month: 'short', year: 'numeric' }) =>
  s ? fromISO(s.slice(0, 10)).toLocaleDateString('en-IN', opts) : '—'
export const fmtDay = (s) => fmtDate(s, { day: 'numeric', month: 'short' })
export const fmtLongDate = (s) =>
  fromISO(s).toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
export const fmtDateTime = (s) =>
  s ? new Date(s.endsWith('Z') ? s : `${s}Z`).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '—'

/** For server-local timestamps (schedules, email history) – no UTC conversion. */
export const fmtLocalDateTime = (s) => {
  if (!s) return '—'
  const [d, t = '00:00'] = s.split('T')
  const [y, mo, da] = d.split('-').map(Number)
  const [h, mi] = t.split(':').map(Number)
  return new Date(y, mo - 1, da, h, mi).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
}

export const fmtNum = (v, digits = 0) =>
  v == null || Number.isNaN(v) ? '—' : new Intl.NumberFormat('en-IN', { maximumFractionDigits: digits }).format(v)
export const fmtINR = (v, digits = 0) => (v == null ? '—' : `₹${fmtNum(v, digits)}`)
export const fmtPct = (v) => (v == null ? '—' : `${Number(v).toFixed(1)}%`)
export const fmtCompact = (v) =>
  v == null ? '—' : new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 }).format(v)

export const n0 = (v) => { const x = Number(v); return Number.isFinite(x) ? x : 0 }
const ratio = (a, b) => (b ? Math.round((a / b) * 100) / 100 : null)

/** Same formulas as backend models.footfall_metrics */
export function footfallMetrics(v) {
  const tv = n0(v.tw_nos) + n0(v.fw_nos)
  const tc = Math.round((n0(v.tw_collection) + n0(v.fw_collection)) * 100) / 100
  const tf = n0(v.tw_free) + n0(v.fw_free)
  const ff = n0(v.mall_ff)
  return {
    total_vehicles: tv, total_collection: tc, total_free: tf,
    ff_to_collection: ratio(ff, tc),
    ff_to_vehicle: ratio(ff, tv),
    tw_to_fw: ratio(n0(v.tw_nos), n0(v.fw_nos)),
    ff_to_inox: ratio(ff, n0(v.inox_ff)),
    inox_collection_impact: ff ? Math.round((tc * n0(v.inox_ff) / ff) * 100) / 100 : null,
  }
}

export function downloadCSV(filename, header, rows) {
  const esc = (v) => {
    const s = v == null ? '' : String(v)
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  const csv = [header, ...rows].map((r) => r.map(esc).join(',')).join('\r\n')
  const blob = new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  URL.revokeObjectURL(a.href)
}

/** Group rows (already sorted by category) for rowSpan rendering. */
export function groupByCategory(rows) {
  const groups = []
  for (const r of rows) {
    const last = groups[groups.length - 1]
    if (last && last.category === r.category) last.rows.push(r)
    else groups.push({ category: r.category, rows: [r] })
  }
  return groups
}
