import React, { useState } from 'react'
import { visualUrl } from '../../api/client'
import { useGone } from '../artifacts/deleting'
import '../artifacts/inline.css'
import Lightbox from '../artifacts/Lightbox'
import Picture from '../artifacts/Picture'
import VisualActions from '../artifacts/VisualActions'

function MessageImage({ img, onZoom, onDeleted }) {
  const gone = useGone({ attachment_id: img.visual_id, url: img.url })
  const title = img.title || img.kind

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
      <Picture
        data-zoom
        record={img}
        src={visualUrl(img.url)}
        title={title}
        loading="lazy"
        onClick={() => onZoom(img)}
      />
      <figcaption>
        <span>{title}</span>
        <VisualActions visual={img} onDeleted={onDeleted} />
      </figcaption>
    </figure>
  )
}

// What a turn drew (charts, diagrams, tables…), inside its reply. Click to zoom.
// `images` is the message's `images` array from useConverse.
export default function MessageImages({ images }) {
  const [zoomed, setZoomed] = useState(null)
  // One deleted from here goes from the reply at once.
  const [hidden, setHidden] = useState(() => new Set())
  const onDeleted = (id) => setHidden((cur) => new Set(cur).add(id))
  const shown = (images || []).filter((img) => !hidden.has(img.visual_id))
  if (shown.length === 0) return null

  return (
    <div className="msg-art-list">
      {shown.map((img) => (
        <MessageImage key={img.visual_id} img={img} onZoom={setZoomed} onDeleted={onDeleted} />
      ))}
      <Lightbox v={zoomed} onClose={() => setZoomed(null)} onDeleted={onDeleted} />
    </div>
  )
}
