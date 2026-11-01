import React, { useState } from 'react'
import { ArrowsOut } from '@phosphor-icons/react'
import ArtifactModal from '../artifacts/ArtifactModal'
import { useGone } from '../artifacts/deleting'
import '../artifacts/inline.css'
import { resolveBlock } from '../todos/artifactBlocks'
import { Tile } from '../ui'

// Inline rendering of a message's rich artifacts (interactive HTML/JSX, docs,
// audio) right inside the chat/voice bubble — the non-visual twin of
// MessageImages. Each renders through the shared block registry (no cardId, so
// blocks resolve their bytes from the record's `url`) and opens to the big view
// (ArtifactModal). `artifacts` is the message's `artifacts` array from useConverse.

const CLICK_TO_EXPAND = new Set(['image', 'diagram'])

function MessageArtifact({ att, onExpand }) {
  const gone = useGone(att)
  const Block = resolveBlock(att)
  const clickable = CLICK_TO_EXPAND.has(att.kind)
  const title = att.title || att.mime || 'Artifact'

  if (gone) {
    return (
      <figure className="msg-art">
        <figcaption>
          <span>{title}</span>
        </figcaption>
        <p className="msg-art__gone">This was deleted.</p>
      </figure>
    )
  }
  return (
    <figure className="msg-art">
      <figcaption>
        <span>{title}</span>
        <Tile variant="quiet" size="s" square aria-label="Open large" onClick={() => onExpand(att)}>
          <ArrowsOut aria-hidden />
        </Tile>
      </figcaption>
      <div
        className="msg-art__body"
        data-zoom={clickable}
        onClick={clickable ? () => onExpand(att) : undefined}
      >
        <Block attachment={att} />
      </div>
    </figure>
  )
}

export default function MessageArtifacts({ artifacts }) {
  const [expanded, setExpanded] = useState(null)
  if (!artifacts || artifacts.length === 0) return null

  return (
    <div className="msg-art-list">
      {artifacts.map((att) => (
        <MessageArtifact key={att.attachment_id} att={att} onExpand={setExpanded} />
      ))}
      <ArtifactModal attachment={expanded} onClose={() => setExpanded(null)} />
    </div>
  )
}
