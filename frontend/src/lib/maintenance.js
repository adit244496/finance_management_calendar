export const STATUS_META = {
  done: { label: 'Done', cls: 'mt-done' },
  overdue: { label: 'Overdue', cls: 'mt-overdue' },
  due: { label: 'Due', cls: 'mt-due' },
  upcoming: { label: 'Scheduled', cls: 'mt-upcoming' },
  cancelled: { label: 'Cancelled', cls: 'mt-cancelled' },
}
export const KIND_LABEL = { ppm: 'PPM', adhoc: 'Extra servicing', breakdown: 'Breakdown' }
export const FREQUENCIES = [
  ['weekly', 'Weekly'], ['monthly', 'Monthly'], ['quarterly', 'Quarterly'],
  ['half_yearly', 'Half-yearly'], ['yearly', 'Yearly'],
]
export const FREQ_SHORT = { weekly: 'W', monthly: 'M', quarterly: 'Q', half_yearly: 'H', yearly: 'Y' }
export const RESULTS = [['ok', 'Completed – all OK'], ['issue_found', 'Completed – issue found'], ['partial', 'Partially completed']]
export const RESULT_LABEL = Object.fromEntries(RESULTS)
export const PRIORITIES = [['low', 'Low'], ['normal', 'Normal'], ['high', 'High'], ['critical', 'Critical']]

/** Downscale a photo in the browser before upload (keeps uploads small on mobile data). */
export async function compressImage(file, maxSide = 1920, quality = 0.85) {
  if (!file.type.startsWith('image/') || file.type === 'image/gif') return file
  try {
    const bitmap = await createImageBitmap(file)
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height))
    if (scale === 1 && file.size < 1.5 * 1024 * 1024 && file.type === 'image/jpeg') return file
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(bitmap.width * scale)
    canvas.height = Math.round(bitmap.height * scale)
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    const blob = await new Promise((r) => canvas.toBlob(r, 'image/jpeg', quality))
    if (!blob) return file
    return new File([blob], file.name.replace(/\.[^.]+$/, '') + '.jpg', { type: 'image/jpeg' })
  } catch {
    return file // browser could not decode (e.g. HEIC) – send the original, the server validates it
  }
}
