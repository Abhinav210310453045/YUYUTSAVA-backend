// A theme is two colours: a ground and an ink. Every surface and text tier in
// styles/theme.css is mixed from those two, so changing a theme means changing
// a pair and nothing else. This file is the only place colours are named.
export const PAIRS = [
  { id: 'night', label: 'Night', ground: '#000000', ink: '#ffffff' },
  { id: 'day', label: 'Day', ground: '#ffffff', ink: '#000000' },
  { id: 'graphite', label: 'Graphite', ground: '#1a1a1a', ink: '#f4f4f4' },
  { id: 'paper', label: 'Paper', ground: '#f3f0e8', ink: '#141310' },
  { id: 'midnight', label: 'Midnight', ground: '#07142b', ink: '#f2f4f8' },
  { id: 'forest', label: 'Forest', ground: '#0a2a20', ink: '#f1efe4' },
]

export const DEFAULT_PAIR = PAIRS[0]
export const CUSTOM_ID = 'custom'
export const STORAGE_KEY = 'ui_theme_pair'
export const LEGACY_STORAGE_KEY = 'ui_theme'

// The faintest text tier, and the canvas it sits on, as theme.css mixes them.
const TEXT_3 = { dark: 0.6, light: 0.64 }
const CANVAS = { dark: 0.07, light: 0 }
const MIN_CONTRAST = 4.5

const HEX = /^#[0-9a-f]{6}$/i

export const isHex = (value) => typeof value === 'string' && HEX.test(value)

export function hexToRgb(hex) {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
}

function channel(value) {
  const v = value / 255
  return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
}

export function luminance(hex) {
  const [r, g, b] = hexToRgb(hex).map(channel)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

export function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

export const schemeOf = (ground) => (luminance(ground) > 0.4 ? 'light' : 'dark')

// `amount` of `fg` over `bg`, the way color-mix(in srgb, …) does it.
export function mix(fg, bg, amount) {
  const [a, b] = [hexToRgb(fg), hexToRgb(bg)]
  const parts = a.map((v, i) => Math.round(v * amount + b[i] * (1 - amount)))
  return `#${parts.map((v) => v.toString(16).padStart(2, '0')).join('')}`
}

// Whether the faintest text is still readable on the canvas. Comparing only the
// two chosen colours would pass pairs whose secondary text then disappears.
export function readable(ground, ink) {
  if (!isHex(ground) || !isHex(ink)) return false
  const scheme = schemeOf(ground)
  const canvas = mix(ink, ground, CANVAS[scheme])
  return contrast(mix(ink, ground, TEXT_3[scheme]), canvas) >= MIN_CONTRAST
}

// What the pre-paint script applies with no maths of its own (public/theme-boot.js).
export function themeVars({ ground, ink }) {
  return {
    '--ground': ground,
    '--ink': ink,
    '--ground-rgb': hexToRgb(ground).join(', '),
    '--ink-rgb': hexToRgb(ink).join(', '),
  }
}

// The pair to start from, given what storage holds. A broken or unreadable stored
// value falls back rather than opening an app nobody can read. The six retired
// themes shared one light canvas, so all five light ones arrive at Day.
export function resolvePair(stored, legacy) {
  if (stored && readable(stored.ground, stored.ink)) {
    return { id: stored.id || CUSTOM_ID, ground: stored.ground, ink: stored.ink }
  }
  const legacyLight = ['light', 'meadow', 'lagoon', 'sunset', 'berry'].includes(legacy)
  const { id, ground, ink } = legacyLight ? PAIRS[1] : DEFAULT_PAIR
  return { id, ground, ink }
}
