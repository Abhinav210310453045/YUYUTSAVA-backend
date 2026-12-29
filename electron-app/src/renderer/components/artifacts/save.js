import { fetchBlob } from '../../api/client'
import { diagramPng, isDiagram } from '../../lib/diagram'
import { getPair } from '../../lib/themeStore'

// What to copy or save. A diagram goes out as a picture, which opens anywhere; one that
// can't be drawn goes out as its source.
export async function exportBlob(record, src) {
  const blob = await fetchBlob(src)
  if (!isDiagram(record)) return blob
  try {
    return await diagramPng(await blob.text(), getPair())
  } catch {
    return blob
  }
}

// A safe file name from a title.
export function slug(text, fallback = 'artifact') {
  return (
    (text || fallback)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 48) || fallback
  )
}

// The native "save as" dialog, then writes the bytes where they pick. True once saved.
export async function saveBlob(blob, name) {
  if (window.electronAPI?.saveFile) {
    const data = new Uint8Array(await blob.arrayBuffer())
    return !!(await window.electronAPI.saveFile(name, data))
  }
  // Browser dev fallback: trigger a normal download.
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
  return true
}

const isTextual = (type) => type.startsWith('text/') || type.startsWith('application/json')

// Chromium's clipboard only reliably writes PNG. Text is copied as text, and anything
// else copies `fallback`.
export async function copyBlob(blob, fallback) {
  if (blob.type === 'image/png' && window.ClipboardItem) {
    await navigator.clipboard.write([new window.ClipboardItem({ [blob.type]: blob })])
  } else {
    await navigator.clipboard.writeText(isTextual(blob.type) ? await blob.text() : fallback)
  }
}
