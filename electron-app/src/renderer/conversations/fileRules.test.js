import { describe, expect, it } from 'vitest'
import { detailOf, kindOf, lengthLabel, problemsOf, roomLeft, sizeLabel } from './fileRules'

const GEMINI = {
  accepts: ['image', 'pdf', 'audio', 'video'],
  images: 20,
  total_bytes: 40e6,
  window: 1e6,
}
const file = (key, more = {}) => ({
  key,
  kind: 'image',
  state: 'ready',
  sent_size: 1e6,
  tokens: 1200,
  ...more,
})
const check = (files, rules = GEMINI, left = 1e6) =>
  problemsOf(files, rules, { model: 'Claude Sonnet 4.6', left })

describe('what stops a file from being sent', () => {
  it('is nothing, when the model takes it and there is room', () => {
    expect(check([file('a'), file('b', { kind: 'video' })])).toEqual({})
  })

  it('is a model that can’t take its kind, said before it has finished copying', () => {
    const files = [file('a'), file('b', { kind: 'video', state: 'copying', sent_size: 0 })]
    expect(check(files, { ...GEMINI, accepts: ['image', 'pdf'] })).toEqual({
      b: 'Claude Sonnet 4.6 can’t take video',
    })
  })

  it('is being past the limit of images, and removing one clears the next', () => {
    const files = Array.from({ length: 22 }, (_, i) => file(`f${i}`))
    const over = 'Over the limit of 20 images'
    expect(check(files)).toEqual({ f20: over, f21: over })
    expect(check(files.slice(1))).toEqual({ f21: over })
  })

  it('is size: its own, or together with the others', () => {
    expect(check([file('a', { sent_size: 50e6 }), file('b')])).toEqual({
      a: 'Too large to send, even made smaller',
    })
    expect(check([file('a', { sent_size: 30e6 }), file('b', { sent_size: 20e6 })])).toEqual({
      b: 'Too large to send with the others',
    })
  })

  it('is the room left in the chat', () => {
    expect(check([file('a', { kind: 'video', tokens: 180_000 })], GEMINI, 90_000)).toEqual({
      a: 'Needs about 180,000 tokens, 90,000 left',
    })
  })

  it('is what the daemon found, whatever the model', () => {
    const broken = file('a', { state: 'failed', problem: 'This file is empty.' })
    expect(check([broken], null)).toEqual({ a: 'This file is empty.' })
  })

  it('is left to the model when nobody knows what it takes', () => {
    expect(check([file('a', { kind: 'video' })], null)).toEqual({})
  })
})

describe('the room left', () => {
  it('counts out the last message’s video, which is not sent again', () => {
    const files = [
      { kind: 'video', tokens: 300 },
      { kind: 'image', tokens: 50 },
    ]
    const messages = [{ role: 'user', files }, { role: 'assistant' }]
    expect(roomLeft({ used_tokens: 500 }, messages, 1000)).toBe(800)
    expect(roomLeft(null, [], 1000)).toBe(1000)
  })
})

describe('what a tile says', () => {
  it('is how far it is, then what it is', () => {
    expect(detailOf({ state: 'copying', progress: 0.42 })).toBe('Copying 42%')
    expect(detailOf({ state: 'working', progress: 0 })).toBe('Getting it ready')
    expect(detailOf(file('a', { size: 2_400_000 }))).toBe('2.4 MB')
    const video = file('a', { kind: 'video', seconds: 125, tokens: 13_750 })
    expect(detailOf(video)).toBe('2:05, about 14,000 tokens')
    const pdf = file('a', { kind: 'pdf', pages: 1, tokens: 1000 })
    expect(detailOf(pdf)).toBe('1 page, about 1,000 tokens')
  })

  it('has sizes and lengths a person reads', () => {
    expect([900, 45_000, 145e6, 2.1e9].map(sizeLabel)).toEqual([
      '900 bytes',
      '45 KB',
      '145 MB',
      '2.1 GB',
    ])
    expect([5, 59.6, 3725].map(lengthLabel)).toEqual(['0:05', '1:00', '1:02:05'])
  })

  it('has a kind from the start', () => {
    expect(kindOf({ type: 'video/mp4', name: 'a.mp4' })).toBe('video')
    expect(kindOf({ type: '', name: 'IMG_1.HEIC' })).toBe('image')
    expect(kindOf({ type: 'application/pdf', name: 'a' })).toBe('pdf')
    expect(kindOf({ type: 'text/plain', name: 'a.txt' })).toBe(null)
  })
})
