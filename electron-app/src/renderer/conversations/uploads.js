import { getAttachment, removeAttachment, uploadAttachment } from '../api/attachments'
import { kindOf } from './fileRules'
import { nextId } from './messages'

// The files on a message being written, from the moment they are added until they are
// sent or removed. Each is { key, name, size, kind, state, progress, problem, … }, the
// rest as the daemon describes it. `state` is waiting, copying, working, ready or failed.

// A window has six connections to the daemon, and the chat needs some of them.
const AT_ONCE = 3
const LOOK_AGAIN_MS = 400
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

export class Uploads {
  constructor(onChange) {
    this.files = []
    this.onChange = onChange
    this.running = new Map() // key -> cancel
  }

  add(list) {
    const added = [...list].map((file) => ({
      key: nextId(),
      name: file.name || 'Pasted file',
      size: file.size,
      kind: kindOf(file),
      state: 'waiting',
      progress: 0,
      source: file,
    }))
    this._set([...this.files, ...added])
    this._next()
  }

  // Taken off the message: stops whatever is being done with it and deletes the copy.
  remove(key) {
    const file = this._get(key)
    this._set(this.files.filter((f) => f.key !== key))
    this.running.get(key)?.()
    if (file?.id) removeAttachment(file.id).catch(() => {}) // swept within a day otherwise
  }

  // Sent: gone from the message, and the chat's from here on.
  sent(ids) {
    if (this.files.some((f) => ids.includes(f.id))) {
      this._set(this.files.filter((f) => !ids.includes(f.id)))
    }
  }

  _get(key) {
    return this.files.find((f) => f.key === key)
  }

  _set(files) {
    this.files = files
    this.onChange(files)
  }

  _patch(key, change) {
    if (this._get(key)) {
      this._set(this.files.map((f) => (f.key === key ? { ...f, ...change } : f)))
    }
  }

  _next() {
    const file = this.running.size < AT_ONCE && this.files.find((f) => f.state === 'waiting')
    if (!file) return
    this._bring(file).finally(() => {
      this.running.delete(file.key)
      this._next()
    })
    this._next()
  }

  async _bring({ key, source }) {
    this._patch(key, { state: 'copying', source: null })
    try {
      const upload = uploadAttachment(source, (progress) => this._patch(key, { progress }))
      this.running.set(key, upload.cancel)
      let known = await upload.done
      if (!this._get(key)) return void removeAttachment(known.id).catch(() => {})
      this._patch(key, known)
      while (known.state === 'working') {
        await wait(LOOK_AGAIN_MS)
        if (!this._get(key)) return
        known = await getAttachment(known.id)
        this._patch(key, known)
      }
    } catch (e) {
      this._patch(key, { state: 'failed', problem: e.message })
    }
  }
}
