// Who is using the app. Kept on this device, not on the backend: the backend can
// be a server shared by many people, and its OS account isn't any of them.
const KEY = 'ui_name'
const FALLBACK = 'there'

function stored() {
  try {
    return localStorage.getItem(KEY) || ''
  } catch {
    return ''
  }
}

let osName = ''
const listeners = new Set()

export const getName = () => stored() || osName || FALLBACK

export function subscribe(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function changed() {
  listeners.forEach((listener) => listener())
}

export function setName(name) {
  try {
    if (name.trim()) localStorage.setItem(KEY, name.trim())
    else localStorage.removeItem(KEY)
  } catch {
    // Kept for nothing beyond this session then, but nothing breaks.
  }
  changed()
}

window.electronAPI
  ?.getUserName?.()
  .then((name) => {
    osName = name || ''
    changed()
  })
  .catch(() => {})
