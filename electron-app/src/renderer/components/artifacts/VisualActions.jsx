import React, { useState } from 'react'
import { Check, Copy, DownloadSimple, Trash } from '@phosphor-icons/react'
import { deleteVisual, visualUrl } from '../../api/client'
import { DIAGRAM_MIME } from '../../lib/diagram'
import { Tile } from '../ui'
import { copyBlob, exportBlob, saveBlob, slug } from './save'

// Copy / Download / Delete toolbar shared by every artifact surface (the
// Artifacts page, the inline chat/voice images, and the full-screen Lightbox).
//
//   • Copy     — puts the image on the clipboard (PNG); falls back to the URL.
//   • Download — native "save as" dialog, then writes the bytes where you pick.
//   • Delete   — two-tap confirm, then erases it everywhere the agent saved it
//                (row + on-disk image). Your downloaded copy is untouched.
//
// props: { visual, onDeleted }
//   visual   = { visual_id, url, kind, title, mime }
//   onDeleted(visual_id) — parent removes it from its list / closes the zoom.

const EXT_BY_MIME = {
  'image/png': 'png',
  'image/svg+xml': 'svg',
  'image/jpeg': 'jpg',
  [DIAGRAM_MIME]: 'mmd',
}
const FLASH_MS = 1500

function useFlash() {
  const [on, setOn] = useState(false)
  const flash = () => {
    setOn(true)
    setTimeout(() => setOn(false), FLASH_MS)
  }
  return [on, flash]
}

export default function VisualActions({ visual, onDeleted }) {
  const [copied, flashCopied] = useFlash()
  const [saved, flashSaved] = useFlash()
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const url = visualUrl(visual.url)

  const stop = (e) => {
    e.stopPropagation()
    e.preventDefault()
  }

  const onCopy = async (e) => {
    stop(e)
    try {
      await copyBlob(await exportBlob(visual, url), url)
      flashCopied()
    } catch {
      /* clipboard blocked — silently ignore */
    }
  }

  const onDownload = async (e) => {
    stop(e)
    try {
      const blob = await exportBlob(visual, url)
      const ext = EXT_BY_MIME[blob.type.split(';')[0]] || 'png'
      if (await saveBlob(blob, `${slug(visual.title || visual.kind, 'visual')}.${ext}`)) {
        flashSaved()
      }
    } catch {
      /* ignore */
    }
  }

  const onDelete = async (e) => {
    stop(e)
    if (!confirming) {
      setConfirming(true)
      setTimeout(() => setConfirming(false), 2600)
      return
    }
    setBusy(true)
    try {
      await deleteVisual(visual.visual_id)
      onDeleted?.(visual.visual_id)
    } catch {
      setBusy(false)
      setConfirming(false)
    }
  }

  return (
    <div style={{ display: 'flex', flex: 'none', gap: 6 }} onClick={stop}>
      <Tile variant="quiet" size="s" square aria-label="Copy image" onClick={onCopy}>
        {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
      </Tile>
      <Tile variant="quiet" size="s" square aria-label="Download" onClick={onDownload}>
        {saved ? <Check aria-hidden /> : <DownloadSimple aria-hidden />}
      </Tile>
      <Tile
        variant="quiet"
        size="s"
        square={!confirming}
        aria-label="Delete everywhere the agent saved it"
        disabled={busy}
        onClick={onDelete}
      >
        {confirming ? 'Delete?' : <Trash aria-hidden />}
      </Tile>
    </div>
  )
}
