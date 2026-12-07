import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

/** Appearance: 'light' | 'dark' | 'dim'. Stored per browser; applied as <html data-theme="light|dark"> plus
 *  data-tone="dim" for Dim (a softer blue-grey version of Dark - every dark-theme style applies to it too).
 *  public/theme-init.js sets the attributes before first paint, so there is no flash of the wrong theme.
 *  (The old "System" choice, which only copied the computer's setting, is gone; a saved 'system' reads as Light.) */
const KEY = 'fm_theme'
const THEMES = ['light', 'dark', 'dim']
const BAR = { light: '#0b1730', dark: '#060b17', dim: '#1c2128' } // phone status bar / installed-app title bar

const ThemeCtx = createContext({ theme: 'light', resolved: 'light', setTheme: () => {}, toggle: () => {} })
export const useTheme = () => useContext(ThemeCtx)

export function ThemeProvider({ children }) {
  const [theme, setThemeState] = useState(() => {
    const t = localStorage.getItem(KEY)
    return THEMES.includes(t) ? t : 'light'
  })
  const resolved = theme === 'light' ? 'light' : 'dark' // charts etc. only need light / dark

  useEffect(() => {
    const root = document.documentElement
    root.dataset.theme = resolved
    if (theme === 'dim') root.dataset.tone = 'dim'
    else delete root.dataset.tone
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', BAR[theme])
  }, [theme, resolved])

  const setTheme = useCallback((t) => {
    const next = THEMES.includes(t) ? t : 'light'
    localStorage.setItem(KEY, next)
    // Smooth cross-fade between themes (skipped when the user prefers reduced motion).
    const root = document.documentElement
    if (!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      root.classList.add('theme-fade')
      window.setTimeout(() => root.classList.remove('theme-fade'), 350)
    }
    setThemeState(next)
  }, [])
  // the sun / moon button: light <-> dark (from Dim it goes to Light)
  const toggle = useCallback(() => setTheme(theme === 'light' ? 'dark' : 'light'), [theme, setTheme])

  const value = useMemo(() => ({ theme, resolved, setTheme, toggle }), [theme, resolved, setTheme, toggle])
  return <ThemeCtx.Provider value={value}>{children}</ThemeCtx.Provider>
}
