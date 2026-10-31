import {
  CUSTOM_ID,
  LEGACY_STORAGE_KEY,
  PAIRS,
  readable,
  resolvePair,
  schemeOf,
  STORAGE_KEY,
  themeVars,
} from '../theme/pairs'

// The window's colour pair, as one store every consumer shares. Applying here
// and not in a component means a second window, or a second control, can't drift
// from the first.

function readStored() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY))
  } catch {
    return null
  }
}

function readLegacy() {
  try {
    return localStorage.getItem(LEGACY_STORAGE_KEY)
  } catch {
    return null
  }
}

// Read from storage each time, so a window that opened earlier can't put back an
// old size when it applies a new pair.
const storedScale = () => readStored()?.scale || 1

function apply({ id, ground, ink }, scale = storedScale()) {
  const vars = { ...themeVars({ ground, ink }), '--text-scale': String(scale) }
  const scheme = schemeOf(ground)
  const root = document.documentElement
  for (const [name, value] of Object.entries(vars)) root.style.setProperty(name, value)
  root.dataset.scheme = scheme
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ id, ground, ink, vars, scheme, scale }))
  } catch {
    // Applied for this run; it just won't survive a restart.
  }
}

let current = resolvePair(readStored(), readLegacy())
const listeners = new Set()

function commit(pair) {
  current = pair
  apply(pair)
  listeners.forEach((listener) => listener())
}

export const getPair = () => current
export const getTextScale = storedScale

export function subscribe(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

// A preset, or two custom colours. Returns false, changing nothing, for a pair
// that would leave text unreadable.
export function setPair({ id = CUSTOM_ID, ground, ink }) {
  if (!readable(ground, ink)) return false
  const pair = { id, ground, ink }
  commit(pair)
  window.electronAPI?.setThemePair?.(pair)
  return true
}

export function setTextScale(scale) {
  apply(current, scale)
  listeners.forEach((listener) => listener())
}

export const presets = PAIRS

apply(current)
window.electronAPI?.setThemePair?.(current)
window.electronAPI?.onThemeChanged?.(commit)
