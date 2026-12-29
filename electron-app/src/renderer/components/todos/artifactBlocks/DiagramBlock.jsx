import React from 'react'
import { isDiagram } from '../../../lib/diagram'
import Picture from '../../artifacts/Picture'
import { blockSrc } from './src'

// What a vis_* tool made, attached to a TODO: a chart or table as a picture file, or a
// Mermaid diagram as its source.
export const matches = (att) => att.kind === 'diagram'

export default function DiagramBlock({ attachment, cardId, expanded }) {
  return (
    <Picture
      record={attachment}
      src={blockSrc(attachment, cardId)}
      title={attachment.title || 'Diagram'}
      style={{
        display: 'block',
        maxWidth: '100%',
        maxHeight: expanded ? '82vh' : 260,
        objectFit: 'contain',
        borderRadius: 6,
        // A picture file may be drawn for a light page. A diagram has this window's colours.
        background: isDiagram(attachment) ? 'none' : '#fff', // colour-ok: Kroki assumes white
      }}
    />
  )
}
