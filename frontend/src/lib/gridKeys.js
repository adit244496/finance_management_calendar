/**
 * Excel-style keyboard movement for entry tables (attach as onKeyDown on a table or a wrapper).
 *
 *   Enter / Shift+Enter   next / previous row, same column (single-row sheets: next / previous cell)
 *   Arrow Up / Down       previous / next row, same column (number boxes no longer spin)
 *   Arrow Left / Right    previous / next box in the row (text boxes: only at the start / end of the text)
 *   Tab                   unchanged (browser default: next box)
 *
 * "Column" is the position of the box among the editable boxes of its row, so category cells with
 * rowSpan and read-only columns do not upset the movement.
 */
const EDITABLE = 'input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not(:disabled), select:not(:disabled), textarea:not(:disabled)'

const boxesOf = (tr) => [...tr.querySelectorAll(EDITABLE)].filter((el) => el.offsetParent !== null)

function focusBox(el) {
  el.focus()
  if (typeof el.select === 'function' && el.tagName === 'INPUT' && el.type !== 'date') el.select()
}

export function gridKeyDown(e) {
  const el = e.target
  if (!(el instanceof HTMLElement) || !el.matches(EDITABLE) || e.altKey || e.ctrlKey || e.metaKey) return
  const { key } = e
  if (!['Enter', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(key)) return
  if (el.tagName === 'TEXTAREA' && key !== 'Enter') return
  if (el.tagName === 'TEXTAREA' && key === 'Enter' && !e.shiftKey) return // new line in notes
  if (el.tagName === 'SELECT' && (key === 'ArrowUp' || key === 'ArrowDown')) return // keep option picking
  if (el.type === 'date' && key !== 'Enter') return // arrows edit the date parts
  const tr = el.closest('tr')
  const table = el.closest('table')
  if (!tr || !table) return

  if ((key === 'ArrowLeft' || key === 'ArrowRight') && el.type === 'text') {
    const atStart = el.selectionStart === 0 && el.selectionEnd === 0
    const atEnd = el.selectionStart === el.value.length
    if ((key === 'ArrowLeft' && !atStart) || (key === 'ArrowRight' && !atEnd)) return
  }

  const rows = [...table.querySelectorAll('tbody tr')].filter((r) => boxesOf(r).length)
  const ri = rows.indexOf(tr)
  const here = boxesOf(tr)
  const ci = here.indexOf(el)
  let target = null
  if (key === 'Enter' || key === 'ArrowUp' || key === 'ArrowDown') {
    const step = key === 'ArrowUp' || (key === 'Enter' && e.shiftKey) ? -1 : 1
    const r = rows[ri + step]
    if (r) {
      const boxes = boxesOf(r)
      target = boxes[Math.min(ci, boxes.length - 1)]
    } else if (key === 'Enter' && rows.length === 1) {
      target = here[ci + step] // one-row sheet (e.g. footfall): Enter walks along the row
    }
    e.preventDefault() // Enter must never submit the form from inside the grid
  } else {
    target = here[ci + (key === 'ArrowLeft' ? -1 : 1)]
    if (target) e.preventDefault()
  }
  if (target) {
    if (key.startsWith('Arrow') && key !== 'ArrowLeft' && key !== 'ArrowRight') e.preventDefault()
    focusBox(target)
  }
}
