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

// Chromium's clipboard only reliably writes PNG. Anything else copies `fallback`.
export async function copyBlob(blob, fallback) {
  if (blob.type === 'image/png' && window.ClipboardItem) {
    await navigator.clipboard.write([new window.ClipboardItem({ [blob.type]: blob })])
  } else {
    await navigator.clipboard.writeText(fallback)
  }
}
