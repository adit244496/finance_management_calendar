import { useSyncExternalStore } from 'react'

/**
 * Help mode – the "?" button at the top right of the app.
 * Off (the default) is the clean page; on shows the help panel for the page and the small "?" marks next to
 * short forms. Remembered per browser.
 */
const KEY = 'fm_help'
const listeners = new Set()
let on = typeof localStorage !== 'undefined' && localStorage.getItem(KEY) === '1'

export const helpOn = () => on
export function setHelp(v) {
  on = !!v
  if (on) localStorage.setItem(KEY, '1')
  else localStorage.removeItem(KEY)
  listeners.forEach((fn) => fn())
}
export const toggleHelp = () => setHelp(!on)
const subscribe = (fn) => { listeners.add(fn); return () => { listeners.delete(fn) } }
/** True while help mode is on (re-renders when it is switched). */
export const useHelp = () => useSyncExternalStore(subscribe, helpOn, helpOn)
