import { useEffect, useState } from 'react'
import { CloudMoon, Maximize2, Minimize2, Moon, Sun } from 'lucide-react'
import { fitPossible, onFitChange, screenMode, setScreenMode } from '../lib/fitScreen'
import { useTheme } from '../lib/theme'

/** Sun / moon button that flips between light and dark. */
export function ThemeToggle({ className = '' }) {
  const { resolved, toggle } = useTheme()
  const dark = resolved === 'dark'
  return (
    <button type="button" className={`theme-toggle ${dark ? 'is-dark' : ''} ${className}`} onClick={toggle}
      aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'} title={dark ? 'Light theme' : 'Dark theme'}>
      <span className="tt-icon tt-sun"><Sun size={17} /></span>
      <span className="tt-icon tt-moon"><Moon size={17} /></span>
    </button>
  )
}

// Dim = a softer, blue-grey version of Dark (easier on the eyes for long sessions)
const OPTIONS = [['light', 'Light', Sun], ['dark', 'Dark', Moon], ['dim', 'Dim', CloudMoon]]

/** Light / Dark / System choice (user menu). */
export function ThemeChoice() {
  const { theme, setTheme } = useTheme()
  return (
    <div className="theme-choice" role="radiogroup" aria-label="Appearance">
      {OPTIONS.map(([v, label, Icon]) => (
        <button key={v} type="button" role="radio" aria-checked={theme === v} className={theme === v ? 'active' : ''}
          onClick={(e) => { e.stopPropagation(); setTheme(v) }}>
          <Icon size={15} aria-hidden /> {label}
        </button>
      ))}
    </div>
  )
}

/**
 * Size on a scaled laptop screen (e.g. Windows 150%): "Fit screen" shows the page like 1920 px at 125%;
 * "Larger" keeps the browser's own size. Only shown where fit to screen applies (see lib/fitScreen.js).
 */
export function ScreenChoice() {
  const [, redraw] = useState(0)
  useEffect(() => onFitChange(() => redraw((n) => n + 1)), [])
  if (!fitPossible()) return null
  const mode = screenMode()
  return (
    <div className="menu-section">
      <div className="menu-label">Size on this screen</div>
      <div className="theme-choice screen-choice" role="radiogroup" aria-label="Size on this screen">
        {[['fit', 'Fit screen', Minimize2], ['large', 'Larger', Maximize2]].map(([v, label, Icon]) => (
          <button key={v} type="button" role="radio" aria-checked={mode === v} className={mode === v ? 'active' : ''}
            onClick={(e) => { e.stopPropagation(); setScreenMode(v) }}>
            <Icon size={15} aria-hidden /> {label}
          </button>
        ))}
      </div>
    </div>
  )
}
