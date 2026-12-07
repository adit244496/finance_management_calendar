import { useEffect, useState } from 'react'

export const PHONE_QUERY = '(max-width: 640px)'

/** True on phone-width screens (≤ 640 px); follows rotation / resizing. */
export function usePhone() {
  const [phone, setPhone] = useState(() => !!window.matchMedia?.(PHONE_QUERY).matches)
  useEffect(() => {
    const q = window.matchMedia?.(PHONE_QUERY)
    if (!q) return undefined
    const fn = () => setPhone(q.matches)
    q.addEventListener('change', fn)
    return () => q.removeEventListener('change', fn)
  }, [])
  return phone
}
