import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { PAIRS, themeVars } from './pairs'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const SOURCES = /\.(css|js|jsx|html)$/
const USED = /var\(\s*--([\w-]+)\s*([,)])/g
const DEFINED = /(?:^|[\s;{'"`])--([\w-]+)['"`]?\s*:/gm
// A value is set from code, by name.
const SET_IN_CODE = /setProperty\(\s*[`'"]--([\w-]+)/g

function sources(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) return sources(full)
    return SOURCES.test(entry.name) && !entry.name.endsWith('.test.js') ? [full] : []
  })
}

function tokens() {
  const defined = new Set(Object.keys(themeVars(PAIRS[0])).map((name) => name.slice(2)))
  const used = new Map()
  for (const file of sources(ROOT)) {
    const text = fs.readFileSync(file, 'utf8')
    for (const [, name] of text.matchAll(DEFINED)) defined.add(name)
    for (const [, name] of text.matchAll(SET_IN_CODE)) defined.add(name)
    for (const [, name, after] of text.matchAll(USED)) {
      // `var(--x, fallback)` says it copes with --x being unset.
      if (after === ')') used.set(name, path.relative(ROOT, file))
    }
  }
  return { defined, used }
}

// A missing token isn't an error in CSS: the rule just quietly stops applying, so
// the screen goes blank or loses its colour with nothing to say why.
describe('colour and layout tokens', () => {
  it('are all defined somewhere', () => {
    const { defined, used } = tokens()
    const missing = [...used].filter(([name]) => !defined.has(name))
    expect(missing).toEqual([])
  })

  it('reads enough of the app for that to mean something', () => {
    const { used } = tokens()
    expect(used.size).toBeGreaterThan(30)
    expect(used.has('ink')).toBe(true)
  })
})
