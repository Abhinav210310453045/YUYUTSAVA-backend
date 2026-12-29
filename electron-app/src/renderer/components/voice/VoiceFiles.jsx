import React, { useEffect } from 'react'
import AttachMenu from '../chat/AttachMenu'
import AttachmentTiles, { DropHint } from '../chat/AttachmentTiles'

// Files for the next thing said. The daemon holds the ones that can go, and they leave
// the tiles when a turn has started with them. There is no text box here, so a paste
// counts wherever it is made.
export default function VoiceFiles({ files, active, connected, messages, holdFiles }) {
  const { tiles, ready, sent, onPaste } = files
  const held = JSON.stringify(ready.map(({ id, name }) => ({ id, name })))
  // Also on a new connection, which holds nothing yet.
  useEffect(() => {
    if (connected) holdFiles(JSON.parse(held))
  }, [held, connected, holdFiles])

  const taken = messages.findLast((m) => m.role === 'user')?.files
  useEffect(() => {
    if (taken?.length) sent(taken)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [taken])

  useEffect(() => {
    if (!active) return undefined
    window.addEventListener('paste', onPaste)
    return () => window.removeEventListener('paste', onPaste)
  })

  return (
    <div className="voice-files">
      <DropHint show={files.dragging} />
      <AttachMenu onPick={files.add} />
      <div>
        <AttachmentTiles tiles={tiles} onRemove={files.remove} />
        {tiles.length > 0 && (
          <p>
            {ready.length ? 'Goes with the next thing you say.' : 'Not sent with what you say.'}
          </p>
        )}
      </div>
    </div>
  )
}
