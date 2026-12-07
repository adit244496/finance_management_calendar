import React from 'react'
import ReactDOM from 'react-dom/client'
import { RouterProvider, createBrowserRouter } from 'react-router-dom'
import App from './App.jsx'
import { AppProvider } from './lib/context.jsx'
import { startFit } from './lib/fitScreen.js'
import { ThemeProvider } from './lib/theme.jsx'
import '@fontsource-variable/inter'
import './styles.css'
import './styles-polish.css'
import './styles-deck.css'

// Scaled laptop screens (e.g. 150%): lay the page out like 1920 px at 125% (see lib/fitScreen.js).
startFit()

// Data router (needed for the "Leave without saving?" guard); App keeps its own <Routes>.
const router = createBrowserRouter([
  { path: '*', element: <AppProvider><App /></AppProvider> },
])

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <ThemeProvider>
      <RouterProvider router={router} />
    </ThemeProvider>
  </React.StrictMode>
)

// Installed app (PWA): the service worker caches the app so it opens instantly from the home screen and
// still opens without internet. Only in the built app (the Vite dev server reloads itself).
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}))
}
// The browser's "Install app" offer, kept for the user menu's Install app item.
window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault()
  window.__fmInstallPrompt = e
  window.dispatchEvent(new Event('fm:installable'))
})
window.addEventListener('appinstalled', () => { window.__fmInstallPrompt = null; window.dispatchEvent(new Event('fm:installable')) })
