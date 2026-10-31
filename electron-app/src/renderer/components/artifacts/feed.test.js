import { describe, expect, it } from 'vitest'
import { captionOf, shapeFeed, toFeed, typeOf } from './feed'

const NOW = 1_800_000_000
const DAY = 86400
const record = (extra = {}) => ({
  attachment_id: 'a',
  kind: 'file',
  mime: 'text/html',
  title: 'GPU comparison',
  created_ts: NOW,
  thread_id: 't1',
  ...extra,
})
const visual = (extra = {}) => ({
  visual_id: 'vis_1',
  kind: 'chart',
  title: 'Prices',
  mime: 'image/png',
  url: '/visuals/vis_1',
  created_ts: NOW,
  thread_id: 't2',
  ...extra,
})

describe('typeOf', () => {
  it('sorts things by what they are', () => {
    expect(typeOf({ mime: 'text/html' })).toBe('page')
    expect(typeOf({ mime: 'text/jsx' })).toBe('page')
    expect(typeOf({ mime: 'text/markdown' })).toBe('document')
    expect(typeOf({ mime: 'application/json' })).toBe('document')
    expect(typeOf({ mime: 'audio/mpeg' })).toBe('sound')
    expect(typeOf({ kind: 'image' })).toBe('image')
    expect(typeOf({ kind: 'diagram' })).toBe('image')
    expect(typeOf({ kind: 'link' })).toBe('link')
    expect(typeOf({ mime: 'application/zip' })).toBe('file')
  })
})

describe('toFeed', () => {
  it('merges all three sources, newest first', () => {
    const feed = toFeed({
      artifacts: [record({ attachment_id: 'old', created_ts: NOW - DAY })],
      attachments: [record({ attachment_id: 'card', card_id: 'c1', created_ts: NOW })],
      visuals: [visual({ created_ts: NOW - 60 })],
    })
    expect(feed.map((i) => i.id)).toEqual(['card', 'vis_1', 'old'])
    expect(feed[0].cardId).toBe('c1')
    expect(feed[1]).toMatchObject({ visual: true, type: 'image', name: 'Chart', threadId: 't2' })
  })

  it('lets a visual open as an image', () => {
    const [item] = toFeed({ visuals: [visual()] })
    expect(item.record).toMatchObject({ attachment_id: 'vis_1', kind: 'image' })
  })

  it('calls a spreadsheet a sheet, and files it under documents', () => {
    const [item] = toFeed({ artifacts: [record({ mime: 'text/csv' })] })
    expect(item).toMatchObject({ name: 'Sheet', type: 'document' })
  })

  it('names a thing with no title by what it is', () => {
    expect(toFeed({ artifacts: [record({ title: '' })] })[0].title).toBe('Page')
  })
})

describe('captionOf', () => {
  it('says where a thing came from', () => {
    const [item] = toFeed({ artifacts: [record()] })
    expect(captionOf(item, { t1: 'Tensor report' })).toBe('Page, from Tensor report')
    expect(captionOf(item, {})).toBe('Page')
    expect(captionOf({ ...item, cardId: 'c' }, {})).toBe('Page, from a TODO')
  })
})

describe('shapeFeed', () => {
  const pages = (n, age = 0) =>
    Array.from({ length: n }, (_, i) =>
      record({ attachment_id: `p${i}`, created_ts: NOW - age - i }),
    )
  const shaped = (records) => shapeFeed(toFeed({ artifacts: records }), NOW)

  it('fills the top row however many there are', () => {
    expect(shaped(pages(1)).latest.map((i) => i.shape)).toEqual([[12, 3]])
    expect(shaped(pages(2)).latest.map((i) => i.shape)).toEqual([
      [8, 3],
      [4, 3],
    ])
    expect(shaped(pages(3)).latest.map((i) => i.shape)).toEqual([
      [8, 3],
      [4, 2],
      [4, 1],
    ])
  })

  it('leads with something that can show itself', () => {
    const sound = record({ attachment_id: 's', mime: 'audio/mpeg', created_ts: NOW + 1 })
    expect(shaped([sound, ...pages(2)]).latest.map((i) => i.id)).toEqual(['p0', 'p1', 's'])
  })

  it('gives each kind of thing its own shape this week, and lists what is older', () => {
    const result = shaped([
      ...pages(3),
      record({ attachment_id: 'pic', kind: 'image', created_ts: NOW - DAY }),
      record({ attachment_id: 'clip', mime: 'audio/mpeg', created_ts: NOW - 2 * DAY }),
      record({ attachment_id: 'old', created_ts: NOW - 30 * DAY }),
    ])
    expect(result.week.map((i) => [i.id, i.shape])).toEqual([
      ['pic', [3, 3]],
      ['clip', [9, 1]],
    ])
    expect(result.earlier.map((i) => i.id)).toEqual(['old'])
  })

  it('does not lose the newest three to the week', () => {
    const result = shaped(pages(5))
    const ids = [...result.latest, ...result.week, ...result.earlier].map((i) => i.id)
    expect(ids.sort()).toEqual(['p0', 'p1', 'p2', 'p3', 'p4'])
  })
})
