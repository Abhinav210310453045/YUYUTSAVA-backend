import { getBase } from './client'

// The daemon's /attachments API: files on their way into a message. An upload answers
// once the bytes are there; the daemon then makes the file fit a model, and
// getAttachment says how far that is.

const at = (id) => `${getBase()}/attachments/${encodeURIComponent(id)}`

export const attachmentUrl = (id) => `${at(id)}/file`
// What the model was sent: smaller, and in a format every window can play.
export const attachmentCopyUrl = (id) => `${at(id)}/file?copy=true`
export const attachmentDownloadUrl = (id) => `${at(id)}/file?download=true`

const detailOf = (body, fallback) => {
  try {
    const { detail, message } = JSON.parse(body)
    return (typeof detail === 'string' && detail) || message || fallback
  } catch {
    return fallback
  }
}
const LOST = 'YUYUTSAVA is not connected. Remove this and try again.'

// XMLHttpRequest, because fetch can't say how much of a body has been sent.
export function uploadAttachment(file, onProgress) {
  const xhr = new XMLHttpRequest()
  const done = new Promise((resolve, reject) => {
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total)
    xhr.onload = () => {
      if (xhr.status === 201) resolve(JSON.parse(xhr.responseText))
      else reject(new Error(detailOf(xhr.responseText, 'This file could not be added.')))
    }
    xhr.onerror = () => reject(new Error(LOST))
    xhr.onabort = () => reject(new Error('Removed.'))
  })
  const form = new FormData()
  form.append('file', file)
  xhr.open('POST', `${getBase()}/attachments`)
  xhr.send(form)
  return { done, cancel: () => xhr.abort() }
}

export async function getAttachment(id) {
  const res = await fetch(at(id)).catch(() => {
    throw new Error(LOST)
  })
  if (!res.ok) throw new Error(detailOf(await res.text(), 'This file is gone.'))
  return res.json()
}

export const removeAttachment = (id) => fetch(at(id), { method: 'DELETE' })

// Which files a model can be sent: { accepts, images, total_bytes, window }.
export async function getFileRules(reference) {
  const res = await fetch(`${getBase()}/models/files?reference=${encodeURIComponent(reference)}`)
  if (!res.ok) throw new Error(`GET /models/files → ${res.status}`)
  return res.json()
}
