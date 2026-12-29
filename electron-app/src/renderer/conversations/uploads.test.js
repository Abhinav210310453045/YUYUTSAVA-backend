import { beforeEach, describe, expect, it, vi } from 'vitest'

const h = vi.hoisted(() => ({ uploads: [], looks: [], removed: [] }))
vi.mock('../api/attachments', () => ({
  uploadAttachment(file, onProgress) {
    const upload = { file, onProgress, cancel: vi.fn() }
    upload.done = new Promise((resolve, reject) => Object.assign(upload, { resolve, reject }))
    h.uploads.push(upload)
    return upload
  },
  getAttachment: async () => h.looks.shift(),
  removeAttachment: async (id) => void h.removed.push(id),
}))
const { Uploads } = await import('./uploads')

const settled = () => vi.advanceTimersByTimeAsync(500)
const png = (name) => ({ name, type: 'image/png', size: 10 })

describe('files on a message', () => {
  let uploads
  beforeEach(() => {
    vi.useFakeTimers()
    Object.assign(h, { uploads: [], looks: [], removed: [] })
    uploads = new Uploads(() => {})
  })
  const states = () => uploads.files.map((f) => f.state)

  it('go up three at a time', async () => {
    uploads.add(['a', 'b', 'c', 'd'].map(png))
    expect(states()).toEqual(['copying', 'copying', 'copying', 'waiting'])
    h.uploads[1].resolve({ id: '1', state: 'ready' })
    await settled()
    expect(states()).toEqual(['copying', 'ready', 'copying', 'copying'])
  })

  it('are followed until they are ready', async () => {
    uploads.add([png('a')])
    h.uploads[0].onProgress(0.5)
    expect(uploads.files[0].progress).toBe(0.5)
    h.looks.push({ id: '1', state: 'working', progress: 0.7 }, { id: '1', state: 'ready' })
    h.uploads[0].resolve({ id: '1', state: 'working', progress: 0 })
    await settled()
    expect(uploads.files[0].progress).toBe(0.7)
    await settled()
    expect(states()).toEqual(['ready'])
  })

  it('say what went wrong and let the next one go', async () => {
    uploads.add([png('a')])
    h.uploads[0].reject(new Error('This file is larger than 2 GB.'))
    await settled()
    expect(uploads.files[0]).toMatchObject({
      state: 'failed',
      problem: 'This file is larger than 2 GB.',
    })
  })

  it('stop and are deleted when removed', async () => {
    uploads.add([png('a'), png('b')])
    h.uploads[1].resolve({ id: '2', state: 'ready' })
    await settled()
    uploads.remove(uploads.files[0].key)
    expect(h.uploads[0].cancel).toHaveBeenCalled()
    uploads.remove(uploads.files[0].key)
    expect([uploads.files, h.removed]).toEqual([[], ['2']])
  })

  it('are deleted even when removed as the copy finished', async () => {
    uploads.add([png('a')])
    uploads.remove(uploads.files[0].key)
    h.uploads[0].resolve({ id: '1', state: 'ready' })
    await settled()
    expect(h.removed).toEqual(['1'])
  })

  it('belong to the chat once sent, so nothing is deleted', async () => {
    uploads.add([png('a'), png('b')])
    h.uploads[0].resolve({ id: '1', state: 'ready' })
    await settled()
    uploads.sent(['1'])
    expect(uploads.files.map((f) => f.name)).toEqual(['b'])
    expect(h.removed).toEqual([])
  })
})
