import { useCallback, useEffect, useState } from 'react'
import { api } from './api'

/** GET `path` with `params`; refetches when they change. Skips while path is null. */
export function useFetch(path, params) {
  const key = path ? `${path}?${JSON.stringify(params || {})}` : null
  const [state, setState] = useState({ data: null, error: null, loading: !!path })
  const [nonce, setNonce] = useState(0)

  useEffect(() => {
    if (!key) { setState({ data: null, error: null, loading: false }); return }
    let alive = true
    setState((s) => ({ ...s, loading: true, error: null }))
    api(path, { params })
      .then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((error) => alive && setState({ data: null, error, loading: false }))
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, nonce])

  const reload = useCallback(() => setNonce((n) => n + 1), [])
  const setData = useCallback((data) => setState((s) => ({ ...s, data })), [])
  return { ...state, reload, setData }
}
