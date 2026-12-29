import React from 'react'
import { File, FilePdf, FilmStrip, Image, SpeakerHigh, X } from '@phosphor-icons/react'
import { attachmentUrl } from '../../api/attachments'
import './attachments.css'

const ICONS = { image: Image, audio: SpeakerHigh, video: FilmStrip, pdf: FilePdf }

export function FileIcon({ kind }) {
  const Icon = ICONS[kind] || File
  return <Icon aria-hidden />
}

// The files on the message being written, each with an x. One that can't be sent says
// why in place of its size.
export default function AttachmentTiles({ tiles, onRemove }) {
  if (!tiles.length) return null
  return (
    <ul className="attached" aria-label="Files on this message">
      {tiles.map((file) => (
        <li key={file.key} data-problem={!!file.problem} title={file.name}>
          <span className="attached__face">
            {file.kind === 'image' && file.state === 'ready' ? (
              <img src={attachmentUrl(file.id)} alt="" />
            ) : (
              <FileIcon kind={file.kind} />
            )}
          </span>
          <span className="attached__words">
            <b>{file.name}</b>
            <span role={file.problem ? 'alert' : undefined}>{file.problem || file.detail}</span>
          </span>
          <button
            type="button"
            aria-label={`Remove ${file.name}`}
            onClick={() => onRemove(file.key)}
          >
            <X aria-hidden />
          </button>
        </li>
      ))}
    </ul>
  )
}

export const DropHint = ({ show }) =>
  show ? <div className="drop-hint">Drop to add to your message</div> : null
