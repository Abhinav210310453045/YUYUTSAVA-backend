import React, { useState } from 'react'
import { attachmentCopyUrl, attachmentDownloadUrl, attachmentUrl } from '../../api/attachments'
import { fetchBlob } from '../../api/client'
import Lightbox from '../artifacts/Lightbox'
import { saveBlob } from '../artifacts/save'
import { Tile } from '../ui'
import { FileIcon } from './AttachmentTiles'
import './attachments.css'

const save = async ({ id, name }) => saveBlob(await fetchBlob(attachmentDownloadUrl(id)), name)

function SentFile({ file, onZoom }) {
  // The original first, then the copy: some formats the window can't play itself.
  const [sources, setSources] = useState([attachmentUrl(file.id), attachmentCopyUrl(file.id)])
  const [src] = sources
  const onError = () => setSources((all) => all.slice(1))
  const media = { src, title: file.name, 'aria-label': file.name, onError }

  if (!src) return <span className="sent-file">{file.name} could not be opened.</span>
  if (file.kind === 'image') {
    return (
      <button type="button" className="sent-file__picture" onClick={() => onZoom(file)}>
        <img src={src} alt={file.name} loading="lazy" onError={onError} />
      </button>
    )
  }
  if (file.kind === 'video') return <video {...media} controls preload="metadata" />
  if (file.kind === 'audio') {
    return (
      <span className="sent-file">
        {file.name}
        <audio {...media} controls preload="metadata" />
      </span>
    )
  }
  return (
    <Tile size="s" title="Save a copy" onClick={() => save(file).catch(() => setSources([]))}>
      <FileIcon kind={file.kind} />
      {file.name}
    </Tile>
  )
}

// The files a message was sent with: pictures open large, audio and video play in place.
export default function MessageFiles({ files }) {
  const [zoomed, setZoomed] = useState(null)
  if (!files?.length) return null
  return (
    <div className="sent-files">
      {files.map((file) => (
        <SentFile
          key={file.id}
          file={file}
          onZoom={({ id, name }) => setZoomed({ src: attachmentUrl(id), title: name })}
        />
      ))}
      <Lightbox v={zoomed} onClose={() => setZoomed(null)} />
    </div>
  )
}
