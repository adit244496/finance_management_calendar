/**
 * Phones: list tables (users, jobs, compliance records, audit …) are shown as stacked cards - one card per row with
 * "column: value" lines - instead of a table that has to be scrolled sideways. This marks such tables with
 * the class "stack" and gives every cell its column name (data-label); the layout itself is CSS
 * (styles-deck.css, narrow screens only). Grids that only make sense as a grid - entry sheets, period
 * reports, heatmaps, the permissions matrix, the PPM planner - keep their columns and scroll sideways.
 */
const KEEP_GRID = ['sheet-table', 'heatmap', 'roles-table', 'proj-status', 'guide-cols', 'cx-table', 'cx-notes-table', 'paper-table', 'no-stack']

function label(table) {
  const head = table.tHead?.rows[table.tHead.rows.length - 1]
  if (!head) return
  const names = []
  for (const th of head.cells) {
    const text = th.textContent.trim()
    for (let k = 0; k < (th.colSpan || 1); k++) names.push(text)
  }
  for (const body of [...table.tBodies, ...(table.tFoot ? [table.tFoot] : [])]) {
    for (const row of body.rows) {
      let col = 0
      for (const cell of row.cells) {
        const name = cell.colSpan > 1 && row.cells.length === 1 ? '' : names[col] || ''
        if (cell.dataset.label !== name) cell.dataset.label = name
        col += cell.colSpan || 1
      }
    }
  }
}

function scan(root) {
  for (const table of root.querySelectorAll('table.table')) {
    if (KEEP_GRID.some((c) => table.classList.contains(c)) || !table.tHead) continue
    if (!table.classList.contains('stack')) table.classList.add('stack')
    label(table)
  }
}

/** Keep tables under `root` labelled as pages render and update. Returns a stop function. */
export function watchTables(root) {
  if (!root || typeof MutationObserver === 'undefined') return () => {}
  let frame = 0
  const run = () => { frame = 0; scan(root) }
  const obs = new MutationObserver(() => { if (!frame) frame = requestAnimationFrame(run) })
  obs.observe(root, { childList: true, subtree: true })
  run()
  return () => { obs.disconnect(); if (frame) cancelAnimationFrame(frame) }
}
