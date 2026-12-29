import React from 'react'
import Picture from '../../artifacts/Picture'
import { blockSrc } from './src'

export const matches = (att) => att.kind === 'image'

export default function ImageBlock({ attachment, cardId, expanded }) {
  return (
    <Picture
      record={attachment}
      src={blockSrc(attachment, cardId)}
      title={attachment.title || attachment.kind}
      style={{
        display: 'block',
        maxWidth: '100%',
        maxHeight: expanded ? '82vh' : 260,
        objectFit: 'contain',
        borderRadius: 6,
        background: 'var(--surface-1)',
      }}
    />
  )
}
