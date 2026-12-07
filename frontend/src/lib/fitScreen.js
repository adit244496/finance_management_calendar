/**
 * Fit to screen on scaled displays.
 *
 * A 1920-px laptop at Windows scaling 150% (or browser zoom 150%) gives the page only 1280 CSS px, so the
 * app draws everything 1.5x and hides the header subtitle and the date button. On such screens the page is
 * zoomed out so it is laid out at DESIGN_WIDTH CSS px, the same as 1920 px at 125%.
 *
 * Only on desktops (mouse) whose real width is at least MIN_PHYSICAL px. Phones, tablets, ordinary laptops
 * at 100% and 4K screens at 200% are not touched. Each user can switch it off per browser ("Larger" in the
 * account menu, saved as fm_screen=large).
 *
 * CSS zoom does not change media queries, so the stylesheet turns the few desktop breakpoints that could
 * still fire (max-width 1280 / 1200 px) off under the `fit-zoom` class. Code that places popups from
 * getBoundingClientRect divides by pageZoom().
 */
const KEY = 'fm_screen'
const DESIGN_WIDTH = 1536
const MIN_ZOOM = 0.75      // never smaller than this (window widths below 1152 CSS px are left alone)
const MIN_PHYSICAL = 1700  // real screen pixels needed for the smaller layout to stay readable
const listeners = new Set()

export const screenMode = () => (localStorage.getItem(KEY) === 'large' ? 'large' : 'fit')

/** True when this screen is a scaled desktop display where fit to screen applies. */
export function fitPossible() {
  const w = window.innerWidth
  const fine = window.matchMedia?.('(pointer: fine)').matches
  return !!fine && w < DESIGN_WIDTH && w >= DESIGN_WIDTH * MIN_ZOOM && w * (window.devicePixelRatio || 1) >= MIN_PHYSICAL
}

/** Current page zoom (1 when not zoomed). */
export const pageZoom = () => {
  const root = document.documentElement
  return root.currentCSSZoom || parseFloat(root.style.zoom) || 1
}

export function applyFit() {
  const root = document.documentElement
  const z = fitPossible() && screenMode() === 'fit' ? window.innerWidth / DESIGN_WIDTH : 1
  root.style.zoom = z === 1 ? '' : String(Math.round(z * 1000) / 1000)
  root.classList.toggle('fit-zoom', z !== 1)
  listeners.forEach((fn) => fn())
}

export function setScreenMode(mode) {
  if (mode === 'large') localStorage.setItem(KEY, 'large')
  else localStorage.removeItem(KEY)
  applyFit()
}

/** Re-run fn whenever the fit changes (window resized, browser zoom changed, mode switched). */
export function onFitChange(fn) {
  listeners.add(fn)
  return () => { listeners.delete(fn) }
}

let started = false
export function startFit() {
  if (started || typeof window === 'undefined') return
  started = true
  applyFit()
  window.addEventListener('resize', applyFit) // also fires when the browser zoom or display scaling changes
}
