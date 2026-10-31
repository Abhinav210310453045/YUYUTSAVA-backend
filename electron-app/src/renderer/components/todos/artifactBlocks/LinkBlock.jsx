import React from 'react'
import { Link } from '@phosphor-icons/react'

export const matches = (att) => att.kind === 'link'

export default function LinkBlock({ attachment }) {
  return (
    <a
      href={attachment.url}
      target="_blank"
      rel="noreferrer"
      title={attachment.url}
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        padding: '10px 12px',
        overflow: 'hidden',
        borderRadius: 10,
        background: 'var(--surface-2)',
        fontWeight: 600,
        textDecoration: 'none',
        whiteSpace: 'nowrap',
      }}
    >
      <Link aria-hidden style={{ flex: 'none' }} />
      {attachment.title || attachment.url}
    </a>
  )
}
