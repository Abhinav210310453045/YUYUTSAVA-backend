// Structured data as a person would write it down. Whatever an agent or a tool
// hands back, nothing on screen shows braces and quotes.

export function parsedJson(text) {
  if (typeof text !== 'string' || !/^\s*[{[]/.test(text)) return null
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

// `max_results` → `Max results`
const labelOf = (key) => {
  const words = String(key).replace(/[_-]+/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

const isEmpty = (value) =>
  value == null || value === '' || (typeof value === 'object' && Object.keys(value).length === 0)

const indented = (text, depth) => {
  const pad = '  '.repeat(depth)
  return String(text)
    .split('\n')
    .map((line) => (line ? pad + line : line))
    .join('\n')
}

function bullet(item, depth) {
  const text = readable(item, depth + 1).trimStart()
  return text && `${'  '.repeat(depth)}• ${text}`
}

function field([key, value], depth) {
  const inner = parsedJson(value) ?? value
  if (typeof inner !== 'object') {
    const text = String(inner)
    if (!text.includes('\n')) return `${'  '.repeat(depth)}${labelOf(key)}: ${text}`
    return `${'  '.repeat(depth)}${labelOf(key)}:\n${indented(text, depth + 1)}`
  }
  return `${'  '.repeat(depth)}${labelOf(key)}:\n${readable(inner, depth + 1)}`
}

export function readable(value, depth = 0) {
  const inner = parsedJson(value) ?? value
  if (isEmpty(inner)) return ''
  if (typeof inner !== 'object') return indented(inner, depth)
  if (Array.isArray(inner)) {
    return inner
      .map((item) => bullet(item, depth))
      .filter(Boolean)
      .join('\n')
  }
  return Object.entries(inner)
    .filter(([, v]) => !isEmpty(v))
    .map((entry) => field(entry, depth))
    .join('\n')
}

// For a place with room for one line.
export const readableLine = (value) => readable(value).replace(/\s*\n\s*/g, ', ')
