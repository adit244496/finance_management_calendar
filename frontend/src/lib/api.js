const TOKEN_KEY = 'fm_token'
const BASE = import.meta.env.VITE_API_BASE || ''

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

let onUnauthorized = () => {}
export function setUnauthorizedHandler(fn) { onUnauthorized = fn }

// Identical GET requests already on their way are sent once: later callers share the answer (as their own copy).
// Avoids the same heavy report being worked out twice at once (repeated clicks, two parts of a page asking the same).
const inflight = new Map()

export async function api(path, { method = 'GET', body, params } = {}) {
  let url = `${BASE}/api${path}`
  if (params) {
    const qs = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
    ).toString()
    if (qs) url += `?${qs}`
  }
  if (method !== 'GET') return send(url, path, method, body)
  const key = `${tokenStore.get() || ''} ${url}`
  const running = inflight.get(key)
  if (running) return running.then((d) => (d && typeof d === 'object' ? structuredClone(d) : d))
  const p = send(url, path, method, body).finally(() => inflight.delete(key))
  inflight.set(key, p)
  return p
}

async function send(url, path, method, body) {
  const headers = {}
  const token = tokenStore.get()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  let res
  try {
    res = await fetch(url, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined })
  } catch {
    throw new Error(offlineText())
  }
  const text = await res.text()
  let data = null
  if (text) {
    try { data = JSON.parse(text) } catch { data = { error: text } }
  }
  if (res.status === 401 && path !== '/auth/login') onUnauthorized()
  if (!res.ok) {
    const err = new Error(data?.error || `Request failed (${res.status})`)
    err.status = res.status
    err.data = data
    throw err
  }
  if (method !== 'GET' && path !== '/auth/login') window.dispatchEvent(new Event('fm:changed')) // e.g. the live status strip refreshes
  return data
}

/** Message when a request does not reach the server (no internet on a phone, or the server is down). */
function offlineText() {
  return navigator.onLine === false
    ? "You're offline – this needs the internet. Your typed entries are kept as a draft; try again when you're back online."
    : 'Cannot reach the server. Check your connection, or that the backend is running.'
}

/** Authenticated file download (e.g. CSV exports). */
export async function apiDownload(path, params, filename) {
  let url = `${BASE}/api${path}`
  const qs = new URLSearchParams(Object.entries(params || {}).filter(([, v]) => v !== undefined && v !== null && v !== '')).toString()
  if (qs) url += `?${qs}`
  const res = await fetch(url, { headers: { Authorization: `Bearer ${tokenStore.get()}` } })
  if (!res.ok) throw new Error(`Download failed (${res.status})`)
  const blob = await res.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  URL.revokeObjectURL(a.href)
}

/** POST multipart/form-data (file uploads). */
export async function apiForm(path, formData) {
  const headers = {}
  const token = tokenStore.get()
  if (token) headers.Authorization = `Bearer ${token}`
  let res
  try {
    res = await fetch(`${BASE}/api${path}`, { method: 'POST', headers, body: formData })
  } catch {
    throw new Error(offlineText())
  }
  const text = await res.text()
  let data = null
  if (text) { try { data = JSON.parse(text) } catch { data = { error: text } } }
  if (res.status === 401) onUnauthorized()
  if (res.status === 413) throw new Error('The upload is too large. Try a smaller file (or fewer / smaller photos).')
  if (!res.ok) {
    const err = new Error(data?.error || `Request failed (${res.status})`)
    err.status = res.status
    err.data = data
    throw err
  }
  return data
}

/** Fetch a protected binary (e.g. a photo) and return an object URL. */
export async function apiBlobUrl(path) {
  const res = await fetch(`${BASE}/api${path}`, { headers: { Authorization: `Bearer ${tokenStore.get()}` } })
  if (!res.ok) throw new Error(`Could not load (${res.status})`)
  return URL.createObjectURL(await res.blob())
}
