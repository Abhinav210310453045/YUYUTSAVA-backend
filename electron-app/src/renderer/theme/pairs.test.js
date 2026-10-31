import { describe, expect, it } from 'vitest'
import {
  contrast,
  CUSTOM_ID,
  DEFAULT_PAIR,
  mix,
  PAIRS,
  readable,
  resolvePair,
  schemeOf,
  themeVars,
} from './pairs'

describe('readable', () => {
  it('passes every pair the app ships', () => {
    for (const { label, ground, ink } of PAIRS) {
      expect(readable(ground, ink), label).toBe(true)
    }
  })

  it('refuses two colours too close together', () => {
    expect(readable('#777777', '#888888')).toBe(false)
  })

  it('refuses a pair whose main text passes but whose faint text would not', () => {
    const [ground, ink] = ['#222222', '#8a8a8a']
    expect(contrast(ground, ink)).toBeGreaterThan(4.5)
    expect(readable(ground, ink)).toBe(false)
  })

  it('refuses anything that is not a six-digit hex colour', () => {
    expect(readable('black', 'white')).toBe(false)
    expect(readable('#000', '#fff')).toBe(false)
    expect(readable(undefined, '#ffffff')).toBe(false)
  })
})

describe('colour maths', () => {
  it('matches the known extremes', () => {
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21)
    expect(mix('#ffffff', '#000000', 0.07)).toBe('#121212')
  })

  it('works out dark or light from the ground', () => {
    expect(schemeOf('#000000')).toBe('dark')
    expect(schemeOf('#f3f0e8')).toBe('light')
    expect(schemeOf('#07142b')).toBe('dark')
  })

  it('gives the pre-paint script ready-made triplets', () => {
    expect(themeVars({ ground: '#07142b', ink: '#ffffff' })).toEqual({
      '--ground': '#07142b',
      '--ink': '#ffffff',
      '--ground-rgb': '7, 20, 43',
      '--ink-rgb': '255, 255, 255',
    })
  })
})

describe('resolvePair', () => {
  it('keeps a stored pair', () => {
    const paper = PAIRS.find((p) => p.id === 'paper')
    expect(resolvePair(paper, null)).toEqual({
      id: 'paper',
      ground: paper.ground,
      ink: paper.ink,
    })
  })

  it('keeps a stored custom pair', () => {
    const custom = { ground: '#2b0a12', ink: '#fbeee0' }
    expect(resolvePair(custom, null).id).toBe(CUSTOM_ID)
  })

  it('moves the retired themes onto the new pairs', () => {
    expect(resolvePair(null, 'dark').id).toBe('night')
    for (const old of ['light', 'meadow', 'lagoon', 'sunset', 'berry']) {
      expect(resolvePair(null, old).id).toBe('day')
    }
  })

  it('falls back instead of opening an unreadable app', () => {
    expect(resolvePair({ ground: '#777777', ink: '#888888' }, 'dark').id).toBe(DEFAULT_PAIR.id)
    expect(resolvePair({ ground: 'nonsense' }, null).id).toBe(DEFAULT_PAIR.id)
    expect(resolvePair(null, null).id).toBe(DEFAULT_PAIR.id)
  })

  it('does not reuse the old key once a pair is stored', () => {
    const day = PAIRS.find((p) => p.id === 'day')
    expect(resolvePair(day, 'dark').id).toBe('day')
  })
})
