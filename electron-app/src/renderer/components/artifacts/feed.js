// The Artifacts page's reading of what agents have made: three sources become one
// list, and each thing gets a shape that suits what it is.
export const FILTERS = [
  { value: 'all', label: 'All' },
  { value: 'page', label: 'Pages' },
  { value: 'image', label: 'Images' },
  { value: 'document', label: 'Documents' },
  { value: 'sound', label: 'Sound' },
]

const NAMES = {
  page: 'Page',
  image: 'Image',
  document: 'Document',
  sound: 'Sound',
  link: 'Link',
  file: 'File',
}

const WEEK = 7 * 86400

// [columns of 12, rows] for each kind of thing.
const SHAPES = {
  page: [6, 2],
  image: [3, 3],
  document: [6, 2],
  sound: [9, 1],
  link: [3, 1],
  file: [3, 1],
}
const LATEST_SHAPES = {
  1: [[12, 3]],
  2: [
    [8, 3],
    [4, 3],
  ],
  3: [
    [8, 3],
    [4, 2],
    [4, 1],
  ],
}

export function typeOf(record) {
  const mime = record.mime || ''
  if (record.kind === 'link') return 'link'
  if (record.kind === 'image' || record.kind === 'diagram') return 'image'
  if (mime.startsWith('audio/')) return 'sound'
  if (mime === 'text/html' || mime === 'text/jsx') return 'page'
  if (mime.startsWith('text/') || mime === 'application/json') return 'document'
  return 'file'
}

export const isSheet = (record) => record.mime === 'text/csv'

const capitalised = (word) => word.charAt(0).toUpperCase() + word.slice(1)

function fromRecord(record, cardId) {
  const type = typeOf(record)
  return {
    id: record.attachment_id,
    type,
    name: isSheet(record) ? 'Sheet' : NAMES[type],
    title: record.title || record.meta?.filename || NAMES[type],
    created_ts: record.created_ts || 0,
    threadId: record.thread_id || null,
    cardId: cardId || null,
    record,
  }
}

function fromVisual(visual) {
  const name = capitalised(visual.kind || 'image')
  return {
    id: visual.visual_id,
    type: 'image',
    name,
    title: visual.title || name,
    created_ts: visual.created_ts || 0,
    threadId: visual.thread_id || null,
    cardId: null,
    visual: true,
    // A visual is an image at a URL, so the big view's image block can show it.
    record: { ...visual, attachment_id: visual.visual_id, kind: 'image' },
  }
}

// Everything, newest first.
export function toFeed({ artifacts = [], attachments = [], visuals = [] }) {
  return [
    ...artifacts.map((a) => fromRecord(a)),
    ...attachments.map((a) => fromRecord(a, a.card_id)),
    ...visuals.map(fromVisual),
  ].sort((a, b) => b.created_ts - a.created_ts)
}

export function captionOf(item, chatTitles = {}) {
  if (item.cardId) return `${item.name}, from a TODO`
  const chat = chatTitles[item.threadId]
  return chat ? `${item.name}, from ${chat}` : item.name
}

// A file or a sound is a poor thing to lead with, so the newest three put whatever
// can show itself first.
const showsItself = (item) => ['page', 'image', 'document'].includes(item.type)

function latest(items) {
  const lead = [...items.filter(showsItself), ...items.filter((i) => !showsItself(i))]
  const shapes = LATEST_SHAPES[lead.length] || []
  return lead.map((item, i) => ({ ...item, shape: shapes[i] }))
}

// The page, top to bottom: the newest in a large mosaic, the rest of the week in a
// looser one, and anything older as a plain list.
export function shapeFeed(items, now = Date.now() / 1000) {
  const rest = items.slice(3)
  return {
    latest: latest(items.slice(0, 3)),
    week: rest
      .filter((item) => now - item.created_ts < WEEK)
      .map((item) => ({ ...item, shape: SHAPES[item.type] })),
    earlier: rest.filter((item) => now - item.created_ts >= WEEK),
  }
}
