import React from 'react'
import { File } from '@phosphor-icons/react'
import { Tile } from '../../ui'
import { blockSrc } from './src'

function humanSize(bytes) {
  if (typeof bytes !== 'number' || !isFinite(bytes)) return null
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

// Fallback for every attachment no registered block claims (video, generic
// artifact, future kinds): a tile naming the file with a Download action.
export default function DownloadTile({ attachment, cardId }) {
  const size = humanSize(attachment.meta?.size)
  const name =
    attachment.title ||
    attachment.meta?.filename ||
    (attachment.path || '').split('/').pop() ||
    attachment.attachment_id
  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 10,
        padding: '10px 12px',
        borderRadius: 10,
        background: 'var(--surface-2)',
      }}
    >
      <File aria-hidden style={{ flex: 'none' }} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div
          style={{
            overflow: 'hidden',
            fontWeight: 600,
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {name}
        </div>
        <div style={{ color: 'var(--text-3)', fontSize: '0.86em' }}>
          {[attachment.mime, size].filter(Boolean).join(', ')}
        </div>
      </div>
      <a href={blockSrc(attachment, cardId, { download: true })} download>
        <Tile size="s" tabIndex={-1}>
          Download
        </Tile>
      </a>
    </div>
  )
}
