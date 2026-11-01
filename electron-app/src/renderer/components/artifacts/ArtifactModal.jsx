import React, { useState } from 'react'
import { Check, Copy, DownloadSimple } from '@phosphor-icons/react'
import { fetchBlob } from '../../api/client'
import { resolveBlock } from '../todos/artifactBlocks'
import { blockSrc, primaryName } from '../todos/artifactBlocks/src'
import { Dialog, DialogHead, Tile } from '../ui'
import { copyBlob, saveBlob, slug } from './save'
import './ArtifactsPanel.css'

// The big view of any artifact. Renders whatever the pluggable registry resolves
// for this attachment, in its `expanded` layout, so a JSX sandbox / audio clip /
// text file / diagram all open large. Shared by the TODO board, inline chat/voice
// and the Artifacts page. Esc, the close tile or the backdrop returns.
//
// `attachment` is a TodoAttachmentV1 (card context, pass cardId) or a general
// artifact record (chat context, no cardId — the block resolves its bytes URL
// from the record's `url`). null = hidden.

const FLASH_MS = 1500
const isTextual = (mime = '') => mime.startsWith('text/') || mime === 'application/json'

function CopyAndSave({ attachment, cardId }) {
  const [done, setDone] = useState('')
  const flash = (what) => {
    setDone(what)
    setTimeout(() => setDone(''), FLASH_MS)
  }
  const src = blockSrc(attachment, cardId)

  const copy = async () => {
    try {
      const blob = await fetchBlob(src)
      if (isTextual(attachment.mime)) await navigator.clipboard.writeText(await blob.text())
      else await copyBlob(blob, src)
      flash('copy')
    } catch {
      /* clipboard blocked — silently ignore */
    }
  }

  const save = async () => {
    try {
      const blob = await fetchBlob(src)
      const name = primaryName(attachment) || slug(attachment.title)
      if (await saveBlob(blob, name)) flash('save')
    } catch {
      /* ignore */
    }
  }

  return (
    <>
      <Tile variant="quiet" size="s" onClick={copy}>
        {done === 'copy' ? <Check aria-hidden /> : <Copy aria-hidden />}
        Copy
      </Tile>
      <Tile variant="quiet" size="s" onClick={save}>
        {done === 'save' ? <Check aria-hidden /> : <DownloadSimple aria-hidden />}
        Download
      </Tile>
    </>
  )
}

export default function ArtifactModal({
  attachment,
  cardId,
  onClose,
  // Where it came from, under the title.
  caption = '',
  // Goes to the chat that made it. Without it, no such button.
  onOpenChat = null,
  // Replaces Copy and Download, for a record with its own set.
  actions = null,
  // Sits after them, and on a link too.
  extra = null,
}) {
  const Block = attachment ? resolveBlock(attachment) : null
  return (
    <Dialog
      open={!!attachment}
      onClose={onClose}
      label={attachment?.title || 'Artifact'}
      className="art-modal"
    >
      <DialogHead title={attachment?.title || attachment?.mime || 'Artifact'} onClose={onClose}>
        <span className="art-modal__acts">
          {onOpenChat && (
            <Tile variant="quiet" size="s" onClick={onOpenChat}>
              Open chat
            </Tile>
          )}
          {attachment?.kind !== 'link' &&
            (actions || <CopyAndSave attachment={attachment} cardId={cardId} />)}
          {extra}
        </span>
      </DialogHead>
      {caption && <p className="art-modal__caption">{caption}</p>}
      <div className="art-modal__body">
        {attachment && <Block attachment={attachment} cardId={cardId} expanded />}
      </div>
    </Dialog>
  )
}
